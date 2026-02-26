#!/usr/bin/env python3
"""Fetch Bilibili subtitle and generate a paragraph-segmented lecture transcript."""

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


def parse_bvid(value: str) -> str:
    m = re.search(r"BV[0-9A-Za-z]{10}", value.strip())
    if m:
        return m.group(0)
    raise ValueError("Cannot find BV id from input. Provide BV id or bilibili video URL.")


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


def extract_theme(title: str) -> str:
    t = title.strip()
    if "：" in t:
        t = t.split("：", 1)[1]
    m = re.search(r"《([^》]+)》", t)
    if m:
        return m.group(1)
    t = re.sub(r"\（.*?\）|\(.*?\)", "", t)
    return t.strip() or title


def build_product_base_name(title: str) -> str:
    author = ""
    theme = extract_theme(title).replace("的故事", "").strip()
    if "：" in title:
        author = title.split("：", 1)[0]
    author = re.sub(r"^\d+[.\s]*", "", author).strip()
    base = (author + theme).strip() or "学术讲座"
    base = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "", base)
    return base or "学术讲座"


# --------------- lecture-specific functions ---------------


def segment_paragraphs(subtitle_body: List[Dict], gap_threshold: float = 3.0) -> List[List[Dict]]:
    """Split subtitle items into paragraphs based on time gaps.

    A new paragraph starts when the gap between two consecutive items
    exceeds *gap_threshold* seconds.
    """
    if not subtitle_body:
        return []
    paragraphs: List[List[Dict]] = [[subtitle_body[0]]]
    for prev, cur in zip(subtitle_body, subtitle_body[1:]):
        prev_end = prev.get("to", prev.get("from", 0))
        cur_start = cur.get("from", 0)
        if cur_start - prev_end > gap_threshold:
            paragraphs.append([])
        paragraphs[-1].append(cur)
    return paragraphs


def fmt_ts(seconds: float) -> str:
    m, s = int(seconds) // 60, int(seconds) % 60
    return f"{m:02d}:{s:02d}"


def build_raw_subtitle(subtitle_body: List[Dict]) -> str:
    lines = []
    for item in subtitle_body:
        f = item.get("from", 0)
        t = item.get("to", 0)
        content = str(item.get("content", "")).strip()
        if content:
            lines.append(f"[{fmt_ts(f)}-{fmt_ts(t)}] {content}")
    return "\n".join(lines)


def build_lecture_transcript(paragraphs: List[List[Dict]]) -> str:
    """Build a lecture transcript with paragraph breaks and timestamps."""
    parts = ["【讲座逐字稿】", ""]
    for para in paragraphs:
        if not para:
            continue
        ts = fmt_ts(para[0].get("from", 0))
        texts = [str(item.get("content", "")).strip() for item in para]
        body = "".join(texts)
        # basic punctuation cleanup
        body = re.sub(r"[，]{2,}", "，", body)
        parts.append(f"[{ts}] {body}")
        parts.append("")
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch Bilibili subtitle and generate lecture transcript.")
    parser.add_argument("input", help="BV id or bilibili video URL")
    parser.add_argument("--outdir", default=".", help="output root dir (default: current dir)")
    parser.add_argument("--start", type=float, default=0, help="start time in seconds (default: 0)")
    parser.add_argument("--end", type=float, default=0, help="end time in seconds (default: 0 = entire video)")
    args = parser.parse_args()

    bvid = parse_bvid(args.input)
    cookie = load_cookie()

    info = get_video_info(bvid, cookie)
    title = info.get("title", bvid)
    pages = info.get("pages", [])
    if not pages:
        raise RuntimeError("No pages found.")

    cid = pages[0]["cid"]
    subtitle_url = get_subtitle_url(cid, cookie)
    subtitle_body = fetch_subtitle_body(subtitle_url)
    if args.start > 0 or args.end > 0:
        end = args.end if args.end > 0 else float("inf")
        subtitle_body = [x for x in subtitle_body if x.get("from", 0) >= args.start and x.get("from", 0) < end]
    if not subtitle_body:
        raise RuntimeError("Subtitle body is empty.")

    base_name = build_product_base_name(title)
    out_dir = Path(args.outdir) / "bili_temp" / base_name
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. raw subtitle
    raw_subtitle_file = out_dir / f"{base_name}原始字幕.txt"
    raw_subtitle_file.write_text(build_raw_subtitle(subtitle_body), encoding="utf-8")

    # 2. lecture transcript (paragraph-segmented)
    paragraphs = segment_paragraphs(subtitle_body, gap_threshold=3.0)
    transcript_file = out_dir / f"{base_name}讲座逐字稿.txt"
    transcript_file.write_text(build_lecture_transcript(paragraphs), encoding="utf-8")

    print("RESULT_JSON:" + json.dumps({
        "bvid": bvid,
        "title": title,
        "cid": cid,
        "base_name": base_name,
        "files": {
            "raw_subtitle": str(raw_subtitle_file),
            "lecture_transcript": str(transcript_file),
        },
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
