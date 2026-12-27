"""A stand-in for Claude Code's input box on a real pty, that stalls the way
the real one did (`docs/pty-broker-contract.md`, *A typed line is the words,
then Enter*).

It reads every waiting byte as one burst, as a program does after a stall:

- a lone `\\r` submits the box and appends it to the log file;
- a burst over 800 characters is a paste, drawn as
  `[Pasted text #1 +N line(s)]`, N counting its line breaks and Enters;
- any other `\\r` becomes a line break;
- `\\x15` removes the box's last drawn row.
"""
import argparse
import codecs
import json
import os
import select
import shutil
import sys
import time
import tty

HINT = "  Send or clear your message to answer \u00b7 ctrl+s to stash"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--log", required=True)
    p.add_argument("--stall-after", type=int, default=0)
    p.add_argument("--stall", type=float, default=0.0)
    p.add_argument("--swallow", type=int, default=0,
                   help="lone Enters swallowed as line breaks")
    p.add_argument("--dialog", default="", choices=["", "picker", "hint"])
    p.add_argument("--deaf", action="store_true")
    args = p.parse_args()

    tty.setraw(0)
    width = shutil.get_terminal_size((80, 24)).columns
    rows: list = [""]          # what each drawn line shows
    real = ""                  # what an Enter would submit
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    seen = 0
    stalled = False
    dialog = ""
    swallow = args.swallow

    def draw() -> None:
        room = width - 4
        drawn: list = []
        for line in "".join(rows).split("\n"):
            drawn.extend([line[i:i + room]
                          for i in range(0, len(line), room)] or [""])
        tall = len(drawn) > 12       # the top rule has scrolled off
        drawn = drawn[-12:]
        out = "\x1b[2J\x1b[H" + ("" if tall else "\r\n" * 8)
        if dialog == "picker":
            out += "Which one?\r\n\u276f 1. Alpha\r\n  2. Beta\r\n"
        else:
            if dialog == "hint":
                out += "Do you want to proceed?\r\n  1. Yes\r\n\r\n"
                out += HINT[:width] + "\r\n\r\n"
            rule = "\u2500" * width
            out += ("  " if tall else rule + "\r\n\u276f\u00a0")
            out += "\r\n  ".join(drawn)
            out += "\x1b7\x1b[7m \x1b[0m\r\n" + rule + "\x1b8"
        sys.stdout.write(out)
        sys.stdout.flush()

    sys.stdout.write("\x1b[?2004h")   # bracketed paste, as the CLI asks
    draw()
    if args.deaf:
        time.sleep(600)
        return
    while True:
        data = os.read(0, 65536)
        if not data:
            return
        while select.select([0], [], [], 0)[0]:
            more = os.read(0, 65536)
            if not more:
                break
            data += more
        burst = decoder.decode(data)
        seen += len(burst)
        while burst.startswith("\x15"):
            burst = burst[1:]
            shown = "".join(rows)
            kept = shown[:max(0, shown.rfind("\n"))]
            if len(shown.split("\n")[-1]) > width - 4 and kept == "":
                kept = shown[:-(width - 4)]
            rows[:] = [kept]
            real = real[:len(kept)] if kept else ""
        if burst == "\r":
            if swallow:
                swallow -= 1
                rows.append("\n")
                real += "\n"
                dialog = args.dialog
            else:
                with open(args.log, "a", encoding="utf-8") as log:
                    log.write(json.dumps(real) + "\n")
                rows[:] = [""]
                real = ""
        elif burst:
            text = burst.replace("\r", "\n")
            if len(burst) > 800:
                n = text.count("\n")
                rows.append(f"[Pasted text #1 +{n} line{'s' if n != 1 else ''}]")
            else:
                rows.append(text)
            real += text
        draw()
        if args.stall and not stalled and seen >= args.stall_after:
            stalled = True
            time.sleep(args.stall)


if __name__ == "__main__":
    main()
