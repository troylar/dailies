"""Unit and integration tests for Dailies."""

import copy
import functools
import getpass
import os

from dailies import cli

build_parser = cli.parser
# The defaults of some options come from these variables. Nothing else changes the parser between tests.
VARIABLES = ("DAILIES_USER", "DAILIES_AGENT", "DAILIES_LANE", "DAILIES_CONFIG", "DAILIES_TEAM")


@functools.lru_cache(maxsize=64)
def parser_for(user, *variables):
    parser = build_parser()
    parse = parser.parse_args
    # A default such as an empty list must not carry over from one command to the next.
    parser.parse_args = lambda *args: copy.deepcopy(parse(*args))
    return parser


def parser():
    """Reuse the command parser. A real command builds it once, but these tests run thousands in one process."""
    user = os.environ.get("DAILIES_USER") or getpass.getuser()
    return parser_for(user, *map(os.environ.get, VARIABLES))


cli.parser = parser
