"""Offline checks of source identity, proxy errors, and diagnostic redaction."""
from contextlib import ExitStack
from email.message import Message
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import ssl
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import requests
from requests.structures import CaseInsensitiveDict

import collection_sources
import credentials
import source_http


class SourceIdentityTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.dotenv = Path(stack.enter_context(tempfile.TemporaryDirectory())) / ".env"
        stack.enter_context(patch.object(credentials, "ENV_FILE", self.dotenv))
        stack.enter_context(patch.dict(os.environ, {}, clear=True))

    def test_default_identity_does_not_include_browser_disguise(self):
        self.assertEqual(source_http.source_headers(), {"User-Agent": "SPECTRA/1.0"})

    def test_dotenv_and_shell_precedence_including_explicit_blank(self):
        setting = source_http.SOURCE_USER_AGENT_ENV
        self.dotenv.write_text(f"export {setting}='SPECTRA/1.0 (approved-profile)'\n", encoding="utf-8")
        self.assertEqual(source_http.source_user_agent(), "SPECTRA/1.0 (approved-profile)")
        os.environ[setting] = "SPECTRA/1.0 (second.profile_2)"
        self.assertEqual(source_http.source_user_agent(), "SPECTRA/1.0 (second.profile_2)")
        os.environ[setting] = ""
        self.assertEqual(source_http.source_user_agent(), "SPECTRA/1.0")

    def test_pinned_transfer_resolves_dotenv_label_and_preserves_proxy_and_ca(self):
        label = "SPECTRA/1.0 (approved)"
        self.dotenv.write_text(f"{source_http.SOURCE_USER_AGENT_ENV}='{label}'\n", encoding="utf-8")
        os.environ.update(HTTPS_PROXY="http://proxy.invalid:8080", REQUESTS_CA_BUNDLE="/fixture/ca.pem")
        pin = {"bytes": 3, "sha256": hashlib.sha256(b"abc").hexdigest()}
        with requests.Session() as session, \
                patch("requests.adapters.HTTPAdapter.send", side_effect=requests.exceptions.ProxyError()) as send, \
                self.assertRaisesRegex(ValueError, "프록시"):
            collection_sources.download_verified(session, "https://www.3gpp.org/ftp/fixture.zip",
                                                  self.dotenv.parent / "fixture.zip", pin)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0].headers["User-Agent"], label)
        self.assertEqual(send.call_args.kwargs["proxies"]["https"], os.environ["HTTPS_PROXY"])
        self.assertEqual(send.call_args.kwargs["verify"], os.environ["REQUESTS_CA_BUNDLE"])

    def test_disallowed_values_are_rejected_without_echoing(self):
        for value in ("curl/7.0", "Mozilla/5.0 (SPECTRA)", "SPECTRA/1.0\r\nX-Secret: fake-private-value",
                      "SPECTRA/1.0 (example/credential)", "SPECTRA/1.0 (" + "a" * 41 + ")"):
            with self.subTest(value=value):
                os.environ[source_http.SOURCE_USER_AGENT_ENV] = value
                with self.assertRaisesRegex(ValueError, source_http.SOURCE_USER_AGENT_ENV) as raised:
                    source_http.source_headers()
                self.assertNotIn(value, str(raised.exception))


