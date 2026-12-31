from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ml_watcher import cli


def _write_config(path: Path, *, with_smtp: bool) -> None:
    data: dict = {
        "site_id": "MLV",
        "queries": ["conectores rj45"],
        "required_keywords": ["rj45"],
        "state_dir": "./state",
    }
    if with_smtp:
        data["smtp"] = {
            "host": "smtp.example.test",
            "port": 587,
            "username": "",
            "password": "",
            "from": "from@example.test",
            "to": ["to@example.test"],
            "starttls": True,
        }
    path.write_text(json.dumps(data), encoding="utf-8")


class CliTests(unittest.TestCase):
    def test_test_email_sends_and_skips_watcher_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            _write_config(cfg_path, with_smtp=True)

            with (
                patch("ml_watcher.notifiers.EmailNotifier.send") as send_mock,
                patch("ml_watcher.cli.run_watcher") as run_mock,
            ):
                cli.main(["--config", str(cfg_path), "--test-email"])

            send_mock.assert_called_once()
            subject, items = send_mock.call_args.args
            self.assertIn("prueba", subject.lower())
            self.assertEqual(len(items), 1)
            run_mock.assert_not_called()
            self.assertFalse((Path(tmp) / "state").exists())

    def test_test_email_without_smtp_exits_with_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            _write_config(cfg_path, with_smtp=False)

            with patch("ml_watcher.cli.run_watcher") as run_mock:
                with self.assertRaises(SystemExit) as ctx:
                    cli.main(["--config", str(cfg_path), "--test-email"])

            self.assertIn("SMTP", str(ctx.exception))
            run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
