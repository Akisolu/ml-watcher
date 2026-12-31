# Guía: agregar un nuevo notificador a ml-watcher

Esta guía explica cómo añadir un canal de notificación nuevo (por ejemplo Telegram, Discord, Slack o un webhook propio) sin romper el estado, la cola de reintentos ni la configuración existente.

La implementación de ejemplo usa **Telegram** porque es un canal realista y se puede resolver solo con la biblioteca estándar (`urllib`). El mismo patrón aplica a cualquier otro canal.

## 1. Entender el contrato

Todo canal implementa el protocolo `Notifier` definido en `src/ml_watcher/notifiers.py`:

```python
class Notifier(Protocol):
    name: str
    retry_delay_hours: float
    max_attempts: int

    def send(self, subject: str, items: list[dict[str, Any]]) -> None: ...
```

Reglas importantes:

- `name` debe ser el nombre del canal en minúsculas. Se usa como clave del registro, en `seen_items.json` y en `pending_alerts.json`. **No lo cambies** una vez que haya estado guardado: los ítems se marcarían como no vistos y las alertas pendientes quedarían sin canal activo.
- `send()` recibe el asunto y la lista de ítems ya filtrados. Cada ítem tiene esta forma:

  ```python
  {
      "id": "MLV123",
      "title": "Conector RJ45 categoría 6",
      "price": 45.0,
      "currency": "USD",
      "condition": "used",
      "permalink": "https://...",
      "query": "conectores rj45",
  }
  ```

  No asumas que todos los campos tienen valor; `price`, `currency`, `condition` y `permalink` pueden ser `None` o faltar en fixtures.
- `send()` debe **lanzar una excepción si la entrega falla** (por ejemplo `urllib.error.HTTPError` o `OSError`). No captures el error y lo ignores.
- No implementes reintentos dentro del notificador. El runner encola los fallos en `pending_alerts.json`, espera `retry_delay_hours`, incrementa `attempts` y descarta la entrada si `max_attempts > 0` y se alcanza el límite.
- La entrega es *at-least-once*: si `send()` entrega parcialmente y luego lanza una excepción, el reintento puede duplicar el mensaje. Si tu canal lo permite, haz el envío idempotente.
- Usa `format_report(items, header=subject)` si quieres el mismo formato de texto que el correo; puedes recortarlo o transformarlo según los límites del canal.
- Sin dependencias externas: solo biblioteca estándar de Python (3.10+).
- No incluyas secretos (tokens, webhooks) en logs, excepciones ni archivos versionados.

## 2. Añadir la configuración

En `src/ml_watcher/config.py` crea una dataclass para el canal y un campo opcional en `WatchConfig`:

```python
@dataclass(frozen=True)
class TelegramConfig:
    bot_token: str
    chat_id: str
    timeout_seconds: int = 20
    retry_delay_hours: float = 6.0
    max_attempts: int = 0


@dataclass(frozen=True)
class WatchConfig:
    # ... campos existentes ...
    telegram: TelegramConfig | None = None
```

En `load_config(path)` lee la sección y aplica la misma precedencia que SMTP: **las variables de entorno sobrescriben el JSON**.

```python
telegram_raw = raw.get("telegram")
telegram_cfg = None
if telegram_raw:
    telegram_cfg = TelegramConfig(
        bot_token=os.environ.get("ML_WATCHER_TELEGRAM_BOT_TOKEN")
        or telegram_raw.get("bot_token", ""),
        chat_id=os.environ.get("ML_WATCHER_TELEGRAM_CHAT_ID")
        or telegram_raw.get("chat_id", ""),
        timeout_seconds=int(telegram_raw.get("timeout_seconds", 20)),
        retry_delay_hours=float(telegram_raw.get("retry_delay_hours", 6.0)),
        max_attempts=int(telegram_raw.get("max_attempts", 0)),
    )
```

Y pásalo en el `return WatchConfig(..., telegram=telegram_cfg)`.

Añade un ejemplo a `config.example.json` (usa valores de relleno, nunca reales):

```json
"telegram": {
  "bot_token": "",
  "chat_id": "",
  "timeout_seconds": 20,
  "retry_delay_hours": 6.0,
  "max_attempts": 0
}
```

## 3. Implementar el notificador

En `src/ml_watcher/notifiers.py` agrega la clase junto a `EmailNotifier`:

```python
import urllib.error
import urllib.parse
import urllib.request


class TelegramNotifier:
    name = "telegram"

    def __init__(self, cfg: TelegramConfig) -> None:
        self.cfg = cfg
        self.retry_delay_hours = cfg.retry_delay_hours
        self.max_attempts = cfg.max_attempts

    def send(self, subject: str, items: list[dict[str, Any]]) -> None:
        text = format_report(items, header=subject)
        payload = urllib.parse.urlencode(
            {
                "chat_id": self.cfg.chat_id,
                "text": text[:4096],
            }
        ).encode("utf-8")
        url = f"https://api.telegram.org/bot{self.cfg.bot_token}/sendMessage"
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={
                "User-Agent": "ml-watcher/1.0",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        # urlopen lanza HTTPError/URLError/OSError si falla: el runner lo encola.
        with urllib.request.urlopen(req, timeout=self.cfg.timeout_seconds) as resp:
            resp.read()
```

Notas:

- `resp.read()` consume la respuesta para cerrar bien la conexión.
- Si la API devuelve `200 OK` pero con un error lógico en el cuerpo, revisa el JSON de respuesta y lanza `RuntimeError` para que el runner reintente.
- No pongas el token en el mensaje de error. `urllib` suele incluir la URL en el texto de `HTTPError`; si quieres protegerlo, captura `HTTPError` y relanza un error sin la URL.

## 4. Registrar el canal

