from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path


@dataclass(frozen=True)
class SmtpConfig:
    """Configuración del canal de correo.

    ``use_starttls=True`` negocia STARTTLS sobre un SMTP normal (p. ej. puerto 587);
    ``False`` abre directamente una conexión SMTP_SSL (p. ej. puerto 465).
    ``max_attempts=0`` significa reintentar hasta que la entrega tenga éxito.
    """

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
    """Configuración de una corrida del monitor.

    - ``required_keywords``: términos que deben aparecer en el título; vacío desactiva
      el filtro y, si hay varios, basta con que coincida cualquiera (OR).
    - ``max_price``: precio máximo inclusivo; ``None`` desactiva el filtro.
    - ``enabled_channels``: canales por defecto cuando ``run_watcher`` no recibe una
      lista explícita; ``None`` y ``[]`` equivalen a "ningún canal".
    - ``ml_access_token``: token OAuth para la API de MercadoLibre; se lee de la
      variable de entorno ``ML_WATCHER_ML_ACCESS_TOKEN`` (el endpoint público puede
      responder 403 a peticiones anónimas).
    """

    site_id: str
    queries: list[str]
    required_keywords: list[str]
    limit_per_query: int = 20
    max_price: float | None = None
    state_dir: Path = Path("./state")
    enabled_channels: list[str] | None = None
    smtp: SmtpConfig | None = None
    ml_access_token: str | None = None


def load_config(path: Path) -> WatchConfig:
    raw = json.loads(path.read_text(encoding="utf-8"))
    smtp_raw = raw.get("smtp")
    smtp_cfg = None
    if smtp_raw:
        # Las variables de entorno tienen prioridad sobre las credenciales del JSON.
        username = os.environ.get("ML_WATCHER_SMTP_USER") or smtp_raw.get("username", "")
        password = os.environ.get("ML_WATCHER_SMTP_PASS") or smtp_raw.get("password", "")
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
    # Sin sección ``notifications`` no se habilita ningún canal por configuración.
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
        ml_access_token=os.environ.get("ML_WATCHER_ML_ACCESS_TOKEN") or None,
    )