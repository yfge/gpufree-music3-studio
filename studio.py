"""Music 3 for GPUFree. A single worker owns the durable queue and a private Comfy instance."""

import asyncio
import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import time
import unicodedata
import uuid

from aiohttp import web

import music3 as m

ROOT = m.ROOT
D = m.OUT.parent
D.mkdir(parents=True, exist_ok=True)
DB = sqlite3.connect(D / "studio.sqlite3", isolation_level=None, timeout=10)
DB.row_factory = sqlite3.Row
DB.executescript("""PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS song(id TEXT PRIMARY KEY, owner TEXT, created REAL, title TEXT, style TEXT, lyrics TEXT, seconds INTEGER, seed INTEGER, version INTEGER, state TEXT, prompt TEXT, file TEXT, duration REAL, peaks TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS song_session ON song(owner,created);
CREATE INDEX IF NOT EXISTS song_state ON song(state,created);""")
PRESETS = [
    dict(title=k.split(" · ")[0][3:], style=style, lyrics=lyrics, seconds=duration)
    for k, (style, lyrics, duration) in m.PRESETS.items()
]
ONLINE = False


def row(sql, *args):
    return DB.execute(sql, args).fetchone()


def update(i, **fields):
    DB.execute(
        "UPDATE song SET " + ",".join(k + "=?" for k in fields) + " WHERE id=?",
        (*fields.values(), i),
    )


def add(owner, p, seed, v=1):
    i = uuid.uuid4().hex
    DB.execute(
        "INSERT INTO song(id,owner,created,title,style,lyrics,seconds,seed,version,state) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            i,
            owner,
            time.time(),
            p["title"],
            p["style"],
            p["lyrics"],
            p["seconds"],
            seed,
            v,
            "queued",
        ),
    )
    return i


