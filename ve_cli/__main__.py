"""Allow invoking the CLI via `python3 -m ve_cli ...`."""
from __future__ import annotations

from ve_cli.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
