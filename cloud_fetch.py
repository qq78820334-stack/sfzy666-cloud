# -*- coding: utf-8 -*-
"""SFZY666 cloud fetch: RSS -> captions -> password -> unlock API -> cloud/state.json."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_PATH = ROOT / "cloud" / "state.json"

RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id=UCOQ5AdvDNOfyEAJY5SDXVZg"
SITE_URL = "https://sfzy.toolspile.com/"
API_URL = "https://sfzyapi.toolspile.com"
INSTANCES = [
    "https://yt.chocolatemoo53.com",
    "https://invidious.nerdvpn.de",
    "https://inv.nadeko.net",
    "https://invidious.tiekoetter.com",
    "https://invidious.f5.si",
    "https://invidious.materialio.us",
    "https://yewtu.be",
]
INSTANCE_TIMEOUT = 12
RESOURCE_NAMES = ["V2ray-Karing", "Clash-Verge", "Shadowrocket"]
TAIL_SECONDS = 35
TIMEOUT = 30
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def http_get(url: str, headers: dict[str, str] | None = None, timeout: int | None = None) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def http_post_json(url: str, body: dict) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={
            "User-Agent": UA, "Content-Type": "application/json", "Accept": "application/json",
            "Origin": SITE_URL.rstrip("/"), "Referer": SITE_URL,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw.decode("utf-8")) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return e.code, {"raw": raw.decode("utf-8", errors="replace")}


def latest_video() -> dict[str, str]:
    status, raw = http_get(RSS_URL, {"Accept": "application/rss+xml"})
    if status != 200:
        raise RuntimeError(f"RSS HTTP {status}")
    root = ET.fromstring(raw)
    ns = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    entry = root.find("atom:entry", ns)
    if entry is None:
        raise RuntimeError("RSS 无视频条目")
    title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
    published = (entry.findtext("atom:published", default="", namespaces=ns) or "").strip()
    link = entry.find("atom:link", ns)
    href = link.attrib.get("href", "") if link is not None else ""
    m = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", href)
    video_id = m.group(1) if m else entry.findtext("yt:videoId", default="", namespaces=ns)
    if not video_id:
        raise RuntimeError("无法解析视频 ID")
    return {"id": video_id, "title": title, "published": published,
            "url": f"https://www.youtube.com/watch?v={video_id}"}


def parse_vtt(text: str) -> list[dict[str, float | str]]:
    segments: list[dict[str, float | str]] = []
    seen: set[str] = set()
    for block in re.split(r"\n\s*\n", text):
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        time_line = next((x for x in lines if "-->" in x), "")
        m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)\s+-->(\d+):(\d+):(\d+(?:\.\d+)?)", time_line)
        if not m:
            continue
        start = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        end = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + float(m.group(6))
        captions = [x for x in lines if "-->" not in x and not x.startswith(("WEBVTT", "Kind:", "Language:"))]
        clean = re.sub(r"<[^>]+>?", "", " ".join(captions)).strip()
        if clean and clean not in seen:
            seen.add(clean)
            segments.append({"start": round(start, 2), "end": round(end, 2), "text": clean})
    return segments


def caption_segments(video_id: str) -> list[dict[str, float | str]]:
    errors: list[str] = []
    for round_no in range(2):
        for instance in INSTANCES:
            try:
                status, meta_raw = http_get(f"{instance}/api/v1/videos/{video_id}", timeout=INSTANCE_TIMEOUT)
                if status != 200:
                    raise RuntimeError(f"HTTP {status}")
                meta = json.loads(meta_raw.decode("utf-8"))
                captions = meta.get("captions") or []
                if not captions:
                    raise RuntimeError("无字幕轨道")
                caption_url = captions[0].get("url", "")
                status, raw = http_get(instance.rstrip("/") + caption_url, {"Accept": "text/vtt,*/*"}, timeout=INSTANCE_TIMEOUT)
                if status != 200:
                    raise RuntimeError(f"字幕 HTTP {status}")
                segments = parse_vtt(raw.decode("utf-8", errors="replace"))
                if segments:
                    return segments
                raise RuntimeError("字幕解析为空")
            except Exception as e:
                errors.append(f"{instance}: {e}")
        if round_no == 0:
            time.sleep(6)
    raise RuntimeError(f"字幕源失败: {' | '.join(errors[-5:])}")


def extract_passwords(segments: list[dict[str, float | str]]) -> list[str]:
    if not segments:
        return []
    last_start = max(float(s["start"]) for s in segments)
    source = [s for s in segments if float(s["end"]) >= last_start - TAIL_SECONDS] or segments
    candidates: list[str] = []
    seen: set[str] = set()

    def add(value: str) -> None:
        value = value.strip().strip("，。！？、：:“”‘’《》()[]【】.")
        if (value and value not in seen and re.fullmatch(r"[A-Za-z0-9_-]{4,12}", value)
                and re.search(r"\d", value)):
            seen.add(value)
            candidates.append(value)

    digit_re = re.compile(r"\b(\d{4,8})\b")
    mixed_re = re.compile(r"\b([A-Za-z0-9_-]*\d[A-Za-z0-9_-]{3,11})\b")
    for seg in source:
        text = str(seg["text"])
        for m in digit_re.finditer(text):
            add(m.group(1))
        for m in mixed_re.finditer(text):
            add(m.group(1))
    return candidates


def unlock(pwd: str) -> str:
    status, payload = http_post_json(API_URL, {"pwd": pwd})
    if status == 200 and payload.get("success") and isinstance(payload.get("data"), str):
        return payload["data"].strip()
    raise RuntimeError(f"口令未通过: HTTP {status}, payload={payload}")


def main() -> int:
    video = latest_video()
    old = json.loads(STATE_PATH.read_text(encoding="utf-8")) if STATE_PATH.exists() else {}
    if old.get("status") == "success" and old.get("latest_video_id") == video["id"]:
        print(f"cloud state already current: {video['id']}")
        return 0

    manual_pwd = os.environ.get("SFZY_PWD", "").strip()

    # Secret is only one of the candidates now: captions keep working when the
    # password rotates daily and the secret goes stale.
    candidates: list[str] = []
    caption_error = ""
    try:
        candidates.extend(extract_passwords(caption_segments(video["id"])))
    except Exception as e:
        caption_error = str(e)
    if manual_pwd:
        candidates.insert(0, manual_pwd)

    deduped: list[str] = []
    for pwd in candidates:
        if pwd not in deduped:
            deduped.append(pwd)
    candidates = deduped
    if not candidates:
        raise RuntimeError(
            f"未提取到候选口令；字幕错误: {caption_error or '无'}；可配置 Secret SFZY_PWD 兜底"
        )

    data, used_pwd, errors = "", "", []
    for pwd in candidates:
        try:
            data = unlock(pwd)
            used_pwd = pwd
            break
        except Exception as e:
            errors.append(f"{pwd} -> {e}")
    if not data:
        raise RuntimeError(
            "所有候选口令失败: " + " | ".join(errors) + f"（字幕错误: {caption_error or '无'}）"
        )

    ids = [x.strip() for x in data.split("|") if x.strip()]
    resources = []
    for index, file_id in enumerate(ids):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", file_id):
            continue
        name = RESOURCE_NAMES[index] if index < len(RESOURCE_NAMES) else f"resource-{index + 1}"
        resources.append({
            "name": name,
            "file_id": file_id,
            "drive_url": f"https://drive.google.com/uc?export=download&id={urllib.parse.quote(file_id)}",
            "preview_url": f"https://drive.google.com/file/d/{urllib.parse.quote(file_id)}/view?usp=drive_link",
        })

    v2ray = next((x for x in resources if x["name"] == "V2ray-Karing"), None)
    state = {
        "status": "success",
        "latest_video_id": video["id"],
        "video_title": video["title"],
        "video_url": video["url"],
        "published": video["published"],
        "password": used_pwd,
        "v2ray_subscription_url": v2ray["drive_url"] if v2ray else "",
        "resources": resources,
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "source": "github-actions",
        "error": "",
    }
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "success", "video_id": video["id"], "resources": len(resources)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        msg = f"cloud fetch failed: {e}"
        # ::error:: surfaces the reason in the Actions annotation, readable without logs.
        print(f"::error::{msg}")
        print(msg, file=sys.stderr)
        sys.exit(1)
