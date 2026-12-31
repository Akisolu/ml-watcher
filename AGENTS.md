# AGENTS.md

Guía para usar, mantener y extender `ml-watcher`. Está pensada tanto para personas que solo quieren ejecutar el monitor como para quienes van a modificar el código (incluidos agentes de IA).

## Qué es el proyecto

`ml-watcher` es un monitor de publicaciones de MercadoLibre escrito solo con la biblioteca estándar de Python (sin dependencias externas). Consulta búsquedas configurables, filtra por palabras clave y precio, imprime un reporte en terminal y opcionalmente envía alertas por correo con cola de reintentos persistente.

- Python 3.10+ (el workflow usa Python 3.14).
- Paquete en `src/ml_watcher/`; pruebas en `tests/`.
- Estado y configuración local nunca se versionan en `main`.

## Mapa del repositorio

```text
src/ml_watcher/
├── cli.py        # Entrada argparse y flags (--config, --no-report, --notify-email, --channel)
├── config.py     # SmtpConfig, WatchConfig, carga de JSON y variables de entorno
├── fetcher.py    # GET a la API de ML, filtros, normalización y fallback_items
├── notifiers.py  # Protocolo Notifier, formato de reporte y EmailNotifier
├── oauth.py      # Helper OAuth de MercadoLibre (auth-url, exchange, refresh)
├── runner.py     # Drenado de cola, deduplicación por canal y despacho
└── storage.py    # Escritura atómica de JSON y estado de vistos/cola

tests/
├── test_wacher.py  # Fetcher, filtros, runner, cola, 403 y fallback (fixture genérica RJ45)
└── test_oauth.py   # OAuth, bearer token y URL de autorización

config.example.json  # Plantilla genérica
config.watch.json    # Configuración del watch (solo rama watch/wii-u-gamepad)
docs/
└── adding-a-notifier.md  # Guía completa para agregar un canal de notificación
.github/workflows/   # CI, workflow programado del watch y Test Email manual
README.md / README.es.md
```

Ramas:

- `main`: plantilla pública y reutilizable. Código genérico, tests con ejemplo genérico (`conectores rj45`), CI y documentación. No debe contener búsquedas de un tema concreto.
- `watch/<tema>` (por ejemplo `watch/wii-u-gamepad`): configuración del watch (`config.watch.json`) y estado (`watch-state/`). Los commits rutinarios del workflow actualizan esa rama.

Excepción conocida: GitHub Actions solo dispara `schedule` desde la rama por defecto, por eso `.github/workflows/watch-wii-u-gamepad.yml` vive en `main` y hace checkout de `watch/wii-u-gamepad`. Al reutilizar la plantilla, elimina o adapta ese workflow. Lo ideal para un watch nuevo es un repositorio propio con su rama `watch/<tema>` como rama por defecto.

## Para usar el monitor

### 1. Configurar

Copia `config.example.json` a `config.json` (ignorado por git) y edita:

- `site_id`: sitio de MercadoLibre, por ejemplo `MLV`.
- `queries`: términos de búsqueda.
- `required_keywords`: palabras que deben aparecer en el título; `[]` desactiva el filtro.
- `limit_per_query`: máximo de resultados por búsqueda.
- `max_price`: precio máximo inclusivo; `null` desactiva el filtro.
- `state_dir`: carpeta de `seen_items.json` y `pending_alerts.json`.
- `notifications.enabled`: canales activos por defecto (`[]` o `["email"]`).
- `smtp`: host, puerto, remitente, destinatarios, TLS, timeout, demora de reintento y máximo de intentos (`0` = reintentar siempre).

Las credenciales SMTP se pueden pasar por entorno y tienen prioridad sobre el JSON:

```powershell
$env:ML_WATCHER_SMTP_USER = "user@example.com"
$env:ML_WATCHER_SMTP_PASS = "app-password"
```

```bash
export ML_WATCHER_SMTP_USER='user@example.com'
export ML_WATCHER_SMTP_PASS='app-password'
```

### 2. Ejecutar

PowerShell:

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json                # reporte en consola
python -m ml_watcher.cli --config config.json --no-report    # sin salida de reporte
python -m ml_watcher.cli --config config.json --notify-email # activa canal email
python -m ml_watcher.cli --config config.json --channel email
python -m ml_watcher.cli --config config.json --test-email    # envía correo real de prueba
```

Bash/Linux:

```bash
PYTHONPATH=src python -m ml_watcher.cli --config config.json
PYTHONPATH=src python -m ml_watcher.cli --config config.json --no-report
PYTHONPATH=src python -m ml_watcher.cli --config config.json --notify-email
```

### 3. Autenticación de MercadoLibre (OAuth)

La API de búsqueda puede responder `403 Forbidden` a peticiones anónimas. El fetcher envía `Authorization: Bearer <token>` cuando existe `ML_WATCHER_ML_ACCESS_TOKEN`. Para obtener los tokens iniciales:

```bash
PYTHONPATH=src python -m ml_watcher.oauth auth-url \
  --client-id APP_ID --redirect-uri https://example.com/callback

PYTHONPATH=src python -m ml_watcher.oauth exchange \
  --client-id APP_ID --client-secret SECRET_KEY \
  --code CODE --redirect-uri https://example.com/callback

PYTHONPATH=src python -m ml_watcher.oauth refresh \
  --client-id APP_ID --client-secret SECRET_KEY \
  --refresh-token REFRESH_TOKEN