En `build_notifiers()` de `src/ml_watcher/notifiers.py` añade el caso:

```python
def build_notifiers(cfg: WatchConfig, channels: list[str]) -> dict[str, Notifier]:
    registry: dict[str, Notifier] = {}
    for ch in channels:
        normalized = ch.strip().lower()
        if normalized == "email":
            if cfg.smtp is None:
                raise ValueError("Canal 'email' activado, pero falta configuración SMTP.")
            registry["email"] = EmailNotifier(cfg.smtp)
        elif normalized == "telegram":
            if cfg.telegram is None:
                raise ValueError("Canal 'telegram' activado, pero falta configuración telegram.")
            registry["telegram"] = TelegramNotifier(cfg.telegram)
        else:
            raise ValueError(f"Canal de notificación no soportado: '{ch}'")
    return registry
```

La clave del diccionario (`"telegram"`) debe ser exactamente `TelegramNotifier.name`. El runner usa esa clave para deduplicar, marcar vistos y encolar alertas por canal.

En `WatchConfig.enabled_channels` o `notifications.enabled` puedes habilitar el canal por defecto:

```json
"notifications": {
  "enabled": ["telegram"]
}
```

## 5. Exponerlo en la CLI (opcional)

`--channel telegram` ya funciona porque `--channel` acepta cualquier nombre que `build_notifiers()` reconozca. Si quieres un atajo simétrico a `--notify-email`:

1. En `src/ml_watcher/cli.py`, dentro de `parse_args()`:

   ```python
   parser.add_argument(
       "--notify-telegram",
       action="store_true",
       help="Activa el canal de notificación por Telegram (apagado por defecto).",
   )
   ```

2. En `main()`, después de fusionar `--channel` y `--notify-email`:

   ```python
   if args.notify_telegram and "telegram" not in channels:
       channels.append("telegram")
   ```

3. Actualiza la lista de flags en `README.md` y `README.es.md`.

Si añades un comando de prueba real (como `--test-email` / `send_test_email()`), sigue el mismo patrón: no debe consultar MercadoLibre ni tocar el estado y debe terminar tras enviar el mensaje de prueba.

## 6. Secrets y GitHub Actions

En el workflow donde se ejecute el watcher, pasa la configuración sensible por `env:` desde secrets y renderiza `config.json` en tiempo de ejecución, igual que se hace con SMTP y MercadoLibre:

```yaml
- name: Run watcher
  env:
    ML_WATCHER_SMTP_USER: ${{ secrets.ML_WATCHER_SMTP_USER }}
    ML_WATCHER_SMTP_PASS: ${{ secrets.ML_WATCHER_SMTP_PASS }}
    ML_WATCHER_TELEGRAM_BOT_TOKEN: ${{ secrets.ML_WATCHER_TELEGRAM_BOT_TOKEN }}
    ML_WATCHER_TELEGRAM_CHAT_ID: ${{ secrets.ML_WATCHER_TELEGRAM_CHAT_ID }}
    PYTHONPATH: src
  run: python -m ml_watcher.cli --config config.json --notify-email --channel telegram --no-report
```

Y en el paso que renderiza `config.json`, incluye la sección `telegram` con los valores no sensibles; los secretos se quedan en `env:` (o se inyectan en el JSON solo si el diseño del workflow lo requiere, nunca en git). Si agregas secrets nuevos, documéntalos en `README.md`, `README.es.md` y `AGENTS.md`.

## 7. Probar

Las pruebas usan `unittest` y simulan la red; no hagas llamadas reales.

En `tests/test_notifiers.py` (o en `tests/test_wacher.py`) cubre al menos:

1. **`build_notifiers`** construye `TelegramNotifier` con la config presente y lanza `ValueError` si falta.
2. **Envío correcto**: mockea `ml_watcher.notifiers.urllib.request.urlopen` con un context manager falso y verifica URL, método POST y payload; que no se loguee el token.
3. **Fallo de envío**: `urlopen` lanza `urllib.error.HTTPError` / `OSError`; el runner encola la alerta sin marcar el ítem como visto.
4. **Reintento exitoso**: como en `test_smtp_failure_enqueues_and_flush_retries_then_marks_seen`, forzar `next_retry_at` al pasado y verificar que se drena la cola y se marca `"telegram"` en `seen_items.json`.

Ejemplo mínimo de mock:

```python
class _Resp:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


with patch("ml_watcher.notifiers.urllib.request.urlopen", return_value=_Resp({"ok": True})) as mock:
    TelegramNotifier(cfg).send("asunto", [item])

req = mock.call_args.args[0]
assert req.get_method() == "POST"
```

Ejecuta la suite completa antes de commitear:

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## 8. Documentar

- `README.md` y `README.es.md`: campos nuevos de configuración, variables de entorno, flags de CLI y secrets.
- `AGENTS.md`: actualiza el mapa/reglas si el canal introduce una convención nueva.
- `config.example.json`: añade la sección con placeholders.
- Si el canal es específico de un watch concreto, la configuración del watch va en su rama `watch/<tema>`, no en `main`.

## 9. Checklist final

- [ ] Solo biblioteca estándar; sin dependencias nuevas.
- [ ] `name`, clave de `build_notifiers()` y valor de `--channel`/`notifications.enabled` coinciden.
- [ ] `send()` lanza excepción ante cualquier fallo de entrega.
- [ ] Configuración leída con valores por defecto y variables de entorno con prioridad sobre JSON.
- [ ] Secrets nunca en git, logs ni mensajes de excepción.
- [ ] Tests de éxito, fallo, encolado y reintento pasan con la suite completa.
- [ ] `README.md`, `README.es.md`, `AGENTS.md` y `config.example.json` actualizados.
- [ ] Commits con formato `tipo(scope): descripción` en inglés, sin coautoría IA.
