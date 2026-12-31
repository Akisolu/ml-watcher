from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from .config import WatchConfig
from .fetcher import collect_candidates
from .notifiers import Notifier, build_notifiers, format_report
from .storage import StateStore

LOG = logging.getLogger("ml_watcher.runner")


def _flush_pending_queue(
    store: StateStore,
    notifiers: dict[str, Notifier],
    seen_map: dict[str, list[str]],
) -> bool:
    queue = store.load_queue()
    if not queue:
        return False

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
                    store.mark_seen(seen_map, str(it["id"]), channel)
                    dirty_seen = True
        except Exception as exc:
            LOG.warning("Reintento '%s' fallido (intento %d): %s", channel, attempts, exc)
            entry["attempts"] = attempts
            entry["last_error"] = str(exc)
            entry["next_retry_at"] = (now + timedelta(hours=notifier.retry_delay_hours)).isoformat()
            if notifier.max_attempts > 0 and attempts >= notifier.max_attempts:
                LOG.error("Alerta '%s' alcanzó max_attempts=%d; se descarta.", channel, notifier.max_attempts)
            else:
                remaining.append(entry)

    store.save_queue(remaining)
    return dirty_seen


def run_watcher(
    cfg: WatchConfig,
    *,
    print_report: bool = True,
    channels: list[str] | None = None,
) -> list[dict[str, Any]]:
    active_channels = list(channels) if channels is not None else list(cfg.enabled_channels or [])
    notifiers = build_notifiers(cfg, active_channels)
    store = StateStore(cfg.state_dir)
    seen_map = store.load_seen()

    if notifiers and _flush_pending_queue(store, notifiers, seen_map):
        store.save_seen(seen_map)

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
        print(format_report(new_items, header=subject))

    if not notifiers:
        for it in new_items:
            store.mark_seen(seen_map, it["id"], "console")
        store.save_seen(seen_map)
        return new_items

    for ch_name, notifier in notifiers.items():
        pending_for_ch = [it for it in new_items if ch_name not in set(seen_map.get(it["id"], []))]
        if not pending_for_ch:
            continue
        try:
            notifier.send(subject, pending_for_ch)
            LOG.info("Notificación enviada por '%s' (%d ítem(s)).", ch_name, len(pending_for_ch))
            for it in pending_for_ch:
                store.mark_seen(seen_map, it["id"], ch_name)
        except Exception as exc:
            LOG.warning("Canal '%s' no disponible (%s). Encolando para reintento.", ch_name, exc)
            store.enqueue_alert(
                ch_name,
                subject,
                pending_for_ch,
                str(exc),
                retry_delay_hours=notifier.retry_delay_hours,
            )

    store.save_seen(seen_map)
    return new_items