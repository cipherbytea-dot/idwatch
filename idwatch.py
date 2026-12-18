#!/usr/bin/env python3
"""idwatch entrypoint: parse args and hand off to idwatch_core.cli."""
import sys

from idwatch_core.cli import main

if __name__ == "__main__":
    sys.exit(main())
