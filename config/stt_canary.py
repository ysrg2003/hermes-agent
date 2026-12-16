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
import struct
import sys
import time
import traceback
import wave

STAMP = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
MODEL = os.environ.get("STT_CANARY_MODEL", "small")
PATH = "/tmp/stt-canary.wav"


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
        segments, info = model.transcribe(PATH, beam_size=1)
        text = "".join(s.text for s in segments).strip()
        print("%s stt: provider=local model=%s loaded in %.1fs, transcribed %d chars in %.1fs "
              "(language=%s)" % (STAMP, MODEL, load_s, len(text), time.time() - t1,
                                 getattr(info, "language", "?")))
    except Exception as exc:
        last = ""
        try:
            lines = traceback.format_exc().strip().splitlines()
            last = lines[-1][:200] if lines else ""
        except Exception:
            pass
        print("%s stt: FAILED %s: %s | last=%s" % (STAMP, type(exc).__name__, str(exc)[:200], last))
    finally:
        try:
            os.unlink(PATH)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("%s stt: FAILED unhandled" % STAMP)
        sys.exit(0)
