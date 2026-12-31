# ml-watcher

`ml-watcher` es un monitor modular en Python para publicaciones de MercadoLibre. Consulta un conjunto configurable de búsquedas, aplica filtros por palabras clave y precio, imprime por defecto un reporte en la terminal y puede enviar notificaciones mediante canales desacoplados con colas persistentes de reintentos.

El proyecto usa únicamente la biblioteca estándar de Python.

## Estrategia de ramas

- `main` es la plantilla pública y reutilizable. Contiene los módulos genéricos, `config.example.json`, las pruebas unitarias y la integración continua.
- Las ramas dedicadas, como `watch/<tema>`, contienen búsquedas, filtros, configuración y workflows programados específicos del usuario. Las reglas de búsqueda deben mantenerse en esas ramas, no en la plantilla genérica.

### Workflows programados y rama por defecto

GitHub Actions solo dispara workflows `schedule` desde la **rama por defecto** del repositorio. Un workflow que exista únicamente en una rama `watch/<tema>` no se ejecutará de forma programada salvo que esa rama sea la rama por defecto.

Por esa razón, el workflow programado del monitoreo de Wii U GamePad (`watch-wii-u-gamepad`) vive en `main`, en `.github/workflows/watch-wii-u-gamepad.yml`. Hace checkout de `watch/wii-u-gamepad` para leer `config.watch.json`, ejecuta el watcher con `--no-report` y devuelve el `watch-state/` actualizado a esa rama. Es una excepción intencional a la estrategia de ramas, mantenida en `main` solo por cómo programa GitHub los workflows. Acopla la plantilla reutilizable a un monitoreo concreto y conviene evitarla cuando sea posible.

Guía para nuevos usuarios:

- Preferido: usa un repositorio por monitoreo y haz que su rama `watch/<tema>` sea la rama por defecto, así el workflow programado vive en esa misma rama junto con su configuración y estado.
- Si mantienes un repositorio plantilla compartido, aísla los workflows programados en una rama/repositorio de despliegue dedicado, o acepta esta excepción documentada y elimínala al reutilizar la plantilla para otro monitoreo.

El workflow de ejemplo espera estos secrets del repositorio: `ML_WATCHER_SMTP_HOST`, `ML_WATCHER_SMTP_PORT`, `ML_WATCHER_SMTP_STARTTLS`, `ML_WATCHER_SMTP_FROM`, `ML_WATCHER_SMTP_TO` (separados por coma), `ML_WATCHER_SMTP_USER` y `ML_WATCHER_SMTP_PASS`. El `config.watch.json` de la rama solo contiene búsquedas, filtros y el directorio de estado; los valores SMTP se inyectan en tiempo de ejecución para que direcciones y credenciales nunca queden en git.

El workflow también espera los secrets OAuth de MercadoLibre: `ML_WATCHER_ML_CLIENT_ID`, `ML_WATCHER_ML_CLIENT_SECRET` y `ML_WATCHER_ML_REFRESH_TOKEN`. Como MercadoLibre rota el refresh token en cada uso, el workflow lo renueva al inicio de cada corrida y guarda el nuevo valor en `ML_WATCHER_ML_REFRESH_TOKEN` mediante `gh secret set`; eso requiere un secret `ML_WATCHER_GH_PAT` con permiso de escritura sobre los secrets del repositorio.

## Arquitectura

```text
src/ml_watcher/
├── __init__.py
├── cli.py        # Punto de entrada argparse y opciones de CLI
├── config.py     # SmtpConfig, WatchConfig y carga JSON/entorno
├── fetcher.py    # Consulta API, filtros, normalización y fallback_items
├── notifiers.py  # Protocolo Notifier, formato de reporte y EmailNotifier
├── oauth.py      # Helper OAuth de MercadoLibre (auth-url, exchange, refresh)
├── runner.py     # Drenado de cola, deduplicación por canal y despacho
└── storage.py    # Escritura JSON atómica y estado de vistos/cola

tests/
├── test_wacher.py  # Fetcher, filtros, runner, cola, 403 y fallback (fixture genérica RJ45)
└── test_oauth.py   # OAuth, bearer token y URL de autorización
```

El estado de ejecución se guarda dentro de `state_dir`:

- `seen_items.json`: IDs de ítems y canales que ya los recibieron o reportaron.
- `pending_alerts.json`: alertas fallidas con `attempts`, `next_retry_at`, `last_error`, asunto e ítems.

El estado JSON se escribe de forma atómica: primero en `*.tmp` y luego mediante `Path.replace(...)`, reduciendo el riesgo de corruptura.

