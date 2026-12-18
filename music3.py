#!/usr/bin/env python3
"""GPUFree / MiniMax-Music3 - only contacts the loopback ComfyUI server."""

import argparse
import json
import os
import secrets
import time
import uuid
from pathlib import Path
from urllib import error, request

ROOT = Path(__file__).resolve().parent
OUT = (
    Path(os.environ.get("MUSIC_DATA", ROOT / "data")).expanduser().resolve() / "output"
)
URL = "http://127.0.0.1:8188"
PRESETS = json.loads((ROOT / "presets.json").read_text())


def api(route, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = request.Request(
        URL + route, body, headers={"Content-Type": "application/json"}
    )
    try:
        with request.urlopen(req, timeout=20) as res:
            return json.load(res)
    except error.HTTPError as ex:
        raise RuntimeError(f"ComfyUI HTTP {ex.code} on {route}") from ex


def ready():
    try:
        api("/system_stats")
    except error.URLError as e:
        raise RuntimeError("请先启动 ComfyUI，确认它监听本机 8188 端口") from e
    if not api("/object_info/MiniMaxMusic3TextEncode"):
        raise RuntimeError("缺少 Music 3 节点")


def generate(style, lyrics, seconds=45, seed=None):
    if not style.strip() or not lyrics.strip() or not 5 <= seconds <= 300:
        raise ValueError("请检查曲风、歌词和时长（5 到 300 秒）")
    ready()
    graph = json.loads((ROOT / "workflow.json").read_text())
    seed = secrets.randbits(44) if seed is None else int(seed)
    graph["37:13"]["inputs"].update(
        caption=style, lyrics=lyrics, max_duration=int(seconds)
    )
    graph["37:38"]["inputs"]["seed"] = seed
    graph["35"]["inputs"]["filename_prefix"] = "audio/Music3_" + str(seed)
    job = api("/prompt", {"prompt": graph, "client_id": str(uuid.uuid4())})["prompt_id"]
    print("MiniMax-Music3 · AI 生成音乐 · 种子", seed, "· 任务", job, flush=True)
    start = time.monotonic()
    while time.monotonic() - start < 3600:
        item = api("/history/" + job).get(job)
        if item:
            status = item.get("status", {})
            if status.get("status_str") == "error":
                for typ, e in status.get("messages", []):
                    if typ == "execution_error":
                        raise RuntimeError(
                            str(e.get("node_type"))
                            + ": "
                            + str(e.get("exception_message"))[:850]
                        )
                raise RuntimeError("生成失败，查看 ComfyUI 日志获取详情")
            for info in item.get("outputs", {}).values():
                for entry in info.get("audio", []):
                    result = (
                        OUT / entry.get("subfolder", "") / entry["filename"]
                    ).resolve()
                    if (
                        OUT in result.parents
                        and result.is_file()
                        and result.stat().st_size > 1024
                    ):
                        print(
                            "完成，用时 %.1f 秒" % (time.monotonic() - start),
                            str(result),
                            flush=True,
                        )
                        return result
            raise RuntimeError("生成完成但未找到音频文件，请检查 /history/" + job)
        time.sleep(2)
    raise TimeoutError("超过 60 分钟，原任务可能仍在运行，任务 " + job)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--preset", type=int, choices=[1, 2, 3], default=1)
    p.add_argument("--style")
    p.add_argument("--lyrics-file", type=Path)
    p.add_argument("--seconds", type=int)
    p.add_argument("--seed", type=int)
    a = p.parse_args()
    style, lyrics, duration = list(PRESETS.values())[a.preset - 1]
    generate(
        a.style or style,
        a.lyrics_file.read_text() if a.lyrics_file else lyrics,
        a.seconds if a.seconds is not None else duration,
        a.seed,
    )
