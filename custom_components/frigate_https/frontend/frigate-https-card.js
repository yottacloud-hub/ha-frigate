/* Carte Frigate HTTPS : direct (MSE) et enregistrements (HLS) via Home Assistant. */
const BASE = new URL(".", import.meta.url).href;
const CODECS = [
  "avc1.640029", "avc1.64002A", "avc1.640033", "hvc1.1.6.L153.B0",
  "mp4a.40.2", "mp4a.40.5", "flac", "opus",
];

let hlsPromise;
const loadHls = () =>
  (hlsPromise ??= new Promise((resolve, reject) => {
    if (window.Hls) return resolve(window.Hls);
    const script = document.createElement("script");
    script.src = `${BASE}hls.min.js`;
    script.onload = () => resolve(window.Hls);
    script.onerror = () => {
      hlsPromise = undefined;
      reject(new Error("Lecteur vidéo introuvable"));
    };
    document.head.append(script);
  }));

/** Lecture du direct. S'arrête complètement avec stop(). */
class LivePlayer {
  constructor(video, getUrl, onStatus) {
    Object.assign(this, { video, getUrl, onStatus, stopped: false, delay: 1000 });
    this.connect();
  }

  async connect() {
    this.onStatus("Connexion…");
    let url;
    try {
      url = await this.getUrl();
    } catch (err) {
      return this.retry(err.message || "Direct indisponible");
    }
    if (this.stopped) return;
    const Source = window.ManagedMediaSource || window.MediaSource;
    if (!Source) return this.onStatus("Ce navigateur ne sait pas lire le direct");
    const ms = new Source();
    const queue = [];
    let buffer;
    this.clearVideo();
    if (window.ManagedMediaSource) {
      this.video.disableRemotePlayback = true;
      this.video.srcObject = ms;
    } else {
      this.objectUrl = URL.createObjectURL(ms);
      this.video.src = this.objectUrl;
    }
    this.video.play().catch(() => {});

    const opened = new Promise((r) => ms.addEventListener("sourceopen", r, { once: true }));
    const ws = (this.ws = new WebSocket(url));
    ws.binaryType = "arraybuffer";
    const fail = (text) => {
      if (this.ws !== ws) return;
      this.ws = undefined;
      ws.close();
      this.retry(text);
    };
    this.watchdog = setInterval(() => {
      if (Date.now() - this.lastData > 15000) fail("Flux interrompu");
    }, 5000);
    this.lastData = Date.now();

    const flush = () => {
      if (!buffer || buffer.updating || ms.readyState !== "open") return;
      try {
        const { buffered } = buffer;
        if (buffered.length) {
          const end = buffered.end(buffered.length - 1);
          const start = buffered.start(0);
          // Rester proche du direct, sans saccade pour un petit retard.
          if (end - this.video.currentTime > 5 || this.video.currentTime < start)
            this.video.currentTime = Math.max(start, end - 0.5);
          if (end - start > 30) return buffer.remove(start, end - 10);
        }
        if (queue.length) buffer.appendBuffer(queue.shift());
      } catch (err) {
        fail("Erreur de lecture");
      }
    };
    ws.onopen = async () => {
      await opened;
      if (this.ws !== ws || ws.readyState !== WebSocket.OPEN) return;
      ws.send(JSON.stringify({
        type: "mse",
        value: CODECS.filter((c) => Source.isTypeSupported(`video/mp4; codecs="${c}"`)).join(),
      }));
    };
    ws.onmessage = ({ data }) => {
      this.lastData = Date.now();
      if (typeof data !== "string") {
        queue.push(data);
        return flush();
      }
      const msg = JSON.parse(data);
      if (msg.type === "error") return fail(msg.value);
      if (msg.type === "mse" && !buffer) {
        try {
          buffer = ms.addSourceBuffer(msg.value);
        } catch (err) {
          return fail("Format vidéo non pris en charge par ce navigateur");
        }
        buffer.mode = "segments";
        buffer.addEventListener("updateend", flush);
        this.delay = 1000;
        this.onStatus("");
        flush();
      }
    };
    ws.onclose = () => fail("Direct coupé, nouvelle tentative…");
  }

  retry(text) {
    clearInterval(this.watchdog);
    if (this.stopped) return;
    this.onStatus(text);
    this.timer = setTimeout(() => this.connect(), this.delay);
    this.delay = Math.min(this.delay * 2, 30000);
  }

  clearVideo() {
    if (this.objectUrl) URL.revokeObjectURL(this.objectUrl);
    this.objectUrl = undefined;
    this.video.srcObject = null;
    this.video.removeAttribute("src");
    this.video.load();
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.timer);
    clearInterval(this.watchdog);
    const ws = this.ws;
    this.ws = undefined;
    ws?.close();
    this.clearVideo();
  }
}

