#!/usr/bin/env python3
"""Detect segment boundaries in a Bilibili video subtitle.

Analyzes subtitle text to find transitions between classroom recording
(teacher-student dialogue) and lecture (single-speaker talk) segments.

Uses sliding-window analysis of utterance length and classroom keyword density.
"""

import argparse
import json
import os
import re
from pathlib import Path
from typing import Dict, List

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)
COOKIE_FILE = os.path.expanduser("~/.openclaw/workspace/bilibili_cookie.txt")

# --- shared helpers (copied from sibling scripts) ---

def parse_bvid(value: str) -> str:
    m = re.search(r"BV[0-9A-Za-z]{10}", value.strip())
    if m:
        return m.group(0)
    raise ValueError("Cannot find BV id from input.")


def load_cookie() -> str:
    if os.path.exists(COOKIE_FILE):
        return Path(COOKIE_FILE).read_text(encoding="utf-8").strip()
    return ""


def http_json(url: str, *, params: Dict = None, cookie: str = "") -> Dict:
    headers = {"User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com/"}
    if cookie:
        headers["Cookie"] = cookie
    resp = requests.get(url, params=params, headers=headers, timeout=20)
    resp.raise_for_status()
    return resp.json()


def get_video_info(bvid: str, cookie: str) -> Dict:
    data = http_json("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}, cookie=cookie)
    if data.get("code") != 0:
        raise RuntimeError(f"view api failed: code={data.get('code')} msg={data.get('message')}")
    return data["data"]


def get_subtitle_url(cid: int, cookie: str) -> str:
    data = http_json("https://api.bilibili.com/x/v2/dm/view", params={"oid": cid, "type": 1}, cookie=cookie)
    if data.get("code") != 0:
        raise RuntimeError(f"dm/view api failed: code={data.get('code')} msg={data.get('message')}")
    subtitles = data.get("data", {}).get("subtitle", {}).get("subtitles", [])
    if not subtitles:
        raise RuntimeError("No subtitle found for this video.")
    target = next((s for s in subtitles if "zh" in str(s.get("lan", ""))), subtitles[0])
    subtitle_url = target.get("subtitle_url", "")
    if subtitle_url.startswith("//"):
        subtitle_url = "https:" + subtitle_url
    if not subtitle_url:
        raise RuntimeError("Subtitle URL is empty.")
    return subtitle_url


def fetch_subtitle_body(subtitle_url: str) -> List[Dict]:
    data = requests.get(subtitle_url, timeout=20).json()
    return [x for x in data.get("body", []) if str(x.get("content", "")).strip()]


# --- segment detection logic ---

# Keywords indicating classroom interaction (teacher speaking to students)
CLASSROOM_KEYWORDS = [
    "同学们", "老师好", "举手", "谁来", "谁能", "你来说", "你说说",
    "大点声", "下课", "起立", "请坐", "我请", "开始吧", "写在本子上",
    "老师再见", "小朋友", "你们组", "同桌", "上台", "板演",
    "打开书", "翻到", "看黑板", "写答案",
]

# Keywords indicating lecture/training (speaker addressing teacher audience or discussing pedagogy)
LECTURE_KEYWORDS = [
    "老师们", "课程标准", "核心素养", "教学理论", "教材分析", "教学建议",
    "教学设计", "课型", "学段", "教学目标", "知识点", "教研",
    "新课标", "课标", "教学策略", "培训", "讲座", "汇报",
    "跟大家分享", "跟大家汇报", "我来讲", "做一个分享",
    "做一个交流", "做个汇报", "教材", "单元", "评价",
]


def fmt_ts(seconds: float) -> str:
    h = int(seconds) // 3600
    m = (int(seconds) % 3600) // 60
    s = int(seconds) % 60
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def detect_segments(subtitle_body: List[Dict], window_sec: float = 120.0) -> List[Dict]:
    """Detect classroom vs lecture segments using sliding window analysis.

    Returns a list of segments, each with:
      - type: "classroom" or "lecture"
      - start: start time in seconds
      - end: end time in seconds
      - start_ts: formatted start time
      - end_ts: formatted end time
    """
    if not subtitle_body:
        return []

    total_start = subtitle_body[0].get("from", 0)
    total_end = subtitle_body[-1].get("to", subtitle_body[-1].get("from", 0))

    # Build per-window features
    windows = []
    t = total_start
    while t < total_end:
        w_end = t + window_sec
        items = [x for x in subtitle_body if x.get("from", 0) >= t and x.get("from", 0) < w_end]
        if items:
            texts = [str(x.get("content", "")).strip() for x in items]
            n = len(texts)
            classroom_hits = sum(1 for tx in texts for kw in CLASSROOM_KEYWORDS if kw in tx)
            lecture_hits = sum(1 for tx in texts for kw in LECTURE_KEYWORDS if kw in tx)
            windows.append({
                "start": t,
                "end": min(w_end, total_end),
                "n_items": n,
                "classroom_density": classroom_hits / n if n else 0,
                "lecture_density": lecture_hits / n if n else 0,
            })
        t += window_sec

    if not windows:
        return [{"type": "unknown", "start": total_start, "end": total_end,
                 "start_ts": fmt_ts(total_start), "end_ts": fmt_ts(total_end)}]

    # Classify each window using differential score
    # Positive = classroom-leaning, negative = lecture-leaning
    for w in windows:
        diff = w["classroom_density"] - w["lecture_density"]
        w["diff_score"] = diff
        w["type"] = "classroom" if diff > 0 else "lecture"

    # Merge consecutive same-type windows into segments
    segments = []
    cur_type = windows[0]["type"]
    cur_start = windows[0]["start"]
    cur_end = windows[0]["end"]

    for w in windows[1:]:
        if w["type"] == cur_type:
            cur_end = w["end"]
        else:
            segments.append({
                "type": cur_type,
                "start": cur_start,
                "end": cur_end,
                "start_ts": fmt_ts(cur_start),
                "end_ts": fmt_ts(cur_end),
            })
            cur_type = w["type"]
            cur_start = w["start"]
            cur_end = w["end"]

    segments.append({
        "type": cur_type,
        "start": cur_start,
        "end": cur_end,
        "start_ts": fmt_ts(cur_start),
        "end_ts": fmt_ts(cur_end),
    })

    # Filter out very short segments (< 10 minutes) — likely noise, merge into neighbors
    MIN_DURATION = 600
    filtered = []
    for seg in segments:
        duration = seg["end"] - seg["start"]
        if duration < MIN_DURATION and filtered:
            # Merge into previous segment
            filtered[-1]["end"] = seg["end"]
            filtered[-1]["end_ts"] = seg["end_ts"]
        else:
            filtered.append(seg)

    # Re-merge consecutive same-type segments (may occur after short-segment merging)
    merged = [filtered[0]] if filtered else []
    for seg in filtered[1:]:
        if seg["type"] == merged[-1]["type"]:
            merged[-1]["end"] = seg["end"]
            merged[-1]["end_ts"] = seg["end_ts"]
        else:
            merged.append(seg)

    return merged


def main() -> None:
    parser = argparse.ArgumentParser(description="Detect classroom/lecture segments in a Bilibili video.")
    parser.add_argument("input", help="BV id or bilibili video URL")
    parser.add_argument("--window", type=float, default=120, help="analysis window size in seconds (default: 120)")
    args = parser.parse_args()

    bvid = parse_bvid(args.input)
    cookie = load_cookie()

    info = get_video_info(bvid, cookie)
    title = info.get("title", bvid)
    pages = info.get("pages", [])
    if not pages:
        raise RuntimeError("No pages found.")

    cid = pages[0]["cid"]
    duration = info.get("duration", 0)
    subtitle_url = get_subtitle_url(cid, cookie)
    subtitle_body = fetch_subtitle_body(subtitle_url)
    if not subtitle_body:
        raise RuntimeError("Subtitle body is empty.")

    segments = detect_segments(subtitle_body, window_sec=args.window)

    print("RESULT_JSON:" + json.dumps({
        "bvid": bvid,
        "title": title,
        "duration": duration,
        "duration_ts": fmt_ts(duration),
        "segments": segments,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
