#!/usr/bin/env python3
"""Prove local speech-to-text works, at boot, without asking him to send a voice note.

Owner via main 2026-12-16: the bot told him it cannot hear voice notes while faster-whisper sat
in the image unused, because no STT provider was selected. A config line is not proof, so this
runs the real path once per boot and prints one line:

  stt: provider=local model=small loaded in Xs, transcribed Y chars
  stt: FAILED <type>: <message> | last=<last traceback line>

It synthesises a one-second tone in memory - no network, no keys, no audio device - and asks the
same WhisperModel Hermes loads to transcribe it. A model that is missing or cannot download
fails here, in a log, instead of in his chat.
"""
import math
import os
import shutil
import subprocess
import struct
import sys
import time
import traceback
import wave

STAMP = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# What the loader will actually use (owner via main 2026-12-17). "The files were copied" is not
# the same as "the model came from there", so every run prints the resolved HF_HOME, the offline
# flag and the model directory it can see, beside the transcript it heard.
try:
    _hub = os.environ.get("HF_HOME") or os.path.join(os.path.expanduser("~"), ".cache", "huggingface")
    _mroot = os.path.join(_hub, "hub")
    _cands = [d for d in sorted(os.listdir(_mroot)) if "faster-whisper" in d] if os.path.isdir(_mroot) else []
    print("%s stt: env HF_HOME=%s HF_HUB_OFFLINE=%s model_dir=%s candidates=%s" % (
        STAMP, os.environ.get("HF_HOME", "unset"), os.environ.get("HF_HUB_OFFLINE", "unset"),
        _mroot, ",".join(_cands[:3]) or "none"))
except Exception as _exc:
    print("%s stt: env HF_HOME=%s HF_HUB_OFFLINE=%s (cache listing failed: %r)" % (
        STAMP, os.environ.get("HF_HOME", "unset"), os.environ.get("HF_HUB_OFFLINE", "unset"), _exc))
MODEL = os.environ.get("STT_CANARY_MODEL", "small")
PATH = "/tmp/stt-canary.wav"
# A tone proves the decoder; a spoken word proves the thing he actually does (owner via main
# 2026-12-16). espeak-ng is baked into the image for exactly this, so the canary speaks a known
# phrase and the transcript has to contain one of its words. If the synthesizer is missing the
# canary FAILS rather than quietly falling back to a tone - a check that cannot run must not
# read as a check that passed.
PHRASE = "the quick brown fox jumps over the lazy dog"
EXPECT = ("quick", "brown", "fox", "jumps", "lazy", "dog")
SPEECH = "/tmp/stt-canary-speech.wav"


def make_speech():
    """Synthesize PHRASE with espeak-ng. Returns the path, or None if it cannot."""
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return None
    try:
        p = subprocess.run([exe, "-w", SPEECH, "-s", "150", PHRASE],
                           capture_output=True, text=True, timeout=60)
        if p.returncode != 0 or not os.path.exists(SPEECH) or os.path.getsize(SPEECH) < 2000:
            return None
        return SPEECH
    except Exception:
        return None


def make_tone(seconds=1.0, rate=16000, freq=440.0):
    frames = int(seconds * rate)
    with wave.open(PATH, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(frames)))


def main():
    speech = make_speech()
    if speech is None:
        print("%s stt: FAILED speech check did not run: no espeak-ng in the image "
              "(the tone below only proves the decoder)" % STAMP)
        make_tone()
    t0 = time.time()
    try:
        from faster_whisper import WhisperModel
    except Exception as exc:
        print("%s stt: FAILED import %s: %s" % (STAMP, type(exc).__name__, str(exc)[:200]))
        return 0
    try:
        model = WhisperModel(MODEL, device="cpu", compute_type="int8")
        load_s = time.time() - t0
        t1 = time.time()
        segments, info = model.transcribe(speech or PATH, beam_size=1)
        text = "".join(s.text for s in segments).strip()
        took = time.time() - t1
        if speech is None:
            print("%s stt: provider=local model=%s loaded in %.1fs, decoder only: %d chars in "
                  "%.1fs (language=%s)" % (STAMP, MODEL, load_s, len(text), took,
                                           getattr(info, "language", "?")))
            return 0
        hit = [w for w in EXPECT if w in text.lower()]
        verdict = "PASS" if hit else "FAIL"
        print("%s stt: %s provider=local model=%s loaded in %.1fs, %d chars in %.1fs, "
              "heard=%r words=%s"
              % (STAMP, verdict, MODEL, load_s, len(text), took, text[:120],
                 ",".join(hit) or "none"))
        if not hit:
            print("%s stt: FAILED no expected word in the transcript" % STAMP)
    except Exception as exc:
        last = ""
        try:
            lines = traceback.format_exc().strip().splitlines()
            last = lines[-1][:200] if lines else ""
        except Exception:
            pass
        print("%s stt: FAILED %s: %s | last=%s" % (STAMP, type(exc).__name__, str(exc)[:200], last))
    finally:
        for p in (PATH, SPEECH):
            try:
                os.unlink(p)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("%s stt: FAILED unhandled" % STAMP)
        sys.exit(0)
