from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .config import load_config
from .notifiers import send_test_email
from .runner import run_watcher


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Monitor configurable de publicaciones en MercadoLibre.")
    parser.add_argument("--config", type=Path, default=Path("config.json"), help="Ruta al archivo JSON de configuración.")
    parser.add_argument("--no-report", action="store_true", help="Desactiva el reporte final en terminal.")
    parser.add_argument(
        "--notify-email",
        action="store_true",
        help="Activa el canal de notificación por correo (apagado por defecto).",
    )
    parser.add_argument(
        "--channel",
        action="append",
        dest="channels",
        default=[],
        help="Añade un canal de notificación explícito (ej. --channel email).",
    )
    parser.add_argument(
        "--test-email",
        action="store_true",
        help="Envía un correo real de prueba usando la configuración SMTP y termina sin consultar MercadoLibre.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = parse_args(argv)
    cfg = load_config(args.config)

    if args.test_email:
        try:
            send_test_email(cfg)
        except ValueError as exc:
            raise SystemExit(f"Error: {exc}") from exc
        logging.getLogger("ml_watcher.cli").info("Correo de prueba enviado.")
        return

    # --channel y --notify-email se fusionan sin duplicar "email".
    # Un --channel explícito (aunque sea solo) reemplaza a notifications.enabled.
    channels = list(args.channels)
    if args.notify_email and "email" not in channels:
        channels.append("email")

    run_watcher(cfg, print_report=not args.no_report, channels=channels)


if __name__ == "__main__":
    main()