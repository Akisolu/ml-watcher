# ml-watcher

`ml-watcher` is a modular Python monitor for MercadoLibre publications. It queries a configurable set of searches, applies keyword and price filters, prints a terminal report by default, and optionally sends notifications through channels with persistent retry queues.

The project uses only the Python standard library.

## Branch strategy

- `main` is the public, reusable template. It contains the generic source modules, `config.example.json`, unit tests, and CI.
- Dedicated branches such as `watch/<topic>` contain topic-specific searches, filters, configuration, and scheduled workflows. Search rules should live in those branches rather than being added to the generic template.

### Scheduled workflows and the default branch

GitHub Actions only triggers `schedule` workflows from the repository's **default branch**. A workflow file that exists only on a `watch/<topic>` branch will not run on a schedule unless that branch is the default branch.

For that reason, the scheduled workflow for the Wii U GamePad watch (`watch-wii-u-gamepad`) lives in `main` at `.github/workflows/watch-wii-u-gamepad.yml`. It checks out `watch/wii-u-gamepad` to read `config.watch.json`, runs the watcher with `--no-report`, and commits the updated `watch-state/` back to that branch. This is an intentional exception to the branch strategy, kept in `main` only because of how GitHub schedules workflows. It couples the reusable template to a specific watch and should be avoided when possible.

Guidance for new users:

- Preferred: use one repository per watch and make its `watch/<topic>` branch the default branch, so the scheduled workflow can live in that branch together with its config and state.
- If you keep a shared template repository, isolate scheduled workflows in a dedicated deployment branch/repository, or accept this documented exception and remove it when reusing the template for another watcher.

The example workflow expects these repository secrets: `ML_WATCHER_SMTP_HOST`, `ML_WATCHER_SMTP_PORT`, `ML_WATCHER_SMTP_STARTTLS`, `ML_WATCHER_SMTP_FROM`, `ML_WATCHER_SMTP_TO` (comma-separated), `ML_WATCHER_SMTP_USER`, and `ML_WATCHER_SMTP_PASS`. The watch branch's `config.watch.json` contains only searches, filters, and the state directory; SMTP values are injected at runtime so addresses and credentials never live in git.

The workflow also expects MercadoLibre OAuth secrets: `ML_WATCHER_ML_CLIENT_ID`, `ML_WATCHER_ML_CLIENT_SECRET`, and `ML_WATCHER_ML_REFRESH_TOKEN`. Because MercadoLibre rotates the refresh token on every use, the workflow refreshes it at the start of each run and saves the new value back to `ML_WATCHER_ML_REFRESH_TOKEN` using `gh secret set`; that requires a `ML_WATCHER_GH_PAT` secret holding a token with write access to repository secrets.

## Architecture

```text
src/ml_watcher/
├── __init__.py
├── cli.py        # argparse entry point and CLI options
├── config.py     # SmtpConfig, WatchConfig, JSON and environment loading
├── fetcher.py    # API query, filters, normalization and fallback items
├── notifiers.py  # Notifier protocol, report formatting and EmailNotifier
├── oauth.py      # MercadoLibre OAuth helper (auth-url, exchange, refresh)
├── runner.py     # Retry queue draining, channel deduplication and dispatch
└── storage.py    # Atomic JSON writes and watched/queued item state

tests/
├── test_wacher.py  # Fetcher, filters, runner, queue, 403 and fallback (generic RJ45 fixture)
└── test_oauth.py   # OAuth, bearer token and authorization URL
```

Runtime state is stored under `state_dir`:

- `seen_items.json`: item IDs and the channels that already received or reported them.
- `pending_alerts.json`: failed alerts with `attempts`, `next_retry_at`, `last_error`, subject, and items.

JSON state is written atomically: first to `*.tmp`, then via `Path.replace(...)`, reducing the risk of corrupted state.

## Installation and quick start

No external packages are required. From the repository root, run the module with the source directory on `PYTHONPATH`.

### PowerShell (Windows)

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json
```

The terminal report is enabled by default. To suppress it:

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json --no-report
```

Email notifications are disabled by default. Enable them with either option:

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

The CLI accepts:

- `--config PATH`: configuration JSON path; default: `config.json`.
- `--no-report`: disables the final terminal report.
- `--notify-email`: enables the `email` channel.
- `--channel NAME`: enables a channel explicitly; currently, only `email` is supported.
- `--test-email`: sends a real test email using the configured SMTP settings and exits without querying MercadoLibre or touching state.

### Sending a test email

To verify SMTP delivery locally, make sure `config.json` (or the file passed with `--config`) contains a `smtp` section, then run:

```powershell
$env:PYTHONPATH = "src"
python -m ml_watcher.cli --config config.json --test-email
```

```bash
PYTHONPATH=src python -m ml_watcher.cli --config config.json --test-email
```

The message is sent to every address in `smtp.to` with subject `[ML Watcher] Correo de prueba`. Username and password can be supplied through `ML_WATCHER_SMTP_USER` and `ML_WATCHER_SMTP_PASS` as usual.

From GitHub, trigger the manual **Actions → Test Email → Run workflow** workflow (`.github/workflows/test-email.yml`). It only requires the `ML_WATCHER_SMTP_*` repository secrets, sends to `ML_WATCHER_SMTP_TO`, does not query MercadoLibre, and does not modify `watch-state/`.