## Instalación y uso rápido

No se requieren paquetes externos. Desde la raíz del repositorio, ejecuta el módulo con el directorio de código fuente en `PYTHONPATH`.

### PowerShell (Windows)

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json
```

El reporte de terminal está habilitado por defecto. Para desactivarlo:

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json --no-report
```

Las notificaciones por correo están desactivadas por defecto. Habilítalas con cualquiera de estas opciones:

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json --notify-email

$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json --channel email
```

### Bash/Linux

```bash
PYTHONPATH=src python -m ml_watcher.cli --config config.json
PYTHONPATH=src python -m ml_watcher.cli --config config.json --no-report
PYTHONPATH=src python -m ml_watcher.cli --config config.json --notify-email
PYTHONPATH=src python -m ml_watcher.cli --config config.json --channel email
```

La CLI acepta:

- `--config PATH`: ruta del JSON de configuración; valor predeterminado: `config.json`.
- `--no-report`: deshabilita el reporte final en terminal.
- `--notify-email`: habilita el canal `email`.
- `--channel NAME`: habilita explícitamente un canal; actualmente solo se admite `email`.
- `--test-email`: envía un correo real de prueba con la configuración SMTP y termina sin consultar MercadoLibre ni tocar el estado.

### Enviar un correo de prueba

Para verificar el envío SMTP localmente, asegúrate de que `config.json` (o el archivo pasado con `--config`) tenga una sección `smtp` y ejecuta:

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json --test-email
```

```bash
PYTHONPATH=src python -m ml_watcher.cli --config config.json --test-email
```

El mensaje se envía a todas las direcciones de `smtp.to` con asunto `[ML Watcher] Correo de prueba`. El usuario y la contraseña se pueden pasar con `ML_WATCHER_SMTP_USER` y `ML_WATCHER_SMTP_PASS` como de costumbre.

Desde GitHub, ejecuta manualmente **Actions → Test Email → Run workflow** (`.github/workflows/test-email.yml`). Solo requiere los secrets del repositorio `ML_WATCHER_SMTP_*`, envía a `ML_WATCHER_SMTP_TO`, no consulta MercadoLibre y no modifica `watch-state/`.

## Configuración

Copia `config.example.json` como `config.json` y edítalo:

```json
{
  "site_id": "MLV",
  "queries": [
    "ejemplo consulta"
  ],
  "required_keywords": [],
  "limit_per_query": 20,
  "max_price": null,
  "state_dir": "./state",
  "notifications": {
    "enabled": []
  },
  "smtp": {
    "host": "smtp.example.com",
    "port": 587,
    "username": "",
    "password": "",
    "from": "alerts@example.com",
    "to": [
      "recipient@example.com"
    ],
    "starttls": true,
    "timeout_seconds": 20,
    "retry_delay_hours": 6.0,
    "max_attempts": 0
  }
}
```

Campos principales:

- `site_id`: identificador del sitio de MercadoLibre usado en la URL de la API.
- `queries`: términos de búsqueda.
- `required_keywords`: términos que deben aparecer en el título de una coincidencia; una lista vacía desactiva este filtro.
- `limit_per_query`: máximo de resultados solicitado por búsqueda.
- `max_price`: precio máximo permitido para las coincidencias; `null` desactiva el filtro.
- `state_dir`: directorio para `seen_items.json` y `pending_alerts.json`.
- `notifications.enabled`: canales habilitados cuando `run_watcher` no recibe una lista explícita de canales.
- `smtp`: host, puerto, credenciales, remitente, destinatarios, TLS, timeout, intervalo de reintento y máximo de intentos.

El usuario y la contraseña SMTP pueden proporcionarse mediante variables de entorno opcionales. Las variables de entorno tienen prioridad sobre los valores del JSON:

```powershell
$env:ML_WATCHER_SMTP_USER = "user@example.com"
$env:ML_WATCHER_SMTP_PASS = "password"
```

```bash
export ML_WATCHER_SMTP_USER='user@example.com'
export ML_WATCHER_SMTP_PASS='password'
```

`max_attempts` es `0` por defecto, lo que significa reintentar hasta que la entrega funcione. Un valor positivo descarta una alerta después de alcanzar esa cantidad de intentos.

## Autenticación de la API de MercadoLibre (OAuth)

MercadoLibre puede responder `403 Forbidden` a búsquedas anónimas. El fetcher envía `Authorization: Bearer <token>` cuando la variable de entorno `ML_WATCHER_ML_ACCESS_TOKEN` está definida (se carga en `WatchConfig.ml_access_token`).

