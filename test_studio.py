"""CPU checks with a stub ComfyUI API, a real SQLite database and real FFmpeg."""

import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from aiohttp.test_utils import make_mocked_request
from unittest.mock import AsyncMock
from aiohttp import web

tmp = tempfile.TemporaryDirectory()
with patch.dict(os.environ, MUSIC_DATA=tmp.name):
    import studio as s


class StudioTest(unittest.IsolatedAsyncioTestCase):
    async def test_web(self):
        app = s.create_app()
        app.cleanup_ctx.clear()
        app.freeze()  # Keep the queue deterministic.
        s.ONLINE = True
        a = {"X-Music-Session": "a" * 64}
        b = {"X-Music-Session": "b" * 64}

        async def request(path, headers=None, body=None):
            req = make_mocked_request(
                "POST" if body else "GET",
                path,
                headers={"Content-Type": "application/json", **(headers or {})},
                app=app,
            )
            req.json = AsyncMock(return_value=body)
            return await app._handle(req)

        self.assertEqual((await request("/")).status, 200)
        with self.assertRaises(web.HTTPBadRequest):
            await request("/api/state")
        payload = dict(s.PRESETS[0], seed=123, count=2)
        with self.assertRaises(web.HTTPBadRequest):
            await request("/api/create", a, dict(payload, seconds=301))
        ids = json.loads((await request("/api/create", a, payload)).text)
        self.assertEqual(len(ids), 2)

        async def state(headers):
            return json.loads((await request("/api/state", headers)).text)["items"]

        self.assertEqual(await state(b), [])
        self.assertEqual(sorted(i["seed"] for i in await state(a)), [123, 124])
        job = s.row("SELECT * FROM song WHERE id=?", ids[0])
        with patch.object(s.m, "api", return_value={"prompt_id": "p1"}) as api:
            self.assertEqual(s.render(job), "p1")
            graph = api.call_args.args[1]["prompt"]
            self.assertEqual(graph["37:38"]["inputs"]["seed"], 123)
            self.assertEqual(graph["37:13"]["inputs"]["lyrics"], payload["lyrics"])
        s.update(ids[0], prompt="p1", state="submitted")
        job = s.row("SELECT * FROM song WHERE id=?", ids[0])
        with patch.object(
            s.m,
            "api",
            side_effect=[{}, dict(queue_running=[], queue_pending=[]), {}],
        ):
            self.assertEqual(s.status_of(job)["state"], "failed")
        audio = s.m.OUT / "audio" / ("AI_Music3_" + ids[0] + "_00001_.mp3")
        audio.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                str(audio),
            ],
            check=True,
        )
        with patch.object(
            s.m,
            "api",
            return_value={
                "p1": {
                    "outputs": {
                        "35": {"audio": [dict(subfolder="audio", filename=audio.name)]}
                    }
                }
            },
        ):
            result = s.status_of(job)
        self.assertEqual(result["state"], "done")
        self.assertEqual(len(json.loads(result["peaks"])), 88)
        s.update(ids[0], **result)
        url = "/api/audio/" + ids[0]
        with self.assertRaises(web.HTTPNotFound):
            await request(url, b)
        self.assertEqual((await request(url, a)).content_type, "audio/mpeg")
        (s.D / "pause").touch()
        with self.assertRaises(web.HTTPServiceUnavailable):
            await request("/api/create", a, payload)

    def test_models(self):
        graph = json.loads((s.ROOT / "workflow.json").read_text())
        info = {"MiniMaxMusic3TextEncode": {}}
        for nid, key in [
            ("37:3", "clip_name"),
            ("37:6", "unet_name"),
            ("37:7", "vae_name"),
        ]:
            node = graph[nid]
            info[node["class_type"]] = {
                "input": {"required": {key: [[node["inputs"][key]]]}}
            }
        with patch.object(s.m, "api", return_value=info):
            self.assertTrue(s.check())
            info["CLIPLoader"]["input"]["required"]["clip_name"] = [[]]
            self.assertFalse(s.check())


def tearDownModule():
    s.DB.close()
    tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
