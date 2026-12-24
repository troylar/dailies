"""Keep frequent assistant callbacks independent of full CLI startup."""

import os
import sys


def use_utf8() -> None:
    """Read and write UTF-8 when Windows output goes to a file, a pipe or an assistant.

    Windows would use the regional code page there, which has no arrows, check marks or most alphabets.
    A terminal window already uses UTF-8. PYTHONIOENCODING still wins.
    """
    if sys.platform != "win32" or os.environ.get("PYTHONIOENCODING"):
        return
    for stream, errors in (
        (sys.stdin, "replace"),
        (sys.stdout, "replace"),
        (sys.stderr, "backslashreplace"),
    ):
        if stream and stream.encoding.lower() != "utf-8":
            stream.reconfigure(encoding="utf-8", errors=errors)


def entrypoint():
    use_utf8()
    args = sys.argv[1:]
    # Explicit options and environment overrides need the full CLI validation.
    if len(args) == 3 and args[0] == "observe" and not os.environ.get("DAILIES_ORIGIN"):
        from .providers import PHASES, PROVIDERS, provider_id

        provider = provider_id(args[1])
        if provider in PROVIDERS and args[2] in PHASES:
            try:
                from .observations import receive

                sys.exit(receive(provider, args[2]))
            except KeyboardInterrupt:
                sys.exit(130)

    from . import cli

    cli.entrypoint()