class SourceDiagnosticsTests(unittest.TestCase):
    def make_response(self, status, url=None):
        response = requests.Response()
        response.status_code = status
        response.url = url
        response.headers = CaseInsensitiveDict({
            "www-authenticate": "Basic realm=fixture-secret",
            "PROXY-authenticate": "Negotiate fixture-secret",
            "sErVeR": "fixture-secret",
        })
        return response

    def test_http_error_reports_header_presence_only(self):
        for status in (401, 403, 407):
            with self.subTest(status=status):
                response = self.make_response(status)
                self.assertFalse(response)
                detail = source_http.describe_request_failure(requests.HTTPError("fixture-secret", response=response))
                self.assertIn(f"HTTP {status}", detail)
                self.assertIn("WWW-Authenticate 있음, Proxy-Authenticate 있음, Server 있음", detail)
                self.assertNotIn("fixture-secret", detail)
                self.assertEqual("프록시 인증 필요" in detail, status == 407)

    def test_urllib_status_with_optional_headers_is_supported(self):
        headers = Message()
        headers["Server"] = "fixture-secret"
        for expected, actual_headers in ((True, headers), (False, None)):
            with self.subTest(headers=expected):
                error = HTTPError("https://example.test/fixture-secret", 403, "fixture-secret", actual_headers, None)
                detail = source_http.describe_request_failure(error)
                self.assertIn("HTTP 403", detail)
                self.assertIn("WWW-Authenticate 없음, Proxy-Authenticate 없음", detail)
                self.assertEqual("Server 있음" in detail, expected)
                self.assertNotIn("fixture-secret", detail)

    def test_transport_errors_are_distinguished_without_emitting_raw_text(self):
        for error, term in (
            (requests.exceptions.ProxyError(OSError("Tunnel connection failed: 407 fixture-secret")), "CONNECT HTTP 407"),
            (requests.exceptions.ProxyError("fixture-secret"), "프록시 연결 실패"),
            (URLError(OSError("Tunnel connection failed: 407 fixture-secret")), "CONNECT HTTP 407"),
            (requests.exceptions.SSLError("fixture-secret"), "TLS"),
            (URLError(ssl.SSLError("fixture-secret")), "TLS"),
            (requests.exceptions.ReadTimeout("fixture-secret"), "시간 초과"),
            (URLError(TimeoutError("fixture-secret")), "시간 초과"),
        ):
            with self.subTest(error=type(error).__name__, term=term):
                detail = source_http.describe_request_failure(error)
                self.assertIn(term, detail)
                self.assertNotIn("fixture-secret", detail)

    def test_requests_connect_to_loopback_proxy_reports_407_without_headers(self):
        class Challenge(BaseHTTPRequestHandler):
            def do_CONNECT(self):
                self.send_response(407)
                self.send_header("Proxy-Authenticate", "Basic realm=fixture-secret")
                self.end_headers()

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), Challenge) as proxy, requests.Session() as session:
            session.trust_env = False
            worker = Thread(target=proxy.handle_request, daemon=True)
            proxy.timeout = 3
            worker.start()
            try:
                with self.assertRaises(requests.exceptions.ProxyError) as raised:
                    session.get("https://example.invalid/", timeout=3,
                                proxies={"https": f"http://127.0.0.1:{proxy.server_port}"})
            finally:
                worker.join(timeout=4)
        detail = source_http.describe_request_failure(raised.exception)
        self.assertIn("CONNECT HTTP 407", detail)
        self.assertIn("응답 헤더 확인 불가", detail)
        self.assertNotIn("fixture-secret", detail)
        self.assertNotIn("example.invalid", detail)

    @patch.dict(os.environ, SPECTRA_HTTP_USER_AGENT="SPECTRA/1.0 (approved)")
    def test_pinned_download_does_not_retry_auth_challenge_or_publish_partial_file(self):
        url = "https://www.3gpp.org/ftp/fixture.zip"
        pin = {"bytes": 3, "sha256": hashlib.sha256(b"abc").hexdigest()}
        session = Mock()
        session.get.return_value.__enter__ = Mock(return_value=self.make_response(407, url))
        session.get.return_value.__exit__ = Mock(return_value=False)
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "fixture.zip"
            with self.assertRaisesRegex(ValueError, "HTTP 407.*Proxy-Authenticate 있음") as raised:
                collection_sources.download_verified(session, url, dest, pin, attempts=3)
            self.assertNotIn("fixture-secret", str(raised.exception))
            session.get.assert_called_once_with(url, headers={"User-Agent": "SPECTRA/1.0 (approved)"},
                                                timeout=120, stream=True, verify=True, allow_redirects=False)
            self.assertEqual(list(dest.parent.iterdir()), [])
