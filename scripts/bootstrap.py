#!/usr/bin/env python3
"""Create a private development environment (.venv) and optionally start the app from source.

    python scripts/bootstrap.py          # create .venv and install requirements
    python scripts/bootstrap.py --run    # ... then start the application
    python scripts/bootstrap.py --test   # ... then run the test suite

Uses uv when available, otherwise the standard venv module (with fallbacks).
The system Python installation is never modified.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from build_local import BuildError, Logger, create_environment, find_python, install_dependencies  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--python")
    parser.add_argument("--no-uv", action="store_true")
    args = parser.parse_args()
    log = Logger(ROOT / "build" / "logs" / "bootstrap.log")
    try:
        python = find_python(args.python)[0]
        env_python, strategy = create_environment(python, ROOT / ".venv", log, not args.no_uv)
        install_dependencies(env_python, strategy, log, not args.no_uv)
    except BuildError as exc:
        log(f"Bootstrap failed at '{exc.step}': {exc.message}")
        if exc.hint:
            log(f"Hint: {exc.hint}")
        return 1
    finally:
        log.close()
    print(f"Environment ready: {env_python}")
    env = dict(os.environ, PYTHONUTF8="1")
    if args.test:
        return subprocess.call([str(env_python), "-m", "pytest", "-q"], cwd=ROOT, env=env)
    if args.run:
        return subprocess.call([str(env_python), "-m", "audio_mastering"], cwd=ROOT, env=env)
    print(f"Start the application with: {env_python} -m audio_mastering")
    return 0


if __name__ == "__main__":
    sys.exit(main())