## Configuration

Copy `config.example.json` to `config.json` and edit it:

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

Relevant fields:

- `site_id`: MercadoLibre site identifier used in the API URL.
- `queries`: search terms.
- `required_keywords`: terms that must appear in a candidate title; an empty list disables this filter.
- `limit_per_query`: maximum results requested per search.
- `max_price`: maximum inclusive price for candidates; `null` disables the filter.
- `state_dir`: directory for `seen_items.json` and `pending_alerts.json`.
- `notifications.enabled`: channels enabled when `run_watcher` receives no explicit channel list.
- `smtp`: host, port, credentials, sender, recipients, TLS, timeout, retry delay, and maximum attempts.

SMTP username and password can be supplied through optional environment variables. Environment variables take precedence over values in JSON:

```powershell
$env:ML_WATCHER_SMTP_USER = "user@example.com"
$env:ML_WATCHER_SMTP_PASS = "password"
```

```bash
export ML_WATCHER_SMTP_USER='user@example.com'
export ML_WATCHER_SMTP_PASS='password'
```

`max_attempts` is `0` by default, meaning retry until delivery succeeds. A positive value discards an alert after that many attempts.

## MercadoLibre API authentication (OAuth)

MercadoLibre may respond `403 Forbidden` to anonymous searches. The fetcher sends `Authorization: Bearer <token>` when the `ML_WATCHER_ML_ACCESS_TOKEN` environment variable is set (loaded into `WatchConfig.ml_access_token`).

To obtain the initial tokens:

1. Create an application in the MercadoLibre DevCenter for your country (for Venezuela: `https://developers.mercadolibre.com.ve/devcenter/`). Register an HTTPS redirect URI (for example `https://example.com/callback`), enable read scope and offline access, and keep PKCE disabled for this simple flow. Note the APP ID and Secret Key.
2. Generate the authorization URL and open it in a browser:

```bash
PYTHONPATH=src python -m ml_watcher.oauth auth-url \
  --client-id APP_ID \
  --redirect-uri https://example.com/callback
```

3. Log in, authorize the application, and copy the `code` parameter from the redirect URL in the browser's address bar (the page itself may not load).
4. Exchange the code for tokens:

```bash
PYTHONPATH=src python -m ml_watcher.oauth exchange \
  --client-id APP_ID \
  --client-secret SECRET_KEY \
  --code CODE \
  --redirect-uri https://example.com/callback
```

Save the `refresh_token` from the output. Access tokens expire after a few hours (`expires_in`). Refresh tokens are single-use: each refresh returns a new `refresh_token` that replaces the previous one.

```bash
PYTHONPATH=src python -m ml_watcher.oauth refresh \
  --client-id APP_ID \
  --client-secret SECRET_KEY \
  --refresh-token REFRESH_TOKEN
```

Use the resulting `access_token` as `ML_WATCHER_ML_ACCESS_TOKEN` for local runs. The scheduled workflow performs the refresh and secret rotation automatically.

## Notifications and retries

For each active channel, the runner sends only items not yet marked as seen for that channel. A successful delivery marks the item as seen for that channel. If delivery fails, the alert is appended to `pending_alerts.json` and the item remains unseen for that channel.

Pending entries are checked on later runs. They are retried only after `next_retry_at`; a successful retry marks the item as seen and removes the entry from the queue.

When no notification channel is active, the final report is printed when `print_report` is true and each candidate is marked as seen for the synthetic channel `console`.

## Adding a new channel

Implement the `Notifier` protocol from `src/ml_watcher/notifiers.py`:

```python
from typing import Any


class MyNotifier:
    name = "my-channel"
    retry_delay_hours = 6.0
    max_attempts = 0

    def send(self, subject: str, items: list[dict[str, Any]]) -> None:
        ...
```

Register the channel in `build_notifiers()` and expose it as an accepted CLI `--channel` value. The channel name must match `Notifier.name`/the key used by the runner. Failure handling and queue persistence are provided by `runner.py` and `storage.py`; the implementation only needs to raise an exception when delivery fails.

For a complete walkthrough (configuration, environment variables, CLI, secrets, tests and checklist), see [docs/adding-a-notifier.md](docs/adding-a-notifier.md).

## Tests

The test suite uses `unittest` and mocked network behavior; it does not require network access.

```powershell
python -m unittest discover -s tests -v
```

```bash
python -m unittest discover -s tests -v
```

## Known limitations

MercadoLibre's public `GET /sites/{site_id}/search` endpoint can return `403 Forbidden` for anonymous requests or because of access policies. The response may contain:

```json
{
  "message": "forbidden",
  "error": "forbidden",
  "status": 403,
  "cause": []
}
```

When a query fails, `collect_candidates` records the error. An access token is required for reliable access: see "MercadoLibre API authentication (OAuth)". `collect_candidates` does not create or modify `seen_items.json` or `pending_alerts.json` as a side effect of a query failure. If every query fails, it raises `RuntimeError`, unless `fallback_items` are supplied and at least one fallback item matches the configured filters. `collect_candidates(..., fallback_items=[...])` can therefore support offline tests and fixtures. `fetch_from_json_fixture()` can also load a JSON list or an object containing a `results` list.

## License

Released under the MIT License. See [LICENSE](LICENSE).