```

Los `refresh_token` son de un solo uso: cada renovación devuelve uno nuevo. El workflow programado renueva el token al inicio de cada corrida y guarda el nuevo `refresh_token` en el secret `ML_WATCHER_ML_REFRESH_TOKEN` mediante `gh secret set`, usando `ML_WATCHER_GH_PAT` (PAT con permiso **Secrets: Read and write** sobre el repo).

Secrets esperados por el workflow:

- SMTP: `ML_WATCHER_SMTP_HOST`, `ML_WATCHER_SMTP_PORT`, `ML_WATCHER_SMTP_STARTTLS`, `ML_WATCHER_SMTP_FROM`, `ML_WATCHER_SMTP_TO` (separados por coma), `ML_WATCHER_SMTP_USER`, `ML_WATCHER_SMTP_PASS`.
- MercadoLibre: `ML_WATCHER_ML_CLIENT_ID`, `ML_WATCHER_ML_CLIENT_SECRET`, `ML_WATCHER_ML_REFRESH_TOKEN`.
- Rotación: `ML_WATCHER_GH_PAT`.

El permiso `Settings → Actions → General → Workflow permissions` debe permitir **Read and write** para que el workflow haga commit/push de `watch-state/` a la rama watch.

### 4. Probar

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

Las pruebas simulan la red con `unittest.mock`; no necesitan acceso a internet ni credenciales.

### 5. Probar el envío real de correo

- Local: `python -m ml_watcher.cli --config config.json --test-email` envía un correo real a `smtp.to` y termina sin consultar MercadoLibre ni tocar estado.
- GitHub: **Actions → Test Email → Run workflow** (`.github/workflows/test-email.yml`, solo `workflow_dispatch`) valida los secrets `ML_WATCHER_SMTP_HOST`, `ML_WATCHER_SMTP_FROM` y `ML_WATCHER_SMTP_TO`, renderiza `config.json` desde `config.example.json`, usa `ML_WATCHER_SMTP_USER`/`ML_WATCHER_SMTP_PASS` y envía el correo de prueba a `ML_WATCHER_SMTP_TO`.

## Para editar el código (personas y agentes)

### Reglas del proyecto

- **Solo biblioteca estándar.** No agregues dependencias externas ni archivos de requisitos.
- **Python moderno pero compatible:** `from __future__ import annotations`, type hints, `dataclasses`, `pathlib`; evita sintaxis que rompa Python 3.10.
- **Configuración:** agrega campos nuevos a `WatchConfig`/`SmtpConfig` con valor por defecto y documenta el campo en `config.example.json`, `README.md` y `README.es.md`. Las credenciales se leen de variables de entorno y sobrescriben el JSON.
- **Fetcher:** `fetch_mercadolibre_api(site_id, query, limit, *, access_token=None)` debe seguir enviando `Authorization: Bearer` solo si hay token. `collect_candidates` registra errores por consulta, aplica `fallback_items` si todas fallan y lanza `RuntimeError` si no hay coincidencias de respaldo. Un fallo de consulta **no** debe crear ni modificar `seen_items.json` ni `pending_alerts.json`.
- **Estado:** toda escritura JSON pasa por `storage.py` (temporal + `Path.replace`) para mantener atomicidad. No escribas estado directamente desde el fetcher o los notifiers.
- **Notifiers:** implementa el protocolo `Notifier` (`name`, `retry_delay_hours`, `max_attempts`, `send(subject, items)`), regístralo en `build_notifiers()` y expón el nombre en `--channel`. Lanza excepción si falla la entrega; el runner y `storage.py` manejan reintentos y deduplicación. `send_test_email(cfg)` y `--test-email` deben enviar un correo real sin consultar MercadoLibre ni modificar estado. Al crear un canal nuevo, sigue [docs/adding-a-notifier.md](docs/adding-a-notifier.md).
- **Pruebas:** usa `unittest`, sin red real. En `main` los fixtures deben ser genéricos (por ejemplo RJ45), nunca específicos de Wii U ni de un watch concreto. Agrega pruebas para cada cambio de comportamiento y ejecuta la suite completa antes de commitear.
- **Secretos:** nunca escribas correos, contraseñas, tokens, PATs ni `config.json` en el repo. No imprimas tokens en logs; en GitHub Actions usa `::add-mask::`.
- **Workflows:** cualquier secret nuevo debe pasarse por `env:` desde `${{ secrets.* }}` y documentarse en ambos READMEs. Si agregas un workflow programado, recuerda que `schedule` solo corre desde la rama por defecto.
- **Documentación:** mantén `README.md` y `README.es.md` sincronizados; actualiza esta guía si cambian comandos, arquitectura o convenciones.
- **Commits:** formato `tipo(scope): descripción` en inglés (por ejemplo `fix(fetcher): handle 403 response`), en commits atómicos. Sin `Co-Authored-By` ni atribución a herramientas de IA.

### Checklist antes de cerrar un cambio

1. `python -m unittest discover -s tests -v` (con `PYTHONPATH=src`) pasa completo.
2. No hay secretos, `config.json`, `watch-state/` ni archivos temporales en `git status`.
3. Los cambios de un tema concreto van en su rama `watch/<tema>`, no en `main` (salvo la excepción documentada del workflow programado).
4. `README.md`, `README.es.md` y `AGENTS.md` reflejan el cambio.
5. Los workflows programado y `test-email.yml` siguen siendo válidos si tocaste `config.py`, `fetcher.py`, `notifiers.py`, `oauth.py`, `cli.py` o los propios YAML.

## Limitaciones conocidas

- La API de búsqueda puede devolver `403` sin token OAuth; el scraping de la web de MercadoLibre no es viable (bloqueo anti-bot).
- GitHub solo ejecuta `schedule` desde la rama por defecto.
- La primera corrida con estado vacío envía todos los ítems que coincidan con los filtros.
- El reporte en consola está desactivado en el workflow (`--no-report`) por privacidad; la notificación depende de SMTP.
