"""Console entry point for `ve` (`ve = "ve_cli.cli:main"`)."""
from __future__ import annotations

from collections.abc import Sequence
import inspect
import sys

from ve_cli import PACKAGE_NAME, __version__, bootstrap_paths

__all__ = ['main']


def _flag_present(args: Sequence[str], flags: set[str]) -> bool:
    for arg in args:
        if arg == '--':
            break
        if arg in flags:
            return True
    return False


def _accepts_argv(fn) -> bool:
    """Return True if `fn` accepts at least one positional argument (e.g. `main(argv=None)`)."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        ):
            return True
    return False


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `ve` CLI, bootstrapping `scripts/` and `engine/` paths first."""
    args = list(sys.argv[1:] if argv is None else argv)
    if _flag_present(args, {'--version', '-V'}) and not _flag_present(args, {'-h', '--help'}):
        print(f'{PACKAGE_NAME} {__version__}')
        return 0

    bootstrap_paths()
    import ve as ve_mod  # noqa: E402

    if argv is None:
        return int(ve_mod.main() or 0)

    if _accepts_argv(ve_mod.main):
        return int(ve_mod.main(args) or 0)

    prev_argv = sys.argv
    sys.argv = ['ve', *args]
    try:
        return int(ve_mod.main() or 0)
    finally:
        sys.argv = prev_argv


if __name__ == '__main__':
    raise SystemExit(main())
