"""A stand-in for the program that makes the DJ's voice (Piper, say): it reads the sentence on its standard input and writes a WAV file to the place it is told, a tone as long as the sentence.

Its arguments are the file to write, and what to do; the sentence it was given is added to the file named in FAKE_SPEAK_LOG, one line each, so that a test can see what was said (and a
tone lasts FAKE_SPEAK_SECONDS, when that is set, whatever was said):

    fake_speak.py OUT [ok | fail | slow | empty | junk | silent]

    ok      a tone of a second and a half, as long as it takes (a tenth of a second for each 20 letters said)      fail    says why on its standard error and exits with 1
    slow    sleeps a minute first                                                                                  empty   exits with 0 and writes nothing
    junk    writes a file that is not a WAV file                                                                   silent  writes a WAV file that holds no sound at all (a header, and nothing in it)
"""

import math
import os
import shlex
import struct
import subprocess
import sys
import time
import wave


def command_line(*words: str) -> str:
    """The words as a `speak_command` that this system reads back as the same words: a path with spaces in quotes, and (on Windows) its backslashes as they are."""
    return subprocess.list2cmdline(list(words)) if os.name == "nt" else shlex.join(words)


def main(argv: list[str]) -> int:
    out = argv[0]
    mode = argv[1] if len(argv) > 1 else "ok"
    text = sys.stdin.buffer.read().decode("utf-8")
    log = os.environ.get("FAKE_SPEAK_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(text.replace("\n", " ") + "\n")
    if mode == "fail":
        print("espeak: cannot find the voice\nsecond line", file=sys.stderr)
        return 1
    if mode == "slow":
        time.sleep(60)
    if mode == "empty":
        return 0
    if mode == "junk":
        with open(out, "wb") as handle:
            handle.write(b"this is not a sound" * 100)
        return 0
    rate = 8000
    seconds = 0 if mode == "silent" else float(os.environ.get("FAKE_SPEAK_SECONDS") or max(0.5, 0.1 * (len(text) / 20)))
    frames = int(rate * seconds)
    with wave.open(out, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(rate)
        clip.writeframes(b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 330 * n / rate))) for n in range(frames)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
