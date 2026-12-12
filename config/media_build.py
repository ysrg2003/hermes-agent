#!/usr/bin/env python3
"""Narrated video with burned-in captions, built free of any paid key.

Voice: edge-tts (Microsoft's free neural voices, no account, no card). The voice
is chosen from the job the video does, not fixed: a promo gets a lively voice
and a faster pace, an explainer gets a warm voice at an unhurried pace. Gender,
tone, pace and accent are options; the defaults pick for you.

Captions: the timing comes from the voice's own word boundaries, then grouped
into readable cues, then styled in ASS (font, size, outline, safe margins) and
burned with libass, so the text is real typography, not a filter default.

Picture: two gradient scenes joined by a cross-fade, a vignette, a title card.
Audio: EBU R128 loudness normalisation to -16 LUFS, 192 kbit/s AAC.

Usage:
  python3 media_build2.py --script-file s.txt --out clip.mp4
  python3 media_build2.py --script-file s.txt --tone promo --accent gb --out clip.mp4
  python3 media_build2.py --list-voices
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys

# ---------------------------------------------------------------- voice map
# Measured from edge-tts list_voices (free, no key). Personalities are the
# service's own tags, which is why the defaults follow them.
MALE = {
    "us": {"calm": "en-US-AndrewNeural", "promo": "en-US-GuyNeural",
           "formal": "en-US-ChristopherNeural", "warm": "en-US-BrianNeural",
           "lively": "en-US-RogerNeural"},
    "gb": {"calm": "en-GB-ThomasNeural", "promo": "en-GB-RyanNeural",
           "formal": "en-GB-ThomasNeural", "warm": "en-GB-RyanNeural"},
    "au": {"calm": "en-AU-WilliamMultilingualNeural", "promo": "en-AU-WilliamMultilingualNeural"},
    "ca": {"calm": "en-CA-LiamNeural", "promo": "en-CA-LiamNeural"},
    "ie": {"calm": "en-IE-ConnorNeural", "promo": "en-IE-ConnorNeural"},
    "in": {"calm": "en-IN-PrabhatNeural", "promo": "en-IN-PrabhatNeural"},
    "nz": {"calm": "en-NZ-MitchellNeural", "promo": "en-NZ-MitchellNeural"},
    "za": {"calm": "en-ZA-LukeNeural", "promo": "en-ZA-LukeNeural"},
    "ng": {"calm": "en-NG-AbeoNeural", "promo": "en-NG-AbeoNeural"},
    "ke": {"calm": "en-KE-ChilembaNeural", "promo": "en-KE-ChilembaNeural"},
}
FEMALE = {
    "us": {"calm": "en-US-AvaNeural", "promo": "en-US-AriaNeural",
           "formal": "en-US-JennyNeural", "warm": "en-US-EmmaNeural",
           "lively": "en-US-AriaNeural"},
    "gb": {"calm": "en-GB-SoniaNeural", "promo": "en-GB-LibbyNeural",
           "formal": "en-GB-SoniaNeural", "warm": "en-GB-MaisieNeural"},
    "au": {"calm": "en-AU-NatashaNeural", "promo": "en-AU-NatashaNeural"},
    "ca": {"calm": "en-CA-ClaraNeural", "promo": "en-CA-ClaraNeural"},
    "ie": {"calm": "en-IE-EmilyNeural", "promo": "en-IE-EmilyNeural"},
    "in": {"calm": "en-IN-NeerjaNeural", "promo": "en-IN-NeerjaExpressiveNeural"},
    "nz": {"calm": "en-NZ-MollyNeural", "promo": "en-NZ-MollyNeural"},
    "za": {"calm": "en-ZA-LeahNeural", "promo": "en-ZA-LeahNeural"},
    "ng": {"calm": "en-NG-EzinneNeural", "promo": "en-NG-EzinneNeural"},
    "ke": {"calm": "en-KE-AsiliaNeural", "promo": "en-KE-AsiliaNeural"},
}

# Arabic: one male and one female voice per dialect region. Egyptian is the
# default because that is the dialect he speaks. edge-tts carries these free.
AR_MALE = {"eg": "ar-EG-ShakirNeural", "sa": "ar-SA-HamedNeural", "ae": "ar-AE-HamdanNeural",
           "jo": "ar-JO-TaimNeural", "lb": "ar-LB-RamiNeural", "ma": "ar-MA-JamalNeural",
           "iq": "ar-IQ-BasselNeural", "kw": "ar-KW-FahedNeural", "om": "ar-OM-AbdullahNeural",
           "qa": "ar-QA-MoazNeural", "sy": "ar-SY-LaithNeural", "tn": "ar-TN-HediNeural",
           "ye": "ar-YE-SalehNeural", "dz": "ar-DZ-IsmaelNeural", "bh": "ar-BH-AliNeural",
           "ly": "ar-LY-OmarNeural"}
AR_FEMALE = {"eg": "ar-EG-SalmaNeural", "sa": "ar-SA-ZariyahNeural", "ae": "ar-AE-FatimaNeural",
             "jo": "ar-JO-SanaNeural", "lb": "ar-LB-LaylaNeural", "ma": "ar-MA-MounaNeural",
             "iq": "ar-IQ-RanaNeural", "kw": "ar-KW-NouraNeural", "om": "ar-OM-AyshaNeural",
             "qa": "ar-QA-AmalNeural", "sy": "ar-SY-AmanyNeural", "tn": "ar-TN-ReemNeural",
             "ye": "ar-YE-MaryamNeural", "dz": "ar-DZ-AminaNeural", "bh": "ar-BH-LailaNeural",
             "ly": "ar-LY-ImanNeural"}

# Fonts: DejaVu has no Arabic glyphs, so Arabic text needs its own family. Both
# live in the distro's noto package; the build says plainly if one is missing.
FONTS = {
    "en": {"family": "DejaVu Sans", "dir": "/usr/share/fonts/truetype/dejavu",
           "probe": "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "size": 56, "wrap": 36},
    "ar": {"family": "Noto Naskh Arabic", "dir": "/usr/share/fonts/truetype/noto",
           "probe": "/usr/share/fonts/truetype/noto/NotoNaskhArabic-Regular.ttf", "size": 62, "wrap": 30},
}


def lang_of(text):
    """Arabic if a fifth of the letters are Arabic, else English."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    arabic = sum(1 for c in letters if '\u0600' <= c <= '\u06ff')
    return "ar" if arabic / len(letters) >= 0.2 else "en"


