from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import json
import logging
import os
from pathlib import Path
import smtplib
import ssl
from typing import Any, Protocol
import urllib.parse
import urllib.request

LOG = logging.getLogger("ml_watcher")


class Notifier(Protocol):
    name: str

    def send(self, subject: str, items: list[dict[str, Any]]) -> None: ...


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    username: str
    password: str
    mail_from: str
    mail_to: list[str]
    use_starttls: bool = True
    timeout_seconds: int = 20
    retry_delay_hours: float = 6.0
    max_attempts: int = 0  # 0 = reintentar hasta que funcione


@dataclass(frozen=True)
class WatchConfig:
    site_id: str
    queries: list[str]
    required_keywords: list[str]
    limit_per_query: int = 20
    max_price: float | None = None
    state_dir: Path = Path("./state")
    enabled_channels: list[str] | None = None
    smtp: SmtpConfig | None = None


class EmailNotifier:
    name = "email"

    def __init__(self, cfg: SmtpConfig) -> None:
        self.cfg = cfg

    def _build_message(self, subject: str, items: list[dict[str, Any]]) -> EmailMessage:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.cfg.mail_from
        msg["To"] = ", ".join(self.cfg.mail_to)
        msg.set_content(format_terminal_report(items, header=subject))
        return msg

    def send(self, subject: str, items: list[dict[str, Any]]) -> None:
        msg = self._build_message(subject, items)
        context = ssl.create_default_context()

        if self.cfg.use_starttls:
            with smtplib.SMTP(self.cfg.host, self.cfg.port, timeout=self.cfg.timeout_seconds) as server:
                server.ehlo()
                server.starttls(context=context)
                server.ehlo()
                if self.cfg.username:
                    server.login(self.cfg.username, self.cfg.password)
                server.send_message(msg)
        else:
            with smtplib.SMTP_SSL(
                self.cfg.host,
                self.cfg.port,
                timeout=self.cfg.timeout_seconds,
                context=context,
            ) as server:
                if self.cfg.username:
                    server.login(self.cfg.username, self.cfg.password)
                server.send_message(msg)