/** Lecture d'une heure enregistrée. */
class RecordingPlayer {
  constructor(video, url, onStatus) {
    Object.assign(this, { video, stopped: false });
    onStatus("Chargement…");
    video.addEventListener("loadeddata", (this.ready = () => onStatus("")), { once: true });
    loadHls().then(
      (Hls) => {
        if (this.stopped) return;
        if (Hls.isSupported()) {
          this.hls = new Hls({ maxBufferLength: 20 });
          this.hls.on(Hls.Events.ERROR, (_e, data) => {
            if (data.fatal) onStatus("Enregistrement illisible ou absent");
          });
          this.hls.loadSource(url);
          this.hls.attachMedia(video);
        } else {
          video.src = url;
        }
        video.play().catch(() => {});
      },
      (err) => onStatus(err.message),
    );
  }

  stop() {
    this.stopped = true;
    this.video.removeEventListener("loadeddata", this.ready);
    this.hls?.destroy();
    this.video.removeAttribute("src");
    this.video.load();
  }
}

const STYLE = `
  ha-card { overflow: hidden; }
  .bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 8px 12px; }
  .title { font-weight: 500; flex: 1 1 auto; min-width: 80px; }
  button, select {
    font: inherit; color: var(--primary-text-color); min-height: 36px; padding: 0 10px;
    background: var(--secondary-background-color); border: 1px solid var(--divider-color);
    border-radius: 8px; cursor: pointer;
  }
  button[aria-pressed="true"] {
    background: var(--primary-color); color: var(--text-primary-color); border-color: transparent;
  }
  button:disabled { opacity: .4; cursor: default; }
  .screen { position: relative; background: #000; aspect-ratio: 16 / 9; }
  video { width: 100%; height: 100%; display: block; object-fit: contain; }
  .status {
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    padding: 16px; color: #fff; text-align: center; pointer-events: none;
    text-shadow: 0 0 4px #000;
  }
  .status:empty, [hidden] { display: none !important; }
`;

class FrigateHttpsCard extends HTMLElement {
  static getStubConfig(hass) {
    const entity = Object.keys(hass.states).find(
      (id) => id.startsWith("camera.") && hass.states[id].attributes.frigate_camera,
    );
    return { entity: entity || "" };
  }

  static getConfigForm() {
    return {
      schema: [
        { name: "entity", required: true,
          selector: { entity: { filter: { integration: "frigate_https", domain: "camera" } } } },
        { name: "title", selector: { text: {} } },
        { name: "stream", selector: { text: {} } },
      ],
      computeLabel: ({ name }) =>
        ({ entity: "Caméra", title: "Titre", stream: "Flux au démarrage (ex. Légère)" })[name],
    };
  }

  setConfig(config) {
    if (!config.entity?.startsWith("camera.")) throw new Error("Choisis une caméra Frigate");
    const changed = config.entity !== this._config?.entity || config.stream !== this._config?.stream;
    this._config = config;
    if (changed) {
      this._streams = undefined;
      this._days = undefined;
      this._stream = config.stream;
      this._mode = "live";
    }
    this._render();
    if (changed) this._restart();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this._setTitle();
    if (first) this._restart();
  }

  getCardSize() { return 6; }
  getGridOptions() { return { columns: 12, min_columns: 6 }; }

  connectedCallback() {
    this._visibility ??= () => (document.hidden ? this._pause() : this._resume());
    document.addEventListener("visibilitychange", this._visibility);
    this._restart();
  }

  disconnectedCallback() {
    document.removeEventListener("visibilitychange", this._visibility);
    this._stop();
  }

  // En arrière-plan, le direct est coupé pour ne rien consommer.
  _pause() { if (this._mode === "live") this._stop(); }
  _resume() { if (this._mode === "live" && !this._player) this._restart(); }

  _stop() {
    this._run = (this._run || 0) + 1;
    this._player?.stop();
    this._player = undefined;
  }

  _ws(type, extra = {}) {
    return this._hass.callWS({ type: `frigate_https/${type}`, entity_id: this._config.entity, ...extra });
  }

  _absolute(path) { return new URL(this._hass.hassUrl(path), location.href).href; }

  _setTitle() {
    if (!this._el || !this._hass) return;
    const state = this._hass.states[this._config.entity];
    this._el.title.textContent =
      this._config.title || state?.attributes.friendly_name || this._config.entity;
  }

