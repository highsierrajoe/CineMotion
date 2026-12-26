#!/usr/bin/env python
"""CineMotion DaVinci Resolve script.

Install on macOS:
  ~/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility/CineMotion.py

Then open Resolve Studio and choose Workspace > Scripts > CineMotion.
"""

import os
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from cinemotion.ui import run_ui


if __name__ == "__main__":
    run_ui()
