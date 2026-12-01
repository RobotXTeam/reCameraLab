"""CLI credential resolution tests."""
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

from recameralab.cli import cmd_info
from recameralab.config import Settings


class CliCredentialTests(unittest.TestCase):
    def _run(self, user, password, settings: Settings) -> dict:
        seen: dict = {}

        def fake_probe(dev, *args, **kwargs):
            seen["user"] = dev.user
            seen["password"] = dev.password
            return {}

        args = SimpleNamespace(ip="192.0.2.10", user=user, password=password)
        with mock.patch("recameralab.cli.Settings.load", return_value=settings), \
                mock.patch("recameralab.cli.ssh_probe", side_effect=fake_probe), \
                redirect_stdout(io.StringIO()):
            rc = cmd_info(args)
        self.assertEqual(rc, 0)
        return seen

    def test_omitted_credentials_come_from_settings(self):
        settings = Settings(default_user="fleet", default_password="secret")
        self.assertEqual(
            self._run(None, None, settings),
            {"user": "fleet", "password": "secret"})

    def test_explicit_credentials_win(self):
        settings = Settings(default_user="fleet", default_password="secret")
        self.assertEqual(
            self._run("root", "override", settings),
            {"user": "root", "password": "override"})

    def test_explicit_empty_password_is_not_replaced(self):
        settings = Settings(default_user="fleet", default_password="secret")
        self.assertEqual(
            self._run(None, "", settings),
            {"user": "fleet", "password": ""})


if __name__ == "__main__":
    unittest.main()