# pace: how the tone moves the speaking rate, and the pitch nudge in Hz
TONE = {
    "calm":   {"rate": -4, "pitch": -2, "accent_style": "calm"},
    "explain": {"rate": -2, "pitch": 0, "accent_style": "calm"},
    "promo":  {"rate": 12, "pitch": 3, "accent_style": "promo"},
    "energetic": {"rate": 14, "pitch": 4, "accent_style": "promo"},
    "formal": {"rate": -2, "pitch": -3, "accent_style": "formal"},
    "warm":   {"rate": 0, "pitch": 0, "accent_style": "warm"},
}
PROMO_WORDS = ("now", "today", "free", "fast", "new", "launch", "sale", "get",
               "start", "instantly", "seconds", "minutes", "never", "best")

W, H = 1920, 1080
FPS = 30


def sh(cmd):
    print("$ " + " ".join(cmd))
    subprocess.run(cmd, check=True)


def pick_voice(gender, accent, tone, explicit=None, lang="en"):
    """Explicit voice wins; otherwise language + gender + accent + tone decide."""
    if explicit:
        return explicit, "explicit"
    if lang == "ar":
        table = AR_MALE if gender == "male" else AR_FEMALE
        voice = table.get(accent) or table["eg"]
        return voice, "ar/%s/%s" % (gender, accent if accent in table else "eg")
    table = MALE if gender == "male" else FEMALE
    row = table.get(accent) or table["us"]
    key = TONE.get(tone, TONE["calm"])["accent_style"]
    for candidate in (key, "calm", "promo"):
        if candidate in row:
            return row[candidate], "%s/%s/%s" % (gender, accent, candidate)
    return list(row.values())[0], "%s/%s/default" % (gender, accent)


def detect_tone(text):
    words = re.findall(r"[a-z']+", text.lower())
    hits = sum(1 for w in words if w in PROMO_WORDS)
    ratio = hits / max(len(words), 1)
    return "promo" if ratio >= 0.045 else "calm"


