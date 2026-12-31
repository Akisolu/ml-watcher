from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from ml_watcher.config import SmtpConfig, WatchConfig
from ml_watcher.fetcher import collect_candidates, matches_filters
from ml_watcher.runner import run_watcher
from ml_watcher.storage import StateStore


def _make_config(state_dir: Path, *, smtp: SmtpConfig | None = None) -> WatchConfig:
    return WatchConfig(
        site_id="MLV",
        queries=["wii u gamepad"],
        required_keywords=["wii u", "gamepad"],
        limit_per_query=10,
        max_price=100.0,
        state_dir=state_dir,
        enabled_channels=[],
        smtp=smtp,
    )


def _sample_item(item_id: str = "MLV123", price: float = 45.0) -> dict:
    return {
        "id": item_id,
        "title": "Cargador Wii U GamePad original",
        "price": price,
        "currency_id": "USD",
        "condition": "used",
        "permalink": f"https://articulo.mercadolibre.com.ve/{item_id}",
    }


class WatcherTests(unittest.TestCase):
    """Pruebas de comportamiento: filtros, fallback 403, reporte y cola de reintentos."""

    def test_matches_filters_keyword_and_price(self) -> None:
        """Los filtros exigen keyword (OR) y respetan el precio máximo inclusivo."""
        cfg = _make_config(Path("."))
        self.assertTrue(matches_filters(_sample_item(price=45.0), cfg))
        self.assertFalse(matches_filters({"id": "1", "title": "Cable USB generico", "price": 10.0}, cfg))
        self.assertFalse(matches_filters(_sample_item(price=250.0), cfg))

    def test_403_does_not_create_state_files(self) -> None:
        """Un fallo de la API no debe crear ni modificar archivos de estado."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            cfg = _make_config(state_dir)

            def boom_403(*_args: object, **_kwargs: object) -> list[dict]:
                raise urllib.error.HTTPError(
                    url="https://api.mercadolibre.com/sites/MLV/search",
                    code=403,
                    msg="Forbidden",
                    hdrs=None,  # type: ignore[arg-type]
                    fp=io.BytesIO(b'{"message":"forbidden"}'),
                )

            with patch("ml_watcher.runner.collect_candidates", side_effect=boom_403):
                with self.assertRaises(urllib.error.HTTPError):
                    run_watcher(cfg, print_report=True, channels=[])

            self.assertFalse((state_dir / "seen_items.json").exists())
            self.assertFalse((state_dir / "pending_alerts.json").exists())

    def test_collect_candidates_uses_fallback_on_403(self) -> None:
        """Si todas las queries fallan, se usan los fallback_items configurados."""
        cfg = _make_config(Path("."))

        def boom(*_args: object, **_kwargs: object) -> list[dict]:
            raise RuntimeError("403 Forbidden")

        items = collect_candidates(cfg, fetcher=boom, fallback_items=[_sample_item("MLV999")])
        self.assertEqual([i["id"] for i in items], ["MLV999"])
        self.assertEqual(items[0]["query"], "fallback")

    def test_default_print_report_and_no_email_without_flag(self) -> None:
        """Por defecto se imprime el reporte y no se activa ningún notificador."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _make_config(Path(tmp) / "state")
            stdout = io.StringIO()

            with (
                patch("ml_watcher.runner.collect_candidates", return_value=[_sample_item("MLV101")]) as fetch_mock,
                patch("ml_watcher.runner.build_notifiers", return_value={}) as build_mock,
                patch("sys.stdout", stdout),
            ):
                result = run_watcher(cfg, print_report=True, channels=[])

            fetch_mock.assert_called_once_with(cfg)
            build_mock.assert_called_once_with(cfg, [])
            self.assertEqual(len(result), 1, f"stdout={stdout.getvalue()!r}")
            self.assertIn("MLV101", stdout.getvalue())

    def test_no_report_flag_silences_stdout(self) -> None:
        """print_report=False no escribe nada en stdout."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = _make_config(Path(tmp) / "state")
            stdout = io.StringIO()

            with (
                patch("ml_watcher.runner.collect_candidates", return_value=[_sample_item("MLV102")]),
                patch("sys.stdout", stdout),
            ):
                run_watcher(cfg, print_report=False, channels=[])

            self.assertEqual(stdout.getvalue(), "")

    def test_smtp_failure_enqueues_and_flush_retries_then_marks_seen(self) -> None:
        """Fallo SMTP -> encola sin marcar visto; reintento exitoso -> drena y marca."""
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            smtp = SmtpConfig(
                host="smtp.example.test",
                port=587,
                username="user",
                password="secret",
                mail_from="from@example.test",
                mail_to=["to@example.test"],
                retry_delay_hours=1.0,
            )
            cfg = _make_config(state_dir, smtp=smtp)
            store = StateStore(state_dir)

            # 1ra corrida: SMTP falla -> se encola, seen_items no marca 'email'
            with (
                patch("ml_watcher.runner.collect_candidates", return_value=[_sample_item("MLV200")]),
                patch("ml_watcher.notifiers.EmailNotifier.send", side_effect=OSError("SMTP down")),
            ):
                run_watcher(cfg, print_report=False, channels=["email"])

            queue = store.load_queue()
            self.assertEqual(len(queue), 1)
            self.assertEqual(queue[0]["channel"], "email")
            self.assertNotIn("email", store.load_seen().get("MLV200", []))

            # Forzar next_retry_at al pasado para probar drenado inmediato
            queue[0]["next_retry_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
            store.save_queue(queue)

            # 2da corrida: SMTP responde -> drena cola y marca visto
            with (
                patch("ml_watcher.runner.collect_candidates", return_value=[]),
                patch("ml_watcher.notifiers.EmailNotifier.send") as send_mock,
            ):
                run_watcher(cfg, print_report=False, channels=["email"])

            send_mock.assert_called_once()
            self.assertEqual(store.load_queue(), [])
            self.assertIn("email", store.load_seen().get("MLV200", []))


if __name__ == "__main__":
    unittest.main()