"""The parser that tests share must behave like the one a real command builds."""

import argparse
import os
import unittest
from unittest.mock import patch

import tests
from dailies import cli


def defaults(parser, path=()):
    """List the default of every option in every command."""
    found = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, command in action.choices.items():
                found |= defaults(command, (*path, name))
        else:
            found[*path, action.dest] = action.default
    return found


class SharedParser(unittest.TestCase):
    def test_it_is_built_once_for_the_same_settings(self):
        self.assertIs(cli.parser(), cli.parser())

    def test_each_setting_keeps_its_own_defaults(self):
        for variable in tests.VARIABLES:
            with self.subTest(variable=variable):
                seen = []
                for value in ("first", "second", "first"):
                    with patch.dict(os.environ, {variable: value}):
                        seen.append(defaults(cli.parser()))
                        self.assertEqual(seen[-1], defaults(tests.build_parser()))
                self.assertNotEqual(seen[0], seen[1])
                self.assertEqual(seen[0], seen[2])

    def test_a_changed_default_does_not_reach_the_next_command(self):
        args = ["plan", "WEB-5", "Invite a user"]
        cli.parser().parse_args(args).refs.append("changed")
        self.assertEqual(cli.parser().parse_args(args).refs, [])
