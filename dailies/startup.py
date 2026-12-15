"""Keep frequent assistant callbacks independent of full CLI startup."""

import os
import sys


def entrypoint():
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
