import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError
from urllib.request import Request

import update_auth as auth
from update_routes import GitHubRedirectHandler

URL = "https://api.github.com/repos/example/example/releases/latest"
TOKEN = "example-test-token-only"


class UpdateAuthTests(unittest.TestCase):
    def request(self, token=TOKEN):
        return Request(URL, headers=auth.update_request_headers(URL, token, {"Range": "bytes=0-10"}))

    def test_rejected_token_retries_once_without_auth(self):
        opener = Mock(side_effect=[HTTPError(URL, 401, "", {}, None), "ok"])
        notify = Mock()
        self.assertEqual(auth.open_update_request(opener, self.request(), timeout=8, on_invalid=notify), "ok")
        notify.assert_called_once()
        first, second = [c.args[0] for c in opener.call_args_list]
        self.assertEqual(first.get_header("Authorization"), "Bearer " + TOKEN)
        self.assertFalse(second.has_header("Authorization"))
        self.assertEqual(second.get_header("Range"), "bytes=0-10")

    def test_no_retry_loop_or_rate_limit_retry(self):
        for token, code, count in [(TOKEN, 401, 2), ("", 401, 1), (TOKEN, 429, 1), (TOKEN, 403, 1)]:
            opener = Mock(side_effect=HTTPError(URL, code, "", {}, None))
            with self.assertRaises(HTTPError):
                auth.open_update_request(opener, self.request(token), timeout=8)
            self.assertEqual(opener.call_count, count)

    def test_no_token_on_cdn_redirect(self):
        url = "https://release-assets.githubusercontent.com/example"
        redirected = GitHubRedirectHandler().redirect_request(self.request(), None, 302, "", {}, url)
        self.assertFalse(redirected.has_header("Authorization"))
        self.assertFalse(auth.update_request_headers(url, TOKEN))

    def test_quota_and_unknown_expiry(self):
        for remaining, valid in [(12, True), (0, False), (None, False), (5001, False)]:
            response = MagicMock()
            response.headers = {}
            response.read.return_value = json.dumps({"resources": {"core": {
                "limit": 5000, "remaining": remaining}}}).encode()
            opener = MagicMock()
            opener.return_value.__enter__.return_value = response
            self.assertEqual(auth.check_update_token(TOKEN, opener=opener).valid, valid)
        self.assertNotIn("长期有效", auth.token_expiry_text(None))

    def test_invalid_token_does_not_validate_anonymously(self):
        opener = Mock(side_effect=HTTPError(URL, 401, "", {}, None))
        self.assertFalse(auth.check_update_token(TOKEN, opener=opener).valid)
        opener.assert_called_once()

    def test_failed_protection_preserves_existing_file(self):
        with tempfile.TemporaryDirectory() as root, patch.object(auth, "_dpapi", side_effect=OSError):
            path = Path(root) / "test.json"
            path.write_bytes(b'{"version":1,"protected_token":"YWJj"}')
            original = path.read_bytes()
            with self.assertRaises(OSError):
                auth.save_update_token(path, TOKEN)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(auth.load_update_token(path), "")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_encrypted_storage_expiry_and_clear(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "test.json"
            auth.save_update_token(path, TOKEN)
            self.assertNotIn(TOKEN, path.read_text())
            self.assertEqual(auth.load_update_token(path), TOKEN)
            auth.save_update_token(path, TOKEN, verified=True, expires_at=datetime(2020, 1, 1, tzinfo=timezone.utc))
            self.assertEqual(auth.load_update_token(path), "")
            auth.save_update_token(path, "")
            self.assertFalse(path.exists())
