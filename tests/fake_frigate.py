"""Faux Frigate 0.18 : mêmes routes, même authentification, sans caméra."""

import time

from aiohttp import web

CAMERAS = {
    "cam-b": {"Haute qualité": "cam-b", "Légère": "cam-b_low"},
    "cam-a": {"Haute qualité": "cam-a", "Légère": "cam-a_low"},
}


class FakeFrigate:
    def __init__(self, live_backend=None, vod_dir=None):
        self.tokens = set()
        self.logins = 0
        self.password = "secret"
        self.requests = []
        self.live_backend = live_backend
        self.vod_dir = vod_dir
        self.app = web.Application(middlewares=[self.auth])
        r = self.app.router
        r.add_post("/api/login", self.login)
        r.add_get("/api/config", self.config)
        r.add_get("/api/stats", self.stats)
        r.add_get("/api/{camera}/latest.jpg", self.latest)
        r.add_get("/api/{camera}/recordings/summary", self.summary)
        r.add_get("/vod/{camera}/start/{start}/end/{end}/{file}", self.vod)
        r.add_get("/live/mse/api/ws", self.live)

    @web.middleware
    async def auth(self, request, handler):
        self.requests.append(request)
        if request.path != "/api/login":
            token = request.headers.get("Authorization", "").removeprefix("Bearer ")
            if token not in self.tokens:
                return web.Response(status=401)
        return await handler(request)

    async def login(self, request):
        self.logins += 1
        if (await request.json()) != {"user": "homeassistant", "password": self.password}:
            return web.json_response({"message": "Login failed"}, status=401)
        token = f"aaa.bbb.{self.logins}"
        self.tokens.add(token)
        resp = web.Response()
        resp.set_cookie("frigate_token", token, httponly=True)
        return resp

    async def config(self, _):
        return web.json_response({"cameras": {
            name: {"enabled": True, "record": {"enabled": True}, "live": {"streams": s}}
            for name, s in CAMERAS.items()}})

    async def stats(self, _):
        return web.json_response({"cameras": {n: {"camera_fps": 5.0} for n in CAMERAS}})

    async def latest(self, _):
        return web.Response(body=b"\xff\xd8\xff\xd9", content_type="image/jpeg")

    async def summary(self, _):
        now = time.localtime()
        yesterday = time.localtime(time.time() - 86400)
        return web.json_response([
            {"day": time.strftime("%Y-%m-%d", now), "events": 0,
             "hours": [{"hour": f"{now.tm_hour:02d}", "duration": 60}]},
            {"day": time.strftime("%Y-%m-%d", yesterday), "events": 0,
             "hours": [{"hour": "23", "duration": 3600}, {"hour": "22", "duration": 3600}]},
        ])

    async def vod(self, request):
        name = request.match_info["file"]
        if self.vod_dir:
            path = self.vod_dir / name
            return web.FileResponse(path) if path.exists() else web.Response(status=404)
        if name == "master.m3u8":
            return web.Response(text="#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nindex-v1-a1.m3u8\n",
                                content_type="application/vnd.apple.mpegurl")
        if name == "index-v1-a1.m3u8":
            return web.Response(text="#EXTM3U\n#EXTINF:6,\nseg-1-v1-a1.m4s\n",
                                content_type="application/vnd.apple.mpegurl")
        if name == "seg-1-v1-a1.m4s":
            return web.Response(body=b"video", content_type="video/iso.segment")
        return web.Response(status=404)

    async def live(self, request):
        ws = web.WebSocketResponse()
        if self.live_backend:
            return await self.live_backend(request, ws)
        await ws.prepare(request)
        async for msg in ws:
            await ws.send_str('{"type":"mse","value":"video/mp4"}')
            await ws.send_bytes(msg.data.encode())
        return ws
