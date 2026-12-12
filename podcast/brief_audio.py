"""Turn a brief written by the Claude scheduled task into one MP3 (free TTS).

    python -m podcast.brief_audio briefs/DATE.json out/

Input is the task's script.json: {"date", "title", "segments": [{"id", "lang",
"topic", "title", "summary", "sources", "text", ...}]}.

Writes out/DATE.mp3, out/DATE.json (episode notes with segment start times, no
spoken text) and out/DATE.chapters.json (Podcasting 2.0 chapters for AntennaPod).

Voices: Microsoft Edge neural voices through the free `edge-tts` package. If Edge
fails for a segment, that segment falls back to the offline Piper voices.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

EDGE_VOICES = {
    "en": os.environ.get("EDGE_VOICE_EN", "en-GB-RyanNeural"),
    "pl": os.environ.get("EDGE_VOICE_PL", "pl-PL-MarekNeural"),
}
PIPER_VOICES = {"en": "en_US-lessac-medium", "pl": "pl_PL-darkman-medium"}
GAP = 0.8          # seconds of silence after each segment
RATE = os.environ.get("EDGE_RATE", "+0%")


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def _duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(out.strip())


async def _edge(text: str, lang: str, out: Path) -> None:
    import edge_tts
    last = None
    for _ in range(3):
        try:
            await edge_tts.Communicate(text, EDGE_VOICES[lang], rate=RATE).save(str(out))
            if out.exists() and out.stat().st_size > 1000:
                return
        except Exception as e:  # network hiccups, throttling
            last = e
        await asyncio.sleep(3)
    raise RuntimeError(f"edge-tts failed: {last}")


def _piper(text: str, lang: str, out: Path) -> None:
    voices = Path(os.environ.get("PIPER_VOICES", Path.home() / "piper-voices"))
    name = PIPER_VOICES[lang]
    model = voices / f"{name}.onnx"
    if not model.exists():
        voices.mkdir(parents=True, exist_ok=True)
        subprocess.run([sys.executable, "-m", "piper.download_voices", "--download-dir", str(voices), name],
                       check=True)
    subprocess.run([sys.executable, "-m", "piper", "-m", str(model), "-f", str(out),
                    "--sentence-silence", "0.25"], input=text.encode(), check=True, capture_output=True)


def speak(text: str, lang: str, out: Path) -> str:
    """Write `text` as audio to `out` (any format ffmpeg reads). Returns the engine used."""
    try:
        asyncio.run(_edge(text, lang, out))
        return "edge"
    except Exception as e:
        print(f"  edge-tts failed ({e}); using Piper", file=sys.stderr)
        out = out.with_suffix(".wav")
        _piper(text, lang, out)
        return "piper"


def build(src: Path, outdir: Path) -> dict:
    brief = json.loads(src.read_text())
    date = brief["date"]
    outdir.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp())
    parts, segs, t = [], [], 0.0
    for i, seg in enumerate(brief["segments"]):
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        lang = seg.get("lang") if seg.get("lang") in EDGE_VOICES else "en"
        raw = work / f"s{i:02d}.mp3"
        engine = speak(text, lang, raw)
        if engine == "piper":
            raw = raw.with_suffix(".wav")
        norm = work / f"n{i:02d}.wav"
        _ffmpeg("-i", str(raw), "-af", f"apad=pad_dur={GAP}", "-ar", "24000", "-ac", "1", str(norm))
        dur = _duration(norm)
        parts.append(norm)
        meta = {k: v for k, v in seg.items() if k != "text"}
        meta.update(lang=lang, start=round(t, 2), dur=round(dur, 2), engine=engine)
        segs.append(meta)
        t += dur
        print(f"  {seg.get('id', i):<24} {lang} {dur:6.1f}s {engine}")
    if not parts:
        raise SystemExit("No spoken text in the brief")

    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    mp3 = outdir / f"{date}.mp3"
    _ffmpeg("-f", "concat", "-safe", "0", "-i", str(lst), "-af", "loudnorm=I=-16:TP=-1.5",
            "-ac", "1", "-ar", "24000", "-c:a", "libmp3lame", "-b:a", "64k",
            "-metadata", f"title={brief.get('title') or date}", "-metadata", "album=Morning Ride News",
            str(mp3))

    notes = {"date": date, "title": brief.get("title") or "Morning briefing",
             "durationSec": round(_duration(mp3)), "bytes": mp3.stat().st_size, "segments": segs}
    (outdir / f"{date}.json").write_text(json.dumps(notes, ensure_ascii=False, indent=1))
    chapters = {"version": "1.2.0", "chapters": [
        {"startTime": s["start"], "title": s.get("title") or s.get("id", ""),
         **({"url": s["sources"][0]["url"]} if s.get("sources") else {})}
        for s in segs
    ]}
    (outdir / f"{date}.chapters.json").write_text(json.dumps(chapters, ensure_ascii=False, indent=1))
    print(f"OK {mp3} {notes['durationSec']}s, {notes['bytes'] / 1e6:.1f} MB, {len(segs)} segments")
    return notes


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(Path(sys.argv[1]), Path(sys.argv[2]))
