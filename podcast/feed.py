"""Add a new episode to the podcast site and rebuild feed.xml.

    python -m podcast.feed NEW_DIR SITE_DIR BASE_URL

NEW_DIR holds DATE.mp3, DATE.json (notes) and DATE.chapters.json from brief_audio.
The site keeps its own state: BASE_URL/episodes.json lists the episodes already
published. Their files are downloaded from the live site, so no other storage is needed.
Env: KEEP (episodes in the feed, default 30), RATE_URL (optional rating page link).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo("Europe/Amsterdam")
TITLE = "Morning Ride News"


def _get(url: str, dest: Path | None = None):
    r = requests.get(url, timeout=120, stream=dest is not None)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    if dest is None:
        return r.json()
    with open(dest, "wb") as f:
        for chunk in r.iter_content(1 << 16):
            f.write(chunk)
    return dest


def _hms(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def item_xml(notes: dict, base: str, rate_url: str) -> str:
    date = notes["date"]
    d = dt.date.fromisoformat(date)
    pub = dt.datetime(d.year, d.month, d.day, 7, 0, tzinfo=TZ)
    lines = []
    for s in notes["segments"]:
        line = f"<b>{_hms(s['start'])}</b> {escape(s.get('title') or s.get('id', ''))}"
        if s.get("summary") and not s.get("stories"):
            line += f"<br/>{escape(s['summary'])}"
        for item in (s.get("stories") or [s]):
            if item is not s:
                line += f"<br/>• {escape(item.get('title', ''))}"
            links = [f'<a href="{escape(x["url"])}">{escape(x.get("name") or "source")}</a>'
                     for x in item.get("sources", []) if str(x.get("url", "")).startswith("https://")]
            if links:
                line += "<br/>" + " · ".join(links)
        lines.append(f"<p>{line}</p>")
    if rate_url:
        lines.append(f'<p><a href="{escape(rate_url)}">Rate today\'s stories</a></p>')
    title = f"{d.strftime('%a %d %b')}: {notes.get('title', '')}"
    return f"""  <item>
    <title>{escape(title)}</title>
    <guid isPermaLink="false">morning-ride-news-{date}-{notes['bytes']}</guid>
    <pubDate>{format_datetime(pub)}</pubDate>
    <enclosure url="{base}/{date}.mp3?v={notes['bytes']}" length="{notes['bytes']}" type="audio/mpeg"/>
    <itunes:duration>{notes['durationSec']}</itunes:duration>
    <podcast:chapters url="{base}/{date}.chapters.json?v={notes['bytes']}" type="application/json+chapters"/>
    <description><![CDATA[{"".join(lines)}]]></description>
  </item>"""


def build(new: Path, site: Path, base: str) -> None:
    base = base.rstrip("/")
    keep = int(os.environ.get("KEEP", "30"))
    rate_url = os.environ.get("RATE_URL", "")
    site.mkdir(parents=True, exist_ok=True)

    episodes = {n["date"]: n for n in (_get(f"{base}/episodes.json") or [])}
    for f in new.glob("*.json"):
        if not f.name.endswith(".chapters.json"):
            notes = json.loads(f.read_text())
            episodes[notes["date"]] = notes
    dates = sorted(episodes, reverse=True)[:keep]

    for date in dates:
        for name in (f"{date}.mp3", f"{date}.chapters.json"):
            if (new / name).exists():
                shutil.copy(new / name, site / name)
            elif _get(f"{base}/{name}", site / name) is None:
                print(f"missing {name} on the live site", file=sys.stderr)
    dates = [d for d in dates if (site / f"{d}.mp3").exists()]
    kept = [episodes[d] for d in dates]
    (site / "episodes.json").write_text(json.dumps(kept, ensure_ascii=False))

    now = format_datetime(dt.datetime.now(dt.timezone.utc))
    items = "\n".join(item_xml(n, base, rate_url) for n in kept)
    (site / "feed.xml").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
     xmlns:podcast="https://podcastindex.org/namespace/1.0">
<channel>
  <title>{TITLE}</title>
  <link>{escape(rate_url or base)}</link>
  <description>Private daily news briefing for the morning ride.</description>
  <language>en</language>
  <lastBuildDate>{now}</lastBuildDate>
  <itunes:author>Claude</itunes:author>
  <itunes:block>yes</itunes:block>
  <itunes:explicit>false</itunes:explicit>
  <itunes:image href="{base}/cover.png"/>
{items}
</channel>
</rss>
""")
    shutil.copy(Path(__file__).parent / "cover.png", site / "cover.png")
    print(f"feed.xml with {len(kept)} episodes")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    build(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
