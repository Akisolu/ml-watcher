from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from ml_watcher.fetcher import fetch_mercadolibre_api
from ml_watcher.oauth import build_authorization_url, refresh_access_token


class _Resp:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> "_Resp":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


class OAuthTests(unittest.TestCase):
    def test_build_authorization_url_includes_params(self) -> None:
        url = build_authorization_url("APP", "https://example.com/cb", state="xyz")
        self.assertIn("response_type=code", url)
        self.assertIn("client_id=APP", url)
        self.assertIn("redirect_uri=https%3A%2F%2Fexample.com%2Fcb", url)
        self.assertIn("scope=offline_access+read", url)
        self.assertIn("state=xyz", url)

    def test_refresh_access_token_posts_form_and_returns_json(self) -> None:
        resp = _Resp({"access_token": "A", "refresh_token": "R"})
        with patch("ml_watcher.oauth.urllib.request.urlopen", return_value=resp) as mock:
            tokens = refresh_access_token("id", "sec", "ref")
        self.assertEqual(tokens["refresh_token"], "R")
        req = mock.call_args.args[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.full_url, "https://api.mercadolibre.com/oauth/token")
        self.assertIn(b"grant_type=refresh_token", req.data)

    def test_fetch_mercadolibre_api_sends_bearer_token(self) -> None:
        resp = _Resp({"results": [{"id": "1"}]})
        with patch("ml_watcher.fetcher.urllib.request.urlopen", return_value=resp) as mock:
            items = fetch_mercadolibre_api("MLV", "q", 1, access_token="TOKEN")
        self.assertEqual(items, [{"id": "1"}])
        req = mock.call_args.args[0]
        self.assertEqual(req.get_header("Authorization"), "Bearer TOKEN")


if __name__ == "__main__":
    unittest.main()