  _render() {
    if (this._el) return this._setTitle();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${STYLE}</style>
      <ha-card>
        <div class="bar">
          <span class="title"></span>
          <button data-mode="live">Direct</button>
          <button data-mode="rec">Enregistrements</button>
        </div>
        <div class="screen">
          <video playsinline autoplay muted controls></video>
          <div class="status" role="status"></div>
        </div>
        <div class="bar live"><select class="stream" aria-label="Qualité"></select></div>
        <div class="bar rec">
          <select class="day" aria-label="Jour"></select>
          <button class="prev" aria-label="Heure précédente">◀</button>
          <select class="hour" aria-label="Heure"></select>
          <button class="next" aria-label="Heure suivante">▶</button>
        </div>
      </ha-card>`;
    const $ = (selector) => root.querySelector(selector);
    this._el = {
      title: $(".title"), video: $("video"), status: $(".status"),
      stream: $(".stream"), day: $(".day"), hour: $(".hour"),
      prev: $(".prev"), next: $(".next"),
      liveBar: $(".bar.live"), recBar: $(".bar.rec"), modes: root.querySelectorAll("[data-mode]"),
    };
    this._el.video.muted = true;
    this._el.modes.forEach((b) => b.addEventListener("click", () => {
      this._mode = b.dataset.mode;
      this._days = undefined;
      this._restart();
    }));
    this._el.stream.addEventListener("change", (e) => {
      this._stream = e.target.value;
      this._restart();
    });
    this._el.day.addEventListener("change", () => { this._fillHours(); this._play(); });
    this._el.hour.addEventListener("change", () => this._play());
    this._el.prev.addEventListener("click", () => this._step(-1));
    this._el.next.addEventListener("click", () => this._step(1));
    this._el.video.addEventListener("ended", () => this._mode === "rec" && this._step(1));
    this._setTitle();
  }

  _status(text) { this._el.status.textContent = text; }

  _options(select, values, label = (v) => v) {
    select.replaceChildren(...values.map((v) => new Option(label(v), v)));
  }

  async _restart() {
    if (!this._hass || !this._el || !this.isConnected) return;
    this._stop();
    const run = this._run;
    const live = this._mode === "live";
    this._el.modes.forEach((b) =>
      b.setAttribute("aria-pressed", String((b.dataset.mode === "live") === live)));
    this._el.recBar.hidden = live;
    this._el.liveBar.hidden = !live || (this._streams?.length ?? 0) < 2;
    this._status("Chargement…");
    try {
      if (live) {
        this._streams ??= (await this._ws("info")).streams;
        if (run !== this._run) return;
        if (!this._streams.includes(this._stream)) this._stream = this._streams[0];
        this._options(this._el.stream, this._streams);
        this._el.stream.value = this._stream;
        this._el.liveBar.hidden = this._streams.length < 2;
        const stream = this._stream;
        this._player = new LivePlayer(
          this._el.video,
          async () =>
            this._absolute((await this._ws("live", { stream })).url).replace(/^http/, "ws"),
          (text) => run === this._run && this._status(text),
        );
      } else {
        const days = await this._ws("summary");
        if (run !== this._run) return;
        this._days = days;
        if (!days.length) return this._status("Aucun enregistrement");
        this._options(this._el.day, days.map((d) => d.day), (d) =>
          new Date(`${d}T12:00:00`).toLocaleDateString(this._hass.locale?.language,
            { weekday: "short", day: "numeric", month: "short" }));
        this._fillHours();
        this._play();
      }
    } catch (err) {
      if (run !== this._run) return;
      this._status(err.message || "Frigate est injoignable");
      if (live) setTimeout(() => run === this._run && this._restart(), 10000);
    }
  }

  _fillHours(last = true) {
    const { hours } = this._days.find((d) => d.day === this._el.day.value);
    this._options(this._el.hour, hours, (h) => `${h}h`);
    this._el.hour.value = last ? hours[hours.length - 1] : hours[0];
  }

  /** Position voisine, en passant au jour suivant ou précédent si besoin. */
  _neighbour(delta) {
    const all = [...this._days].reverse().flatMap((d) => d.hours.map((h) => [d.day, h]));
    const i = all.findIndex(([d, h]) => d === this._el.day.value && h === this._el.hour.value);
    return all[i + delta];
  }

  _step(delta) {
    const target = this._neighbour(delta);
    if (!target) return;
    this._el.day.value = target[0];
    this._fillHours();
    this._el.hour.value = target[1];
    this._play();
  }

  async _play() {
    this._stop();
    const run = this._run;
    this._el.prev.disabled = !this._neighbour(-1);
    this._el.next.disabled = !this._neighbour(1);
    this._status("Chargement…");
    try {
      const { url } = await this._ws("play", { day: this._el.day.value, hour: this._el.hour.value });
      if (run !== this._run) return;
      this._player = new RecordingPlayer(this._el.video, this._absolute(url),
        (text) => run === this._run && this._status(text));
    } catch (err) {
      if (run === this._run) this._status(err.message || "Lecture impossible");
    }
  }
}

if (!customElements.get("frigate-https-card")) {
  customElements.define("frigate-https-card", FrigateHttpsCard);
  (window.customCards ??= []).push({
    type: "frigate-https-card",
    name: "Frigate HTTPS",
    description: "Direct et enregistrements d'une caméra Frigate",
    preview: false,
  });
}