def format_terminal_report(items: list[dict[str, Any]], header: str = "Reporte ML Watcher") -> str:
    lines = [f"=== {header} ({len(items)}) ==="]
    for it in items:
        lines.append(f"- {it.get('title')}")
        lines.append(
            f"  Precio: {it.get('price')} {it.get('currency')} | Estado: {it.get('condition')} | Query: {it.get('query')}"
        )
        lines.append(f"  Link:   {it.get('permalink')}")
    return "\n".join(lines)


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp_path.replace(path)


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def fetch_mercadolibre_api(site_id: str, query: str, limit: int) -> list[dict[str, Any]]:
    params = urllib.parse.urlencode({"q": query, "limit": limit})
    url = f"https://api.mercadolibre.com/sites/{site_id}/search?{params}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "ml-watcher/1.0 (+https://github.com/tu-usuario/ml-watcher)",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("results", [])
    return results if isinstance(results, list) else []


def matches_filters(item: dict[str, Any], cfg: WatchConfig) -> bool:
    title = str(item.get("title", "")).lower()
    if cfg.required_keywords:
        if not any(kw.lower() in title for kw in cfg.required_keywords):
            return False
    if cfg.max_price is not None:
        price = item.get("price")
        if isinstance(price, (int, float)) and price > cfg.max_price:
            return False
    return True


def collect_candidates(cfg: WatchConfig) -> list[dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    errors: list[str] = []

    for query in cfg.queries:
        try:
            raw_items = fetch_mercadolibre_api(cfg.site_id, query, cfg.limit_per_query)
        except Exception as exc:
            msg = f"Consulta '{query}' falló: {exc}"
            LOG.warning(msg)
            errors.append(msg)
            continue

        for item in raw_items:
            item_id = item.get("id")
            if not item_id or not matches_filters(item, cfg):
                continue
            found[str(item_id)] = {
                "id": str(item_id),
                "title": item.get("title", ""),
                "price": item.get("price"),
                "currency": item.get("currency_id"),
                "condition": item.get("condition"),
                "permalink": item.get("permalink"),
                "query": query,
            }

    if errors and not found:
        raise RuntimeError("Todas las consultas fallaron: " + " | ".join(errors))
    return list(found.values())


def build_notifiers(cfg: WatchConfig, channels: list[str]) -> dict[str, Notifier]:
    registry: dict[str, Notifier] = {}
    for ch in channels:
        normalized = ch.strip().lower()
        if normalized == "email":
            if cfg.smtp is None:
                raise ValueError("Canal 'email' activado, pero falta configuración SMTP.")
            registry["email"] = EmailNotifier(cfg.smtp)
        else:
            raise ValueError(f"Canal de notificación no soportado: '{ch}'")
    return registry


def _mark_seen(seen_map: dict[str, list[str]], item_id: str, channel: str) -> None:
    channels = set(seen_map.get(item_id, []))
    channels.add(channel)
    seen_map[item_id] = sorted(channels)


def _retry_delay_hours(cfg: WatchConfig, channel: str) -> float:
    if channel == "email" and cfg.smtp is not None:
        return cfg.smtp.retry_delay_hours
    return 6.0


def _max_attempts(cfg: WatchConfig, channel: str) -> int:
    if channel == "email" and cfg.smtp is not None:
        return cfg.smtp.max_attempts
    return 0


def enqueue_alert(
    cfg: WatchConfig,
    channel: str,
    subject: str,
    items: list[dict[str, Any]],
    error_msg: str,
) -> None:
    queue_path = cfg.state_dir / "pending_alerts.json"
    queue: list[dict[str, Any]] = load_json(queue_path, [])
    now = datetime.now(timezone.utc)
    delay = _retry_delay_hours(cfg, channel)
    queue.append(
        {
            "channel": channel,
            "created_at": now.isoformat(),
            "next_retry_at": (now + timedelta(hours=delay)).isoformat(),
            "attempts": 1,
            "last_error": error_msg,
            "subject": subject,
            "items": items,
        }
    )
    atomic_write_json(queue_path, queue)


def flush_pending_queue(
    cfg: WatchConfig,
    notifiers: dict[str, Notifier],
    seen_map: dict[str, list[str]],
    seen_path: Path,
) -> None:
    queue_path = cfg.state_dir / "pending_alerts.json"
    queue: list[dict[str, Any]] = load_json(queue_path, [])
    if not queue:
        return

    now = datetime.now(timezone.utc)
    remaining: list[dict[str, Any]] = []
    dirty_seen = False

    for entry in queue:
        channel = str(entry.get("channel", "email")).lower()
        notifier = notifiers.get(channel)
        if notifier is None:
            remaining.append(entry)
            continue

        next_retry = datetime.fromisoformat(entry["next_retry_at"])
        if next_retry > now:
            remaining.append(entry)
            continue

        attempts = int(entry.get("attempts", 0)) + 1
        items = entry["items"]
        subject = entry["subject"]

        try:
            notifier.send(subject, items)
            LOG.info("Alerta pendiente enviada por '%s' tras %d intento(s).", channel, attempts)
            for it in items:
                if it.get("id"):
                    _mark_seen(seen_map, str(it["id"]), channel)
                    dirty_seen = True
        except Exception as exc:
            LOG.warning("Reintento '%s' fallido (intento %d): %s", channel, attempts, exc)
            entry["attempts"] = attempts
            entry["last_error"] = str(exc)
            delay = _retry_delay_hours(cfg, channel)
            entry["next_retry_at"] = (now + timedelta(hours=delay)).isoformat()
            max_att = _max_attempts(cfg, channel)
            if max_att > 0 and attempts >= max_att:
                LOG.error("Alerta '%s' alcanzó max_attempts=%d; se descarta.", channel, max_att)
            else:
                remaining.append(entry)

    if dirty_seen:
        atomic_write_json(seen_path, seen_map)
    atomic_write_json(queue_path, remaining)


def run_watcher(
    cfg: WatchConfig,
    *,
    print_report: bool = True,
    channels: list[str] | None = None,
) -> list[dict[str, Any]]:
    active_channels = list(channels) if channels is not None else list(cfg.enabled_channels or [])
    notifiers = build_notifiers(cfg, active_channels)

    seen_path = cfg.state_dir / "seen_items.json"
    seen_map: dict[str, list[str]] = load_json(seen_path, {})

    # 1. Reintentar alertas pendientes antes de consultar novedades
    if notifiers:
        flush_pending_queue(cfg, notifiers, seen_map, seen_path)

    # 2. Buscar coincidencias
    candidates = collect_candidates(cfg)
    if notifiers:
        new_items = [
            it
            for it in candidates
            if not all(ch in set(seen_map.get(it["id"], [])) for ch in notifiers)
        ]
    else:
        new_items = [it for it in candidates if it["id"] not in seen_map]

    if not new_items:
        LOG.info("Sin novedades.")
        return []

    subject = f"[ML Watcher {cfg.site_id}] {len(new_items)} nueva(s) coincidencia(s)"

    if print_report:
        print(format_terminal_report(new_items, header=subject))

    if not notifiers:
        for it in new_items:
            _mark_seen(seen_map, it["id"], "console")
        atomic_write_json(seen_path, seen_map)
        return new_items

    for ch_name, notifier in notifiers.items():
        pending_for_ch = [it for it in new_items if ch_name not in set(seen_map.get(it["id"], []))]
        if not pending_for_ch:
            continue
        try:
            notifier.send(subject, pending_for_ch)
            LOG.info("Notificación enviada por '%s' (%d ítem(s)).", ch_name, len(pending_for_ch))
            for it in pending_for_ch:
                _mark_seen(seen_map, it["id"], ch_name)
        except Exception as exc:
            LOG.warning("Canal '%s' no disponible (%s). Encolando para reintento.", ch_name, exc)
            enqueue_alert(cfg, ch_name, subject, pending_for_ch, str(exc))

    atomic_write_json(seen_path, seen_map)
    return new_items


def load_config(path: Path) -> WatchConfig:
    raw = json.loads(path.read_text(encoding="utf-8"))
    smtp_raw = raw.get("smtp")
    smtp_cfg = None
    if smtp_raw:
        password = os.environ.get("ML_WATCHER_SMTP_PASS") or smtp_raw.get("password", "")
        username = os.environ.get("ML_WATCHER_SMTP_USER") or smtp_raw.get("username", "")
        smtp_cfg = SmtpConfig(
            host=smtp_raw["host"],
            port=int(smtp_raw.get("port", 587)),
            username=username,
            password=password,
            mail_from=smtp_raw["from"],
            mail_to=list(smtp_raw["to"]),
            use_starttls=bool(smtp_raw.get("starttls", True)),
            timeout_seconds=int(smtp_raw.get("timeout_seconds", 20)),
            retry_delay_hours=float(smtp_raw.get("retry_delay_hours", 6.0)),
            max_attempts=int(smtp_raw.get("max_attempts", 0)),
        )

    notifications_raw = raw.get("notifications", {})
    enabled_channels = list(notifications_raw.get("enabled", []))

    return WatchConfig(
        site_id=raw["site_id"],
        queries=list(raw["queries"]),
        required_keywords=list(raw.get("required_keywords", [])),
        limit_per_query=int(raw.get("limit_per_query", 20)),
        max_price=raw.get("max_price"),
        state_dir=Path(raw.get("state_dir", "./state")),
        enabled_channels=enabled_channels,
        smtp=smtp_cfg,
    )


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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = parse_args(argv)
    cfg = load_config(args.config)

    channels = list(args.channels)
    if args.notify_email and "email" not in channels:
        channels.append("email")

    run_watcher(
        cfg,
        print_report=not args.no_report,
        channels=channels,
    )


if __name__ == "__main__":
    main()