def measure(path):
    path = path.resolve()
    if m.OUT not in path.parents or not path.is_file() or path.suffix != ".mp3":
        raise ValueError("invalid file")
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(path),
            "-ac",
            "1",
            "-ar",
            "8000",
            "-f",
            "u8",
            "-",
        ],
        timeout=40,
    )
    if len(raw) < 4000:
        raise ValueError("empty")
    n = len(raw)
    peaks = []
    for k in range(88):
        block = raw[k * n // 88 : (k + 1) * n // 88]
        peaks.append(math.sqrt(sum((v - 128) ** 2 for v in block) / len(block)))
    high = max(peaks)
    if high < 0.15:
        raise ValueError("silent")
    return dict(
        file=path.name,
        duration=round(n / 8000, 2),
        peaks=json.dumps([round(100 * x / high) for x in peaks]),
        state="done",
        message="",
    )


def render(song):
    graph = json.loads((ROOT / "workflow.json").read_text())
    graph["37:13"]["inputs"].update(
        caption=song["style"], lyrics=song["lyrics"], max_duration=song["seconds"]
    )
    graph["37:38"]["inputs"]["seed"] = song["seed"]
    graph["35"]["inputs"]["filename_prefix"] = "audio/AI_Music3_" + song["id"]
    return m.api("/prompt", {"prompt": graph, "client_id": song["id"]})["prompt_id"]


def status_of(s):
    job = s["prompt"]
    item = m.api("/history/" + job).get(job)
    if item:
        if item.get("status", {}).get("status_str") == "error":
            print(
                "inference error",
                s["id"],
                [
                    str(msg.get("node_type"))
                    for kind, msg in item["status"].get("messages", [])
                    if kind == "execution_error"
                ],
                flush=True,
            )
            return dict(state="failed", message="推理失败，试试缩短时长后重新生成")
        for info in item.get("outputs", {}).values():
            for a in info.get("audio", []):
                return measure(m.OUT / a.get("subfolder", "") / a["filename"])
    q = m.api("/queue")
    if any(r[1] == job for r in q["queue_running"]):
        return dict(state="running")
    if any(r[1] == job for r in q["queue_pending"]):
        return dict(state="submitted")
    if m.api("/history/" + job).get(job):
        return dict(state="running")
    paths = list((m.OUT / "audio").glob("AI_Music3_" + s["id"] + "_*.mp3"))
    if paths:
        return measure(paths[0])
    return dict(state="failed", message="任务中断，可复用参数重试")


def check():
    nodes = m.api("/object_info/MiniMaxMusic3TextEncode")
    if "MiniMaxMusic3TextEncode" not in nodes:
        return False
    graph = json.loads((ROOT / "workflow.json").read_text())
    for node, field in [
        ("37:3", "clip_name"),
        ("37:6", "unet_name"),
        ("37:7", "vae_name"),
    ]:
        loader = graph[node]["class_type"]
        spec = m.api("/object_info/" + loader)[loader]["input"]["required"][field]
        choices = spec[0] if isinstance(spec[0], list) else spec[1]["options"]
        if graph[node]["inputs"][field] not in choices:
            return False
    return True


async def worker():
    global ONLINE
    last = 0
    while True:
        if (D / "pause").exists():
            ONLINE = False
            await asyncio.sleep(1)
            continue
        song = None
        try:
            if not ONLINE or time.monotonic() - last > 15:
                ONLINE = await asyncio.to_thread(check)
                last = time.monotonic()
            if ONLINE:
                song = row(
                    "SELECT * FROM song WHERE state IN ('submitted','running','queued') ORDER BY (state='queued'),created LIMIT 1"
                )
                if song and song["state"] == "queued":
                    prompt = await asyncio.to_thread(render, song)
                    update(song["id"], state="submitted", prompt=prompt)
                elif song:
                    change = await asyncio.to_thread(status_of, song)
                    if change["state"] != song["state"]:
                        update(song["id"], **change)
        except (m.error.URLError, TimeoutError, ConnectionError):
            ONLINE = False
        except Exception as exc:
            print("worker:", type(exc).__name__, str(exc)[:300], flush=True)
            if song is None:
                ONLINE = False
            if song:
                update(song["id"], state="failed", message="处理失败，请复用参数后重试")
        await asyncio.sleep(1 if ONLINE else 3)


@web.middleware
async def guarded(req, handler):
    if req.path.startswith("/api/"):
        key = req.headers.get("X-Music-Session", "")
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise web.HTTPBadRequest(text="请从创作页面访问")
        req["owner"] = hashlib.sha256(key.encode()).hexdigest()
    resp = await handler(req)
    resp.headers.update(
        {
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; frame-ancestors 'none'",
        }
    )
    return resp


async def files(req):
    name = {"/": "index.html", "/studio.css": "studio.css", "/studio.js": "studio.js"}[
        req.path
    ]
    return web.FileResponse(ROOT / name)


async def state(req):
    own = req["owner"]
    jobs = [
        dict(s)
        for s in DB.execute(
            "SELECT id,title,style,lyrics,seconds,seed,version,created,state,duration,peaks,message,0 AS demo FROM song WHERE owner=? ORDER BY created DESC LIMIT 100",
            (own,),
        )
    ]
    for j in jobs:
        if j["peaks"]:
            j["peaks"] = json.loads(j["peaks"])
        if j["state"] == "queued":
            j["ahead"] = row(
                "SELECT COUNT(*) FROM song WHERE state IN ('running','submitted','queued') AND created<?",
                j["created"],
            )[0]
    return web.json_response(
        dict(
            online=ONLINE and not (D / "pause").exists(),
            maintenance=(D / "pause").exists(),
            presets=PRESETS,
            items=jobs,
        )
    )


def guard(p):
    text = unicodedata.normalize(
        "NFKC", " ".join((p["title"], p["style"], p["lyrics"]))
    ).casefold()
    if re.search(
        r"(?:克隆|复刻|冒充|仿冒|模仿|复制).{0,16}(?:嗓音|歌声|声音|声线|音色)|(?:voice clone|clone .{0,40}voice|impersonate|sound exactly like|imitate the voice of)|(?:原版|原唱|原曲|照搬).{0,8}(?:翻唱|照抄|歌词|扒谱|复刻)",
        text,
    ):
        raise web.HTTPBadRequest(
            text="请改用原创歌词，以声部、音色和唱法描述人声，不要仿冒特定人物或复刻原作。"
        )
    if re.search(
        r"招募恐怖分子|招募圣战士|煽动种族灭绝|教唆自杀|鼓励未成年人自残|儿童色情|child sexual abuse material|recruit for terrorism",
        text,
    ):
        raise web.HTTPBadRequest(text="该描述涉及限制用途，无法提交。请检查模型许可。")


async def generate(req):
    if (D / "pause").exists():
        raise web.HTTPServiceUnavailable(text="推理服务维护中，已有任务将保留")
    if not ONLINE:
        raise web.HTTPServiceUnavailable(text="模型服务正在启动，请稍后重试")
    if req.content_type != "application/json":
        raise web.HTTPBadRequest(text="格式不正确")
    try:
        data = await req.json()
        p = {k: data[k].strip() for k in ("title", "style", "lyrics")}
        p["seconds"] = int(data["seconds"])
        count = int(data.get("count", 1))
        seed = (
            int(data["seed"])
            if str(data.get("seed", "")).strip()
            else secrets.randbits(44)
        )
        if not (
            1 <= count <= 4 and 0 <= seed <= 2**53 - 5 and 5 <= p["seconds"] <= 300
        ):
            raise ValueError()
        if not (
            0 < len(p["title"]) <= 80
            and 0 < len(p["style"]) <= 3500
            and 0 < len(p["lyrics"]) <= 6500
        ):
            raise ValueError()
    except (ValueError, TypeError, AttributeError, KeyError, OverflowError):
        raise web.HTTPBadRequest(text="请检查歌曲名、风格、歌词、种子与时长")
    guard(p)
    if shutil.disk_usage(D).free < 2 * 1024**3:
        raise web.HTTPInsufficientStorage(text="数据盘剩余不足 2 GB")
    own = req["owner"]
    cutoff = time.time() - 600
    if (
        row("SELECT count(*) FROM song WHERE owner=? AND created>?", own, cutoff)[0]
        + count
        > 12
    ):
        raise web.HTTPTooManyRequests(text="每 10 分钟最多 12 个版本，请稍后重试")
    if (
        row(
            "SELECT count(*) FROM song WHERE state IN ('running','queued','submitted')"
        )[0]
        + count
        > 12
    ):
        raise web.HTTPTooManyRequests(text="队列已满，稍后再试")
    if row("SELECT count(*) FROM song WHERE created>?", cutoff)[0] + count > 40:
        raise web.HTTPTooManyRequests(text="生成过于频繁，请稍后再试")
    return web.json_response([add(own, p, seed + i, i + 1) for i in range(count)])


async def audio(req):
    r = row(
        "SELECT file FROM song WHERE id=? AND (owner=?) AND state='done'",
        req.match_info["id"],
        req["owner"],
    )
    if not r:
        raise web.HTTPNotFound()
    path = (m.OUT / "audio" / r["file"]).resolve()
    if not path.is_file() or path.parent != m.OUT / "audio" or path.suffix != ".mp3":
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Content-Type": "audio/mpeg"})


async def service(app):
    work = asyncio.create_task(worker())
    yield
    work.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await work
    DB.close()


def create_app():
    app = web.Application(middlewares=[guarded], client_max_size=48000)
    app.cleanup_ctx.append(service)
    for path in ("/", "/studio.css", "/studio.js"):
        app.router.add_get(path, files)
    app.router.add_get("/api/state", state)
    app.router.add_post("/api/create", generate)
    app.router.add_get("/api/audio/{id:[0-9a-f]{32}}", audio)
    return app


if __name__ == "__main__":
    web.run_app(
        create_app(),
        host=os.environ.get("MUSIC_HOST", "127.0.0.1"),
        port=7860,
        access_log=None,
    )