# ---------------------------------------------------------------- narration
async def synth(text, voice, rate, pitch, mp3_path):
    import edge_tts
    try:
        # edge-tts 7.x defaults to sentence marks; word marks are what the
        # captions need to time themselves to the voice.
        comm = edge_tts.Communicate(text, voice, rate="%+d%%" % rate,
                                    pitch="%+dHz" % pitch, boundary="WordBoundary")
    except TypeError:  # older edge-tts has no boundary argument
        comm = edge_tts.Communicate(text, voice, rate="%+d%%" % rate, pitch="%+dHz" % pitch)
    words, audio = [], bytearray()
    with open(mp3_path, "wb") as fh:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                fh.write(chunk["data"])
                audio.extend(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                words.append({"t": chunk["offset"] / 1e7,
                              "d": chunk["duration"] / 1e7,
                              "w": chunk.get("text", ""),
                              "kind": chunk["type"]})
    return words, len(audio)


def duration_of(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def cues_from_words(words, text="", max_chars=84, max_secs=6.5, min_secs=1.0):
    """Group word marks into caption cues that read like sentences.

    The marks carry words but not punctuation, so the cue text is rebuilt from
    the original script and only the timing comes from the voice. A cue ends at
    sentence punctuation, or when it would run past two readable lines.
    """
    marks = [w for w in words if w["kind"] == "WordBoundary"] or words
    tokens = text.split()
    aligned = len(tokens) == len(marks)
    cues, cur, cur_text = [], [], ""
    for i, w in enumerate(marks):
        piece = tokens[i] if aligned else w["w"]
        cur.append(w)
        cur_text = (cur_text + " " + piece).strip()
        end = w["t"] + w["d"]
        start = cur[0]["t"]
        sentence_end = piece.endswith((".", "!", "?", ":"))
        clause_end = piece.endswith((",", ";", " -")) and len(cur_text) >= 40
        if (sentence_end or clause_end or len(cur_text) >= max_chars
                or (end - start) >= max_secs or i + 1 >= len(marks)):
            if cur_text:
                cues.append({"start": start, "end": end, "text": cur_text})
            cur, cur_text = [], ""
    if cur and cur_text:
        cues.append({"start": cur[0]["t"], "end": cur[-1]["t"] + cur[-1]["d"], "text": cur_text})
    for i, c in enumerate(cues):
        if c["end"] - c["start"] < min_secs:
            c["end"] = c["start"] + min_secs
        if i + 1 < len(cues) and c["end"] > cues[i + 1]["start"] - 0.05:
            c["end"] = max(c["start"] + 0.6, cues[i + 1]["start"] - 0.05)
        elif i + 1 < len(cues):
            # hold the caption through a short pause so the screen is not blank
            # between sentences; subtitles stay up until the next line is due
            gap = cues[i + 1]["start"] - c["end"]
            if 0.2 < gap < 1.6:
                c["end"] = cues[i + 1]["start"] - 0.12
    return cues


def two_lines(text, width=36):
    if len(text) <= width:
        return text
    words, line, out = text.split(), "", []
    for w in words:
        if len(line) + len(w) + 1 > width and line:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        out.append(line)
    if len(out) > 2:
        out = [out[0], " ".join(out[1:])]
    return "\\N".join(out)


def ts(t):
    h = int(t // 3600); m = int((t % 3600) // 60); s = t % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def write_ass(path, cues, title, total, font=None, rtl=False):
    font = font or FONTS["en"]
    family = font["family"]
    size = font["size"]
    # Letter spacing > 0 breaks Arabic shaping and bidi in libass: the line
    # comes out with its words in visual left-to-right order. Measured on
    # 2026-12-12; Arabic runs at spacing 0 and renders correctly.
    spacing = "0" if rtl else "0.4"
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: %d
PlayResY: %d
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00141414,&HA0000000,0,0,0,0,100,100,%s,0,1,3,1.5,2,190,190,96,1
Style: Title,%s,%d,&H00EAF2FF,&H00EAF2FF,&H00101010,&H00000000,-1,0,0,0,100,100,%s,0,1,2.5,1,8,140,140,88,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" % (W, H, family, size, spacing, family, max(40, size - 4), spacing)
    lines = [head]
    if title:
        lines.append("Dialogue: 1,%s,%s,Title,,0,0,0,,{\\fad(700,600)}%s\n"
                     % (ts(0.4), ts(min(4.2, total - 0.2)), title))
    for c in cues:
        lines.append("Dialogue: 0,%s,%s,Caption,,0,0,0,,{\\fad(60,60)}%s\n"
                     % (ts(c["start"]), ts(c["end"]), two_lines(c["text"], font["wrap"])))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(lines))


def write_srt(path, cues):
    with open(path, "w", encoding="utf-8") as fh:
        for i, c in enumerate(cues, 1):
            fh.write("%d\n%s --> %s\n%s\n\n"
                     % (i, ts(c["start"]).replace(".", ","), ts(c["end"]).replace(".", ","),
                        c["text"]))


def measure_loudness(path):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af",
                          "loudnorm=print_format=json", "-f", "null", "-"],
                         capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", out.stderr, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script-file")
    ap.add_argument("--text")
    ap.add_argument("--out", default="/tmp/clip.mp4")
    ap.add_argument("--title", default="")
    ap.add_argument("--gender", default="male", choices=["male", "female"])
    ap.add_argument("--tone", default="auto",
                    choices=["auto"] + sorted(TONE))
    ap.add_argument("--accent", default=None,
                    help="us/gb/au/... for English, eg/sa/ae/... for Arabic")
    ap.add_argument("--pace", default="normal", choices=["slow", "normal", "fast"])
    ap.add_argument("--voice", default=None, help="explicit edge-tts voice name")
    ap.add_argument("--list-voices", action="store_true")
    args = ap.parse_args()

    if args.list_voices:
        for g, table in (("male", MALE), ("female", FEMALE)):
            for accent, row in sorted(table.items()):
                print("%-7s %-3s %s" % (g, accent, ", ".join("%s=%s" % kv for kv in sorted(row.items()))))
        return 0

    text = args.text
    if args.script_file:
        text = open(args.script_file, encoding="utf-8").read()
    if not text or not text.strip():
        print("need --script-file or --text")
        return 2
    text = " ".join(text.split())

    lang = lang_of(text)
    font = FONTS[lang]
    if not os.path.exists(font["probe"]):
        print("FONT MISSING: %s (%s) - refusing to draw %s text with a font that has no glyphs for it"
              % (font["probe"], font["family"], lang))
        return 3
    accent = args.accent or ("eg" if lang == "ar" else "us")
    tone = detect_tone(text) if args.tone == "auto" else args.tone
    voice, why = pick_voice(args.gender, accent, tone, args.voice, lang)
    rate = TONE.get(tone, TONE["calm"])["rate"] + {"slow": -12, "normal": 0, "fast": 10}[args.pace]
    pitch = TONE.get(tone, TONE["calm"])["pitch"]

    base = os.path.splitext(args.out)[0]
    mp3, ass, srt = base + ".mp3", base + ".ass", base + ".srt"
    words, nbytes = asyncio.run(synth(text, voice, rate, pitch, mp3))
    total = duration_of(mp3) + 0.35
    cues = cues_from_words(words, text)
    write_ass(ass, cues, args.title, total, font=font, rtl=(lang == "ar"))
    write_srt(srt, cues)

    print("lang: %s  font: %s (%s)  wrap: %d chars"
          % (lang, font["family"], font["probe"].split("/")[-1], font["wrap"]))
    print("voice: %s (%s) tone=%s rate=%+d%% pitch=%+dHz pace=%s"
          % (voice, why, tone, rate, pitch, args.pace))
    print("tts: %d word marks, %d bytes, %.2fs" % (len(words), nbytes, total))
    print("cues: %d, first %.2f-%.2f, last ends %.2fs"
          % (len(cues), cues[0]["start"], cues[0]["end"], cues[-1]["end"]))

    half = (total + 0.8) / 2.0
    fonts = font["dir"]
    fc = (
        "[0:v]format=yuv420p,trim=duration=%.3f,setpts=PTS-STARTPTS[a];"
        "[1:v]format=yuv420p,trim=duration=%.3f,setpts=PTS-STARTPTS[b];"
        "[a][b]xfade=transition=fade:duration=0.8:offset=%.3f[x];"
        "[x]vignette=PI/5,ass=%s:fontsdir=%s[v];"
        "[2:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]"
        % (half, half, half - 0.8, ass.replace(":", "\\:"), fonts)
    )
    sh(["ffmpeg", "-y",
        "-f", "lavfi", "-i",
        "gradients=s=%dx%d:c0=0x0B1B2B:c1=0x16405C:x0=0:y0=0:x1=%d:y1=%d:d=%.3f:r=%d"
        % (W, H, W, H, half, FPS),
        "-f", "lavfi", "-i",
        "gradients=s=%dx%d:c0=0x0E2233:c1=0x1C4C63:x0=%d:y0=0:x1=0:y1=%d:d=%.3f:r=%d"
        % (W, H, W, H, half, FPS),
        "-i", mp3,
        "-filter_complex", fc,
        "-map", "[v]", "-map", "[aout]",
        "-t", "%.3f" % total,
        "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high",
        "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", str(FPS * 2),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", args.out])

    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration,size,bit_rate:stream=codec_name,width,height,avg_frame_rate,sample_rate,channels",
                            "-of", "json", args.out], capture_output=True, text=True, check=True)
    info = json.loads(probe.stdout)
    loud = measure_loudness(args.out)
    print("video: %s  %.2fs  %d bytes  %s kbit/s"
          % (args.out, float(info["format"]["duration"]), int(info["format"]["size"]),
             int(int(info["format"]["bit_rate"]) / 1000)))
    for s in info["streams"]:
        print("  stream: %s %sx%s fps=%s sr=%s ch=%s"
              % (s.get("codec_name"), s.get("width", "-"), s.get("height", "-"),
                 s.get("avg_frame_rate", "-"), s.get("sample_rate", "-"), s.get("channels", "-")))
    if loud:
        print("audio: input %s LUFS, true peak %s dBTP, LRA %s LU (target -16)"
              % (loud.get("input_i"), loud.get("input_tp"), loud.get("input_lra")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
