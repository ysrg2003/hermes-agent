#!/usr/bin/env python3
"""Build a short narrated video with burned-in subtitles, offline of any paid key.

Pipeline: edge-tts (free Microsoft neural voices, no API key) -> mp3 + word
boundaries -> SRT grouped into readable lines -> ffmpeg burns the subtitles over
a generated background and muxes the narration.

Usage:
  python3 media_build.py --script-file script.txt --out out.mp4 [--voice en-US-AriaNeural]
Every step prints one line; failures exit non-zero with a single sentence.
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import textwrap

def sh(cmd):
    print("$", " ".join(cmd), flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:]); print(r.stderr[-2000:])
        raise SystemExit("step failed: %s" % cmd[0])
    return r.stdout

async def synth(text, voice, mp3):
    import edge_tts
    comm = edge_tts.Communicate(text, voice)
    words, sentences = [], []
    with open(mp3, "wb") as fh:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                words.append((chunk["offset"] / 1e7, chunk["duration"] / 1e7, chunk["text"]))
            elif chunk["type"] == "SentenceBoundary":
                sentences.append((chunk["offset"] / 1e7, chunk["duration"] / 1e7, chunk["text"]))
    print("tts: %d word boundaries, %d sentence boundaries, %d bytes"
          % (len(words), len(sentences), os.path.getsize(mp3)))
    return words, sentences


def ts(t):
    h = int(t // 3600); m = int((t % 3600) // 60); s = t % 60
    return "%02d:%02d:%02d,%03d" % (h, m, int(s), int(round((s - int(s)) * 1000)) % 1000)


def cues_from_words(words, max_chars=42, max_gap=0.6):
    groups, cur = [], []
    for w in words:
        if cur and (len(" ".join(x[2] for x in cur + [w])) > max_chars
                    or w[0] - (cur[-1][0] + cur[-1][1]) > max_gap):
            groups.append(list(cur)); cur = []
        cur.append(w)
    if cur:
        groups.append(list(cur))
    return [(" ".join(x[2] for x in g), g[0][0], g[-1][0] + g[-1][1]) for g in groups]


def cues_from_sentences(sentences, max_chars=42):
    cues = []
    for start, dur, text in sentences:
        text = " ".join(text.split())
        if len(text) <= max_chars:
            cues.append((text, start, start + dur)); continue
        parts = textwrap.wrap(text, max_chars)
        total = sum(len(p) for p in parts) or 1
        t = start
        for p in parts:
            share = dur * (len(p) / total)
            cues.append((p, t, t + share)); t += share
    return cues


def build_srt(cues):
    out = []
    for i, (text, start, end) in enumerate(cues, 1):
        out.append("%d\n%s --> %s\n%s\n" % (i, ts(start), ts(end), text))
    return "\n".join(out), (cues[-1][2] if cues else 0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script-file", required=True)
    ap.add_argument("--out", default="out.mp4")
    ap.add_argument("--voice", default="en-US-AriaNeural")
    ap.add_argument("--title", default="Hermes test clip")
    args = ap.parse_args()

    text = open(args.script_file, encoding="utf-8").read().strip()
    if not text:
        raise SystemExit("empty script")
    mp3 = args.out + ".mp3"
    srt = args.out + ".srt"

    words, sentences = asyncio.run(synth(text, args.voice, mp3))
    if words:
        cues = cues_from_words(words)
    elif sentences:
        cues = cues_from_sentences(sentences)
    else:
        raise SystemExit("tts returned no timings")
    srt_text, dur = build_srt(cues)
    open(srt, "w", encoding="utf-8").write(srt_text)
    print("srt: %d cues, last cue ends %.2fs" % (srt_text.count("-->"), dur))

    total = max(dur + 0.6, 6.0)
    font = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    vf = ",".join([
        "subtitles=%s:force_style='FontName=DejaVu Sans,FontSize=22,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,Alignment=2,MarginV=48'" % srt.replace(":", "\\:"),
    ])
    sh(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=0x0B1B2B:s=1280x720:d=%.2f" % total,
        "-i", mp3,
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "25",
        "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", args.out])
    probe = sh(["ffprobe", "-v", "error", "-show_entries", "format=duration,size",
                "-of", "json", args.out])
    info = json.loads(probe)["format"]
    print("video: %s  %.2fs  %d bytes" % (args.out, float(info["duration"]), int(info["size"])))

if __name__ == "__main__":
    main()
