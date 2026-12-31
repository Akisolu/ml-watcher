"""Helpers para el flujo OAuth 2.0 de MercadoLibre.

La API de búsqueda puede exigir un access token. Este módulo permite construir la
URL de autorización y canjear códigos o refresh tokens por un par
``access_token``/``refresh_token``. El ``refresh_token`` es de un solo uso: cada
renovación devuelve uno nuevo que debe guardarse.
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

TOKEN_URL = "https://api.mercadolibre.com/oauth/token"


def build_authorization_url(
    client_id: str,
    redirect_uri: str,
    *,
    auth_url: str = "https://auth.mercadolibre.com.ve/authorization",
    scope: str = "offline_access read",
    state: str | None = None,
) -> str:
    """Construye la URL de autorización que el usuario debe abrir en el navegador."""
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
    }
    if scope:
        params["scope"] = scope
    if state:
        params["state"] = state
    return f"{auth_url}?{urllib.parse.urlencode(params)}"


def _post_token(payload: dict[str, str]) -> dict[str, Any]:
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(
        TOKEN_URL,
        data=data,
        method="POST",
        headers={
            "User-Agent": "ml-watcher/1.0",
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Token request failed ({exc.code}): {detail}") from exc


def exchange_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    *,
    code_verifier: str | None = None,
) -> dict[str, Any]:
    """Canjea un authorization ``code`` por access_token y refresh_token."""
    payload = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "client_secret": client_secret,
        "code": code,
        "redirect_uri": redirect_uri,
    }
    if code_verifier:
        payload["code_verifier"] = code_verifier
    return _post_token(payload)


def refresh_access_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
) -> dict[str, Any]:
    """Renueva el access token; devuelve también un refresh_token nuevo."""
    return _post_token(
        {
            "grant_type": "refresh_token",
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
        }
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OAuth 2.0 helper para MercadoLibre.")
    sub = parser.add_subparsers(dest="command", required=True)

    auth = sub.add_parser("auth-url", help="Imprime la URL de autorización.")
    auth.add_argument("--client-id", required=True)
    auth.add_argument("--redirect-uri", required=True)
    auth.add_argument(
        "--auth-url",
        default="https://auth.mercadolibre.com.ve/authorization",
        help="Endpoint de autorización del país (por defecto Venezuela).",
    )
    auth.add_argument("--scope", default="offline_access read")
    auth.add_argument("--state")

    exchange = sub.add_parser("exchange", help="Canjea un código de autorización.")
    exchange.add_argument("--client-id", required=True)
    exchange.add_argument("--client-secret", required=True)
    exchange.add_argument("--code", required=True)
    exchange.add_argument("--redirect-uri", required=True)
    exchange.add_argument("--code-verifier")

    refresh = sub.add_parser("refresh", help="Renueva el access token.")
    refresh.add_argument("--client-id", required=True)
    refresh.add_argument("--client-secret", required=True)
    refresh.add_argument("--refresh-token", required=True)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = _build_parser().parse_args(argv)
    if args.command == "auth-url":
        print(
            build_authorization_url(
                args.client_id,
                args.redirect_uri,
                auth_url=args.auth_url,
                scope=args.scope,
                state=args.state,
            )
        )
        return
    if args.command == "exchange":
        tokens = exchange_code(
            args.client_id,
            args.client_secret,
            args.code,
            args.redirect_uri,
            code_verifier=args.code_verifier,
        )
    else:
        tokens = refresh_access_token(
            args.client_id,
            args.client_secret,
            args.refresh_token,
        )
    print(json.dumps(tokens, indent=2))


if __name__ == "__main__":
    main()
