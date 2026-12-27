#!/usr/bin/env python3
"""Sandbox entrypoint for Nusantara Forecast Desk IV.

The make.fun sandbox runs offline with no secrets, so this file does
exactly one job: copy the committed PREDICTED.json (the bind receipt
for the live paper agent) to /output/PREDICTED.json. The trading bot
itself (bot.py) runs outside the sandbox on the entrant's machine.
"""

import os
import shutil
import sys


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    source = os.path.join(here, "PREDICTED.json")
    if not os.path.exists(source):
        print("PREDICTED.json missing next to main.py", file=sys.stderr)
        return 1
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(source, "/output/PREDICTED.json")
    print("copied PREDICTED.json to /output/PREDICTED.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
