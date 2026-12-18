"use strict";
const $ = (id) => document.getElementById(id),
  audio = $("audio"),
  say = (text) => ($("notice").textContent = text);
const time = (sec) =>
  [Math.floor((sec || 0) / 60), Math.floor((sec || 0) % 60)]
    .map((x) => String(x).padStart(2, "0"))
    .join(":");
const tags = [...document.querySelectorAll("[data-tag]")];
let key,
  items = [],
  presets = [],
  selected = null,
  loaded = "",
  blob = "",
  busy = false,
  ready = false,
  last = "",
  polling = false,
  loadID = 0;
try {
  key = localStorage.getItem("music3-session");
} catch {}
if (!key) {
  key = Array.from(crypto.getRandomValues(new Uint8Array(32)), (v) =>
    v.toString(16).padStart(2, "0"),
  ).join("");
  try {
    localStorage.setItem("music3-session", key);
  } catch {
    say("浏览器未允许本地存储，关闭页面前请下载作品。");
  }
}
async function request(path, payload) {
  const res = await fetch("api/" + path, {
    headers: { "X-Music-Session": key, "Content-Type": "application/json" },
    method: payload ? "POST" : "GET",
    body: payload ? JSON.stringify(payload) : undefined,
    cache: "no-store",
  });
  if (!res.ok) throw Error((await res.text()).slice(0, 140) || "连接失败");
  return path.startsWith("audio/") ? res.blob() : res.json();
}
function toggle() {
  const b = $("inst").checked;
  $("lyrics").disabled = b;
  tags.forEach((t) => (t.disabled = b));
}
function fill(p) {
  for (const field of ["title", "style", "lyrics", "seconds"])
    $(field).value = p[field];
  $("seed").value = p.seed ?? "";
  $("count").value = "1";
  $("inst").checked = p.lyrics === "[Instrumental]";
  if ($("inst").checked) $("lyrics").value = "";
  toggle();
}
$("inst").onchange = toggle;
$("examples").onchange = (e) => {
  if (e.target.value !== "") {
    fill(presets[+e.target.value]);
    e.target.value = "";
    say("已载入示例，可直接修改。");
  }
};
tags.forEach(
  (t) =>
    (t.onclick = () => {
      let x = $("lyrics");
      x.focus();
      x.setRangeText(
        (x.selectionStart ? "\n" : "") + "[" + t.dataset.tag + "]\n",
        x.selectionStart,
        x.selectionEnd,
        "end",
      );
    }),
);
function reuse(p) {
  fill(p);
  say("已复用参数。清空种子可生成新的版本。");
  $("title").focus();
  $("create").scrollIntoView({ block: "nearest", behavior: "smooth" });
}
$("reuse").onclick = () => reuse(selected);
function mark() {
  $("play").textContent = audio.paused ? "▶" : "Ⅱ";
  $("play").setAttribute("aria-label", audio.paused ? "播放" : "暂停");
  for (let b of $("list").children) {
    let active = selected?.id === b.dataset.id;
    b.classList.toggle("active", active);
    const icon = b.querySelector(".mini");
    if (icon) icon.textContent = active && !audio.paused ? "Ⅱ" : "▶";
  }
}
function updateTime() {
  const pos = audio.currentTime / (audio.duration || 1);
  $("current").textContent = time(audio.currentTime);
  $("wave").setAttribute("aria-valuenow", Math.round(pos * 100));
  const bars = $("wave").children;
  for (let i = 0; i < bars.length; i++)
    bars[i].classList.toggle("lit", i < pos * bars.length);
}
function seek(fraction) {
  if (audio.duration)
    audio.currentTime = Math.min(1, Math.max(0, fraction)) * audio.duration;
}
$("wave").onclick = (e) => {
  const r = $("wave").getBoundingClientRect();
  seek((e.clientX - r.left) / r.width);
};
$("wave").onkeydown = (e) => {
  if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
    e.preventDefault();
    seek(
      (audio.currentTime + (e.key === "ArrowLeft" ? -5 : 5)) / audio.duration,
    );
  }
};
audio.ontimeupdate = updateTime;
audio.onplay = mark;
audio.onpause = mark;
async function play() {
  try {
    if (audio.paused) await audio.play();
    else audio.pause();
  } catch {
    say("暂时无法播放，请重新选择作品或下载 MP3。");
  }
}
$("play").onclick = play;
async function choose(song, autoplay) {
  if (song.id === loaded) {
    if (autoplay) await play();
    return;
  }
  const attempt = ++loadID;
  audio.pause();
  $("play").disabled = true;
  selected = song;
  mark();
  try {
    const data = await request("audio/" + song.id);
    if (attempt !== loadID) return;
    if (blob) URL.revokeObjectURL(blob);
    blob = URL.createObjectURL(data);
    audio.src = blob;
    loaded = song.id;
    $("deck").hidden = false;
    $("now").textContent = song.title;
    $("details").textContent =
      "AI 音乐 · " +
      time(song.duration) +
      (song.demo ? " · 试听示例" : " · V" + song.version);
    $("download").href = blob;
    $("download").download =
      "AI-" +
      song.title.replace(/[\\/:*?"<>|]/g, "_") +
      "-V" +
      song.version +
      "-" +
      song.seed +
      ".mp3";
    $("total").textContent = time(song.duration);
    $("wave").replaceChildren(
      ...song.peaks.map((h) => {
        const i = document.createElement("i");
        i.style.setProperty("--height", Math.max(7, h) + "%");
        return i;
      }),
    );
    updateTime();
    if (autoplay) await play();
  } catch (e) {
    selected = items.find((x) => x.id === loaded);
    say("读取音频失败，请重试。");
  } finally {
    if (attempt === loadID) {
      $("play").disabled = false;
      mark();
    }
  }
}
function paint() {
  const n = items.filter((x) => !x.demo).length;
  $("n").textContent = "(" + n + ")";
  const rows = items.map((s) => {
    const b = document.createElement("button");
    b.className = "track";
    b.dataset.id = s.id;
    b.innerHTML =
      '<span class="disc"></span><span class="meta"><strong></strong><small></small></span><span class="dur"></span>';
    b.querySelector("strong").textContent = s.title;
    b.querySelector("small").textContent =
      s.message ||
      (s.demo ? "试听示例 · " : "AI 音乐 · V" + s.version + " · ") +
        "种子 " +
        s.seed;
    b.querySelector(".dur").textContent = {
      done: time(s.duration),
      queued: s.ahead ? "前方 " + s.ahead + " 首" : "排队中",
      submitted: "已提交",
      running: "生成中",
      failed: "复用重试",
    }[s.state];
    if (s.state === "done") {
      const icon = document.createElement("span");
      icon.className = "mini";
      b.append(icon);
      b.onclick = () => choose(s, true);
    } else {
      b.onclick = () => reuse(s);
      b.title = "复用参数";
    }
    return b;
  });
  $("list").replaceChildren(...rows);
  mark();
  const newest = items.find((s) => s.state === "done");
  if (newest && (!selected || (audio.paused && selected.demo && !newest.demo)))
    choose(newest, false);
}
function connection(on) {
  ready = on;
  $("live").textContent = "MiniMax-Music3 " + (on ? "在线" : "连接中");
  $("live").classList.toggle("up", on);
  $("make").disabled = busy || !on;
}
async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const data = await request("state");
    connection(data.online);
    if (data.maintenance)
      $("live").textContent = "MiniMax-Music3 维护中 · 队列已保留";
    if (!presets.length) {
      presets = data.presets;
      presets.forEach((p, i) => $("examples").add(new Option(p.title, i)));
      fill(presets[0]);
    }
    items = data.items;
    const stamp = items
      .map((i) => [i.id, i.state, i.ahead].join("/"))
      .join("|");
    if (stamp !== last || !last) {
      last = stamp;
      paint();
    }
  } catch (e) {
    connection(false);
    say("连接中断，正在重连。");
  } finally {
    polling = false;
  }
}
$("create").onsubmit = async (e) => {
  e.preventDefault();
  if (busy || !ready) return;
  busy = true;
  connection(ready);
  say("正在提交…");
  try {
    const payload = Object.fromEntries(
      ["title", "style", "lyrics", "seconds", "seed", "count"].map((k) => [
        k,
        $(k).value,
      ]),
    );
    if ($("inst").checked) payload.lyrics = "[Instrumental]";
    const ids = await request("create", payload);
    say("已提交 " + ids.length + " 个版本，可在作品列表查看进度。");
    await refresh();
    if (innerWidth < 841) $("library").scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    say(err.message);
  } finally {
    busy = false;
    connection(ready);
  }
};
async function loop() {
  await refresh();
  setTimeout(
    loop,
    document.hidden
      ? 15000
      : items.some((s) => !["done", "failed"].includes(s.state))
        ? 2400
        : 8000,
  );
}
loop();
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
