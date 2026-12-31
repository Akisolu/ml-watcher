from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any


def atomic_write_json(path: Path, payload: Any) -> None:
    """Escribe JSON de forma atómica: primero un ``*.tmp`` y luego ``replace``.

    Así se evita dejar el archivo de estado truncado o corrupto si el proceso se
    interrumpe a mitad de la escritura.
    """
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


class StateStore:
    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.seen_path = state_dir / "seen_items.json"
        self.queue_path = state_dir / "pending_alerts.json"

    def load_seen(self) -> dict[str, list[str]]:
        return load_json(self.seen_path, {})

    def save_seen(self, seen_map: dict[str, list[str]]) -> None:
        atomic_write_json(self.seen_path, seen_map)

    @staticmethod
    def mark_seen(seen_map: dict[str, list[str]], item_id: str, channel: str) -> None:
        """Agrega ``channel`` a los canales vistos del ítem (idempotente y ordenado)."""
        channels = set(seen_map.get(item_id, []))
        channels.add(channel)
        seen_map[item_id] = sorted(channels)

    def load_queue(self) -> list[dict[str, Any]]:
        return load_json(self.queue_path, [])

    def save_queue(self, queue: list[dict[str, Any]]) -> None:
        atomic_write_json(self.queue_path, queue)

    def enqueue_alert(
        self,
        channel: str,
        subject: str,
        items: list[dict[str, Any]],
        error_msg: str,
        retry_delay_hours: float,
    ) -> None:
        queue = self.load_queue()
        now = datetime.now(timezone.utc)
        # attempts arranca en 1 porque el envío inicial ya se intentó y falló.
        queue.append(
            {
                "channel": channel,
                "created_at": now.isoformat(),
                "next_retry_at": (now + timedelta(hours=retry_delay_hours)).isoformat(),
                "attempts": 1,
                "last_error": error_msg,
                "subject": subject,
                "items": items,
            }
        )
        self.save_queue(queue)