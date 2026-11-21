"""Entry point: ``python -m audio_mastering [options] [file]``."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "master":
        from .cli import master_command

        return master_command(argv[1:])
    parser = argparse.ArgumentParser(prog="audio_mastering", description="Offline audio mastering workstation")
    parser.add_argument("file", nargs="?", help="mix to import on startup")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--smoke-test", action="store_true", help="start, verify components and exit")
    parser.add_argument("--diagnostics", action="store_true", help="print environment diagnostics")
    parser.add_argument("--install-desktop-entry", action="store_true", help="Linux: install a launcher and icon")
    args, _unknown = parser.parse_known_args(argv)
    if args.version:
        from . import __version__

        print(__version__)
        return 0
    if args.diagnostics:
        from .diagnostics import as_text

        print(as_text())
        return 0
    if args.install_desktop_entry:
        from .desktop import install_linux_desktop_entry

        for path in install_linux_desktop_entry():
            print(f"Installed {path}")
        return 0
    if args.smoke_test:
        from .gui.app import smoke_test

        return smoke_test()
    from .gui.app import run

    return run([sys.argv[0]], args.file)


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        import multiprocessing

        multiprocessing.freeze_support()
    sys.exit(main())
