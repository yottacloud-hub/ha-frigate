import time

import pytest

from homeassistant.components.camera import async_get_image
from homeassistant.components.media_player import BrowseError
from homeassistant.components.media_source import (
    Unresolvable,
    async_browse_media,
    async_resolve_media,
)

from custom_components.frigate_https.api import HttpsRequiredError, normalize_url
from custom_components.frigate_https.const import DOMAIN

CAM = "camera.cam_b"


@pytest.mark.parametrize(("value", "expected"), [
    ("192.0.2.10:8971", "https://192.0.2.10:8971"),
    (" https://f.example/ ", "https://f.example"),
])
def test_url(value, expected):
    assert normalize_url(value) == expected


def test_url_refused():
    with pytest.raises(HttpsRequiredError):
        normalize_url("http://192.0.2.10:8971")
    for bad in ("https://", "https://a:b@h", "https://h:99999"):
        with pytest.raises(ValueError):
            normalize_url(bad)


async def flow(hass, data):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_flow(hass, data, frigate):
    assert (await flow(hass, {**data, "url": "http://x"}))["errors"] == {"url": "https_required"}
    # Le faux serveur signale la coupure provoquée par le refus du certificat.
    hass.loop.set_exception_handler(lambda *_: None)
    assert (await flow(hass, {**data, "verify_ssl": True}))["errors"] == {"base": "invalid_certificate"}
    assert (await flow(hass, {**data, "password": "non"}))["errors"] == {"base": "invalid_auth"}
    assert (await flow(hass, {**data, "url": "https://127.0.0.1:1"}))["errors"] == {"base": "cannot_connect"}
    assert (await flow(hass, data))["type"] == "create_entry"
    await hass.async_block_till_done()
    assert hass.states.get(CAM).state == "recording"
    assert (await flow(hass, data))["reason"] == "already_configured"


async def test_reauth(hass, entry, frigate):
    frigate.tokens.clear()
    frigate.password = "nouveau"
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    result = hass.config_entries.flow.async_progress()[0]
    assert result["context"]["source"] == "reauth"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"username": "homeassistant", "password": "nouveau"})
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert hass.states.get(CAM).state == "recording"


async def test_reconfigure(hass, entry, data):
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()


async def test_expired_session(hass, entry, frigate):
    before = frigate.logins
    frigate.tokens.clear()
    assert (await async_get_image(hass, CAM)).content == b"\xff\xd8\xff\xd9"
    assert frigate.logins == before + 1


async def command(ws, type_, **kw):
    await ws.send_json_auto_id({"type": f"{DOMAIN}/{type_}", "entity_id": CAM, **kw})
    return await ws.receive_json()


async def test_live(hass, entry, hass_ws_client, hass_client_no_auth):
    ws = await hass_ws_client(hass)
    assert (await command(ws, "info"))["result"]["streams"] == ["Haute qualité", "Légère"]
    url = (await command(ws, "live", stream="Légère"))["result"]["url"]
    assert "src=cam-b_low" in url
    client = await hass_client_no_auth()
    live = await client.ws_connect(url)
    await live.send_str("bonjour")
    assert (await live.receive_json())["type"] == "mse"
    assert (await live.receive_bytes()) == b"bonjour"
    await live.close()
    assert (await client.get(url.split("?")[0] + "?src=cam-b")).status == 401
    assert (await client.get(url.replace("cam-b_low", "cam-a"))).status == 401


async def test_live_permissions(hass, entry, hass_ws_client, hass_client, hass_admin_user):
    hass_admin_user.groups = []
    ws = await hass_ws_client(hass)
    for name in ("info", "live", "summary"):
        assert (await command(ws, name))["error"]["code"] == "unauthorized"
    client = await hass_client()
    path = f"/api/{DOMAIN}/live/{entry.entry_id}/cam-b?src=cam-b&authSig=x"
    assert (await client.get(path)).status == 403


async def test_live_unknown_stream(hass, entry, hass_client):
    client = await hass_client()
    path = f"/api/{DOMAIN}/live/{entry.entry_id}/cam-b?src=cam-a"
    assert (await client.get(path)).status == 404


async def test_recordings(hass, entry, frigate, hass_ws_client, hass_client_no_auth):
    ws = await hass_ws_client(hass)
    days = (await command(ws, "summary"))["result"]
    assert days[1]["hours"] == ["22", "23"]
    result = await command(ws, "play", day=days[1]["day"], hour="22")
    url = result["result"]["url"]
    client = await hass_client_no_auth()
    resp = await client.get(url)
    assert resp.status == 200 and "seg-1-v1-a1.m4s" in await resp.text()
    base = url.rsplit("/", 1)[0]
    assert await (await client.get(f"{base}/seg-1-v1-a1.m4s")).read() == b"video"
    assert (await client.get(f"{base}/absent.m4s")).status == 404
    assert (await client.get(f"{base}/config.json")).status == 404
    # Le lien ne vaut que pour cette caméra et cette période.
    assert (await client.get(url.replace("/cam-b/", "/cam-a/"))).status == 403
    parts = url.split("/")
    parts[-3] = str(int(parts[-3]) - 3600)
    assert (await client.get("/".join(parts))).status == 403
    assert all("Bearer" in r.headers["Authorization"] for r in frigate.requests
               if r.path.startswith("/vod"))


async def test_play_refused(hass, entry, hass_ws_client):
    ws = await hass_ws_client(hass)
    future = time.strftime("%Y-%m-%d", time.localtime(time.time() + 3 * 86400))
    assert not (await command(ws, "play", day=future, hour="10"))["success"]
    assert not (await command(ws, "play", day="2026-13-45", hour="10"))["success"]


async def test_media_source(hass, entry, hass_client_no_auth):
    root = await async_browse_media(hass, f"media-source://{DOMAIN}")
    assert [c.title for c in root.children] == ["cam-a", "cam-b"]
    days = await async_browse_media(hass, root.children[1].media_content_id)
    hours = await async_browse_media(hass, days.children[1].media_content_id)
    assert [h.title for h in hours.children] == ["23h", "22h"]
    slices = await async_browse_media(hass, hours.children[1].media_content_id)
    assert len(slices.children) == 6
    media = await async_resolve_media(hass, slices.children[2].media_content_id, None)
    assert media.mime_type == "application/x-mpegURL"
    start, end = map(int, media.url.split("/")[-3:-1])
    assert end - start == 600
    client = await hass_client_no_auth()
    assert (await client.get(media.url)).status == 200
    for bad in ("x/y", f"{entry.entry_id}/absente", f"{entry.entry_id}/cam-b/2020-01-01"):
        with pytest.raises(BrowseError):
            await async_browse_media(hass, f"media-source://{DOMAIN}/{bad}")
    with pytest.raises(Unresolvable):
        await async_resolve_media(
            hass, f"media-source://{DOMAIN}/{entry.entry_id}/cam-b/2026-01-01/xx", None)


async def test_unload(hass, entry):
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.states.get(CAM).state == "unavailable"