Para obtener los tokens iniciales:

1. Crea una aplicación en el DevCenter de MercadoLibre de tu país (Venezuela: `https://developers.mercadolibre.com.ve/devcenter/`). Registra una URI de redirección HTTPS (por ejemplo `https://example.com/callback`), habilita permisos de lectura y acceso offline, y deja PKCE desactivado para este flujo simple. Anota el APP ID y el Secret Key.
2. Genera la URL de autorización y ábrela en el navegador:

```bash
PYTHONPATH=src python -m ml_watcher.oauth auth-url \
  --client-id APP_ID \
  --redirect-uri https://example.com/callback
```

3. Inicia sesión, autoriza la aplicación y copia el parámetro `code` de la URL de redirección en la barra de direcciones (la página puede no cargar).
4. Canjea el código por tokens:

```bash
PYTHONPATH=src python -m ml_watcher.oauth exchange \
  --client-id APP_ID \
  --client-secret SECRET_KEY \
  --code CODE \
  --redirect-uri https://example.com/callback
```

Guarda el `refresh_token` de la salida. Los access tokens expiran en unas pocas horas (`expires_in`). Los refresh tokens son de un solo uso: cada renovación devuelve un `refresh_token` nuevo que reemplaza al anterior.

```bash
PYTHONPATH=src python -m ml_watcher.oauth refresh \
  --client-id APP_ID \
  --client-secret SECRET_KEY \
  --refresh-token REFRESH_TOKEN
```

Usa el `access_token` resultante como `ML_WATCHER_ML_ACCESS_TOKEN` para corridas locales. El workflow programado hace la renovación y rotación del secret automáticamente.

## Notificaciones y reintentos

Por cada canal activo, el runner envía únicamente los ítems que todavía no estén marcados como vistos para ese canal. Una entrega correcta marca el ítem como visto para ese canal. Si falla la entrega, la alerta se añade a `pending_alerts.json` y el ítem permanece sin marcar como visto para ese canal.

Las entradas pendientes se revisan en ejecuciones posteriores. Solo se reintentan después de `next_retry_at`; un reintento correcto marca el ítem como visto y elimina la entrada de la cola.

Cuando no hay ningún canal de notificación activo, el reporte final se imprime si `print_report` es verdadero y cada coincidencia se marca como vista para el canal sintético `console`.

## Cómo agregar un nuevo canal

Implementa el protocolo `Notifier` de `src/ml_watcher/notifiers.py`:

```python
from typing import Any


class MiNotifier:
    name = "mi-canal"
    retry_delay_hours = 6.0
    max_attempts = 0

    def send(self, subject: str, items: list[dict[str, Any]]) -> None:
        ...
```

Registra el canal en `build_notifiers()` y expónlo como valor aceptado por `--channel` en la CLI. El nombre del canal debe coincidir con `Notifier.name` y con la clave usada por el runner. El manejo de fallos y la persistencia de la cola están implementados en `runner.py` y `storage.py`; la implementación solo necesita lanzar una excepción cuando falle la entrega.

Para una guía completa paso a paso (configuración, variables de entorno, CLI, secrets, pruebas y checklist), consulta [docs/adding-a-notifier.md](docs/adding-a-notifier.md).

## Pruebas

La suite de pruebas usa `unittest` y comportamiento de red simulado; no requiere acceso a red.

```powershell
python -m unittest discover -s tests -v
```

```bash
python -m unittest discover -s tests -v
```

## Limitaciones conocidas

El endpoint público `GET /sites/{site_id}/search` de MercadoLibre puede responder `403 Forbidden` en peticiones anónimas o por políticas de acceso. La respuesta puede contener:

```json
{
  "message": "forbidden",
  "error": "forbidden",
  "status": 403,
  "cause": []
}
```

Cuando falla una consulta, `collect_candidates` registra el error. Para acceso confiable se necesita un access token: ver "Autenticación de la API de MercadoLibre (OAuth)". `collect_candidates` no crea ni modifica `seen_items.json` ni `pending_alerts.json` como efecto secundario de un fallo de consulta. Si todas las consultas fallan, genera `RuntimeError`, a menos que se proporcionen `fallback_items` y al menos uno coincida con los filtros configurados. Por lo tanto, `collect_candidates(..., fallback_items=[...])` permite pruebas offline y fixtures. `fetch_from_json_fixture()` también puede cargar una lista JSON o un objeto que contenga una lista `results`.

## Licencia

Distribuido bajo la licencia MIT. Consulta [LICENSE](LICENSE).
