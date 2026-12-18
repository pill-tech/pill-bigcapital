# Copyright 2026 Pill Technologies OÜ
# SPDX-License-Identifier: Apache-2.0
"""The command line against a local stand-in for Bigcapital's API."""

from __future__ import annotations

import contextlib
import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from pill_bigcapital import cli

KEY = "bc_test_0123456789"


class _Handler(BaseHTTPRequestHandler):
    routes: dict = {}
    seen: list = []

    def log_message(self, *args):  # quiet
        pass

    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.seen.append({"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": json.loads(body) if body else None})
        if self.headers.get("Authorization") != f"Bearer {KEY}":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"message":"Unauthorized"}')
            return
        route = self.path.split("?")[0]
        if route == "/api/redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/elsewhere")
            self.end_headers()
            return
        status, payload = self.routes.get((self.command, route), (404, {"message": "Not found"}))
        out = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _answer


class CliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        _Handler.seen.clear()
        _Handler.routes = {
            ("GET", "/api/organization/current"): (200, {"id": 1, "organizationId": "org_1", "name": "Acme"}),
            ("GET", "/api/accounts"): (200, [{"id": 1000, "name": "Bank Account", "code": "10001"}]),
            ("GET", "/api/reports/trial-balance-sheet"): (200, {"data": {"accounts": [], "total": {"credit": 0, "debit": 0}}}),
            ("GET", "/api/reports/profit-loss-sheet"): (200, {"data": []}),
            ("GET", "/api/manual-journals/7"): (200, {"id": 7}),
            ("POST", "/api/manual-journals"): (201, {"id": 8, "isPublished": False}),
            ("PATCH", "/api/manual-journals/8/publish"): (200, {"id": 8, "message": "published"}),
            ("POST", "/api/sale-invoices"): (201, {"id": 9}),
            ("POST", "/api/bills"): (201, {"id": 10}),
        }
        self.env = {cli.ENV_URL: self.url, cli.ENV_KEY: KEY}

    def call(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env if env is not None else self.env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(argv))
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def test_whoami_sends_the_key_and_the_organization(self):
        code, out, _ = self.call("whoami", env={**self.env, cli.ENV_ORG: "org_1"})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["name"], "Acme")
        headers = _Handler.seen[0]["headers"]
        self.assertEqual(headers["authorization"], f"Bearer {KEY}")
        self.assertEqual(headers["organization-id"], "org_1")
        self.assertEqual(headers["accept"], "application/json")

    def test_reports_map_their_filters(self):
        code, _, _ = self.call("reports", "trial-balance", "--from", "2026-01-01", "--to", "2026-12-31", "--basis", "accrual", "--no-zero", "--account", "1000", "--account", "1001")
        self.assertEqual(code, 0)
        self.assertEqual(_Handler.seen[0]["path"], "/api/reports/trial-balance-sheet?fromDate=2026-01-01&toDate=2026-12-31&basis=accrual&noneZero=true&accountIds=1000&accountIds=1001")
        self.call("reports", "profit-loss", "--account", "5")
        self.assertTrue(_Handler.seen[1]["path"].endswith("accountsIds=5"))

    def test_bad_dates_and_ids_are_refused_before_any_call(self):
        self.assertEqual(self.call("reports", "balance-sheet", "--from", "2026-13-01")[0], 2)
        self.assertEqual(self.call("reports", "balance-sheet", "--from", "2026-02-01", "--to", "2026-01-01")[0], 2)
        self.assertEqual(self.call("journals", "get", "7/../../x")[0], 2)
        self.assertEqual(_Handler.seen, [])

    def test_a_balanced_journal_is_drafted(self):
        code, out, _ = self.call("journals", "create", "--date", "2026-12-01", "--entry", "1000:250.10:", "--entry", "2000::250.10:rent", "--reference", "MJ-1", "--compact")
        self.assertEqual(code, 0, out)
        body = _Handler.seen[0]["body"]
        self.assertEqual(body["publish"], False)
        self.assertEqual(body["entries"], [{"index": 1, "accountId": 1000, "debit": 250.1, "credit": 0}, {"index": 2, "accountId": 2000, "debit": 0, "credit": 250.1, "note": "rent"}])
        self.assertEqual(body["reference"], "MJ-1")

    def test_an_unbalanced_journal_is_never_sent(self):
        code, _, err = self.call("journals", "create", "--date", "2026-12-01", "--entry", "1000:250:", "--entry", "2000::249.99")
        self.assertEqual(code, 2)
        self.assertIn("does not balance", err)
        code, _, _ = self.call("journals", "create", "--date", "2026-12-01", "--entry", "1000:250:250", "--entry", "2000::0")
        self.assertEqual(code, 2)
        self.assertEqual(_Handler.seen, [])

    def test_dry_run_sends_nothing(self):
        code, out, _ = self.call("journals", "create", "--date", "2026-12-01", "--entry", "1:1:", "--entry", "2::1", "--dry-run", env={})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["method"], "POST")
        self.assertEqual(_Handler.seen, [])

    def test_invoices_and_bills_stay_drafts_unless_asked(self):
        self.assertEqual(self.call("invoices", "create", "--data", '{"customerId": 1}')[0], 0)
        self.assertIs(_Handler.seen[-1]["body"]["delivered"], False)
        self.assertEqual(self.call("invoices", "create", "--data", '{"customerId": 1, "delivered": true}')[0], 2)
        self.assertEqual(self.call("bills", "create", "--data", '{"vendorId": 1}', "--open")[0], 0)
        self.assertIs(_Handler.seen[-1]["body"]["open"], True)
        self.assertEqual(self.call("bills", "create", "--data", "[1]")[0], 2)

    def test_publish_is_a_patch(self):
        self.assertEqual(self.call("journals", "publish", "8")[0], 0)
        self.assertEqual((_Handler.seen[0]["method"], _Handler.seen[0]["path"]), ("PATCH", "/api/manual-journals/8/publish"))

    def test_a_wrong_key_says_so(self):
        code, _, err = self.call("accounts", "list", env={**self.env, cli.ENV_KEY: "bc_wrong"})
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", err)
        self.assertNotIn("bc_wrong", err)

    def test_redirects_are_never_followed(self):
        with mock.patch.dict(cli.LIST_PATHS, {"vendors": "/api/redirect"}):
            code, _, err = self.call("vendors", "list")
        self.assertEqual(code, 1)
        self.assertIn("no redirect is followed", err)
        self.assertEqual(len(_Handler.seen), 1)

    def test_addresses(self):
        self.assertEqual(cli.base_url({cli.ENV_URL: "books.example.com/api/"}), "https://books.example.com")
        self.assertEqual(cli.base_url({cli.ENV_URL: "http://100.101.102.103:3000"}), "http://100.101.102.103:3000")
        self.assertEqual(cli.base_url({cli.ENV_URL: "http://books.tailnet-1234.ts.net"}), "http://books.tailnet-1234.ts.net")
        for bad in ("http://books.example.com", "ftp://x", "https://u:p@x", "https://x/?a=1", ""):
            with self.assertRaises(cli.UsageError, msg=bad):
                cli.base_url({cli.ENV_URL: bad})

    def test_a_json_null_is_printed_and_an_empty_answer_is_not(self):
        _Handler.routes[("GET", "/api/vendors")] = (200, None)
        code, out, _ = self.call("vendors", "list")
        self.assertEqual((code, out.strip()), (0, "null"))

    def test_missing_settings(self):
        self.assertEqual(self.call("whoami", env={cli.ENV_KEY: KEY})[0], 2)
        self.assertEqual(self.call("whoami", env={cli.ENV_URL: self.url})[0], 2)


if __name__ == "__main__":
    unittest.main()
