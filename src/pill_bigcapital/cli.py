# Copyright 2026 Pill Technologies OÜ
# SPDX-License-Identifier: Apache-2.0
"""Read, and on request draft, the books of a self-hosted Bigcapital.

The program talks to Bigcapital's documented REST API only, with an API key
(``Authorization: Bearer bc_...``) and an optional organization id. It never
deletes, edits, voids or reopens anything: the only writes are drafting a
manual journal, an invoice or a bill, and publishing a manual journal by id.

Settings come from the environment:

- ``BIGCAPITAL_URL``: the address you open Bigcapital at
  (``https://books.example.com``). Plain ``http`` is accepted only for this
  machine or a Tailscale address.
- ``BIGCAPITAL_API_KEY``: an API key made in Bigcapital (``bc_...``).
- ``BIGCAPITAL_ORGANIZATION_ID``: optional, the organization to work in.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import ipaddress
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Sequence

from . import __version__

ENV_URL = "BIGCAPITAL_URL"
ENV_KEY = "BIGCAPITAL_API_KEY"
ENV_ORG = "BIGCAPITAL_ORGANIZATION_ID"
TIMEOUT_S = 60
MAX_RESPONSE_BYTES = 64 * 1024 * 1024
TAILSCALE_NET = ipaddress.ip_network("100.64.0.0/10")
TAILSCALE_NET6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")

EXIT_API = 1
EXIT_USAGE = 2


EMPTY = object()  # an answer with no body


class UsageError(Exception):
    """A call that cannot be made as given (exit 2)."""


class ApiError(Exception):
    """Bigcapital or the network said no (exit 1)."""


# --------------------------------------------------------------------- settings


def _plain_http_ok(host: str) -> bool:
    if host.lower() == "localhost" or host.lower().endswith(".ts.net"):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return ip.is_loopback or ip in TAILSCALE_NET or ip in TAILSCALE_NET6


def base_url(environ: dict[str, str] | None = None) -> str:
    """The Bigcapital address from ``BIGCAPITAL_URL``, without ``/api`` or a trailing slash."""
    env = os.environ if environ is None else environ
    raw = (env.get(ENV_URL) or "").strip()
    if not raw:
        raise UsageError(f"{ENV_URL} is not set: the address you open Bigcapital at, such as https://books.example.com")
    if "://" not in raw:
        raw = "https://" + raw
    parts = urllib.parse.urlsplit(raw)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise UsageError(f"{ENV_URL} is not an http(s) address")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise UsageError(f"{ENV_URL} holds a user, a query or a fragment: give the bare address")
    if parts.scheme == "http" and not _plain_http_ok(parts.hostname):
        raise UsageError(f"{ENV_URL} is plain http to {parts.hostname}: use https (plain http is only for this machine or a Tailscale address)")
    path = parts.path.rstrip("/")
    if path.endswith("/api"):
        path = path[: -len("/api")]
    return f"{parts.scheme}://{parts.netloc}{path}"


def _api_key(environ: dict[str, str] | None = None) -> str:
    env = os.environ if environ is None else environ
    key = (env.get(ENV_KEY) or "").strip()
    if not key:
        raise UsageError(f"{ENV_KEY} is not set: make an API key in Bigcapital (Preferences, API keys)")
    if any(c.isspace() or ord(c) < 0x20 for c in key):
        raise UsageError(f"{ENV_KEY} holds a space or a control character")
    return key


# --------------------------------------------------------------------- HTTP


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: the API key would go along to wherever it points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        raise ApiError(f"Bigcapital answered {code} and sent us to {newurl}: check {ENV_URL} (no redirect is followed)")


def _number(value: Decimal) -> int | float:
    return int(value) if value == value.to_integral_value() else float(value)


def request(method: str, path: str, query: Sequence[tuple[str, str]] = (), body: Any = None, environ: dict[str, str] | None = None) -> Any:
    """One call to the API; the parsed JSON it answers (EMPTY for an answer with no body)."""
    url = base_url(environ) + path
    if query:
        url += "?" + urllib.parse.urlencode(list(query))
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {_api_key(environ)}",
        "User-Agent": f"pill-bigcapital/{__version__}",
    }
    env = os.environ if environ is None else environ
    org = (env.get(ENV_ORG) or "").strip()
    if org:
        headers["organization-id"] = org
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as err:
        detail = _error_detail(err.read(64 * 1024))
        hint = {401: " (the API key is missing or was not accepted)", 403: " (the API key is not allowed this)", 429: " (Bigcapital's rate limit: wait a moment)"}.get(err.code, "")
        raise ApiError(f"{method} {path}: HTTP {err.code}{hint}{': ' + detail if detail else ''}") from None
    except urllib.error.URLError as err:
        raise ApiError(f"could not reach {base_url(environ)}: {err.reason}") from None
    except TimeoutError:
        raise ApiError(f"{method} {path}: no answer within {TIMEOUT_S} s") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ApiError(f"{method} {path}: the answer is over {MAX_RESPONSE_BYTES // (1024 * 1024)} MiB")
    if not raw.strip():
        return EMPTY
    try:
        return json.loads(raw)
    except ValueError:
        raise ApiError(f"{method} {path}: the answer is not JSON (is {ENV_URL} Bigcapital's address?)") from None


def _error_detail(raw: bytes) -> str:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return raw.decode("utf-8", "replace").strip()[:500]
    if isinstance(parsed, dict):
        for key in ("message", "error", "errors"):
            if key in parsed:
                value = parsed[key]
                return value if isinstance(value, str) else json.dumps(value)[:500]
    return json.dumps(parsed)[:500]


# --------------------------------------------------------------------- arguments


def _date(text: str) -> str:
    try:
        return _dt.date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a date (YYYY-MM-DD)") from None


def _positive_int(text: str) -> int:
    try:
        value = int(text, 10)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not 1 or more")
    return value


def _id(text: str) -> str:
    if not text.isdigit() or len(text) > 18:
        raise argparse.ArgumentTypeError(f"{text!r} is not an id (digits only)")
    return text


def _amount(text: str) -> Decimal:
    text = text.strip()
    if text == "":
        return Decimal(0)
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise UsageError(f"{text!r} is not an amount") from None
    if not value.is_finite() or value < 0:
        raise UsageError(f"{text!r} is not an amount of 0 or more")
    return value


def parse_entry(text: str) -> dict[str, Any]:
    """``ACCOUNT_ID:DEBIT:CREDIT[:NOTE]``, one side left empty or 0."""
    parts = text.split(":", 3)
    if len(parts) < 3:
        raise UsageError(f"--entry {text!r}: write ACCOUNT_ID:DEBIT:CREDIT[:NOTE], such as 1000:250.00: or 2000::250.00")
    account, debit, credit = parts[0].strip(), _amount(parts[1]), _amount(parts[2])
    if not account.isdigit():
        raise UsageError(f"--entry {text!r}: the account id is digits only")
    if (debit > 0) == (credit > 0):
        raise UsageError(f"--entry {text!r}: give a debit or a credit, not both and not neither")
    entry: dict[str, Any] = {"accountId": int(account), "debit": debit, "credit": credit}
    if len(parts) == 4 and parts[3].strip():
        entry["note"] = parts[3].strip()
    return entry


def build_journal(args: argparse.Namespace) -> dict[str, Any]:
    entries = [parse_entry(text) for text in args.entry or []]
    if len(entries) < 2:
        raise UsageError("a manual journal needs at least two --entry lines")
    debits = sum((e["debit"] for e in entries), Decimal(0))
    credits = sum((e["credit"] for e in entries), Decimal(0))
    if debits != credits:
        raise UsageError(f"the journal does not balance: debits {debits} and credits {credits}. Fix the lines; nothing is ever balanced for you")
    body: dict[str, Any] = {"date": args.date, "publish": bool(args.publish), "entries": []}
    for index, entry in enumerate(entries, start=1):
        line = {"index": index, "accountId": entry["accountId"], "debit": _number(entry["debit"]), "credit": _number(entry["credit"])}
        if "note" in entry:
            line["note"] = entry["note"]
        body["entries"].append(line)
    for flag, key in (("reference", "reference"), ("description", "description"), ("journal_number", "journalNumber"), ("currency", "currencyCode")):
        value = getattr(args, flag)
        if value:
            body[key] = value
    if args.exchange_rate is not None:
        body["exchangeRate"] = _number(_amount(args.exchange_rate))
    return body


def _json_object(text: str, what: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError as err:
        raise UsageError(f"--data is not JSON: {err}") from None
    if not isinstance(value, dict):
        raise UsageError(f"--data is a JSON object: the {what}'s fields")
    return value


def build_draft(args: argparse.Namespace, what: str, switch: str, flag: str) -> dict[str, Any]:
    body = _json_object(args.data, what)
    wanted = bool(getattr(args, flag.lstrip("-").replace("-", "_")))
    if body.get(switch) is True and not wanted:
        raise UsageError(f"--data sets {switch}: true; pass {flag} to do that, after the member has said yes")
    body[switch] = wanted
    return body


# --------------------------------------------------------------------- commands

LIST_PATHS = {
    "accounts": "/api/accounts",
    "journals": "/api/manual-journals",
    "invoices": "/api/sale-invoices",
    "bills": "/api/bills",
    "customers": "/api/customers",
    "vendors": "/api/vendors",
}

REPORTS = {
    # name: (path, the query name Bigcapital gives the account filter)
    "trial-balance": ("/api/reports/trial-balance-sheet", "accountIds"),
    "balance-sheet": ("/api/reports/balance-sheet", "accountIds"),
    "profit-loss": ("/api/reports/profit-loss-sheet", "accountsIds"),
    "general-ledger": ("/api/reports/general-ledger", "accountsIds"),
    "journal": ("/api/reports/journal", None),
}


def _report_query(args: argparse.Namespace, accounts_key: str | None) -> list[tuple[str, str]]:
    query: list[tuple[str, str]] = []
    if args.from_date:
        query.append(("fromDate", args.from_date))
    if args.to_date:
        query.append(("toDate", args.to_date))
    if args.basis:
        query.append(("basis", args.basis))
    if args.no_zero:
        query.append(("noneZero", "true"))
    if args.account:
        if accounts_key is None:
            raise UsageError("this report takes no --account")
        query.extend((accounts_key, account) for account in args.account)
    if args.from_date and args.to_date and args.from_date > args.to_date:
        raise UsageError("--from is after --to")
    return query


def run(args: argparse.Namespace) -> Any:
    group, action = args.group, getattr(args, "action", None)
    if group == "whoami":
        return request("GET", "/api/organization/current")
    if group == "reports":
        path, accounts_key = REPORTS[action]
        return request("GET", path, _report_query(args, accounts_key))
    base = LIST_PATHS[group]
    if action == "list":
        query: list[tuple[str, str]] = []
        if getattr(args, "inactive", False):
            query.append(("onlyInactive", "true"))
        if getattr(args, "page", None):
            query.append(("page", str(args.page)))
        if getattr(args, "page_size", None):
            query.append(("pageSize", str(args.page_size)))
        return request("GET", base, query)
    if action == "get":
        return request("GET", f"{base}/{args.id}")
    if action == "publish":
        return _write(args, "PATCH", f"{base}/{args.id}/publish", None)
    if action == "create":
        if group == "journals":
            body = build_journal(args)
        elif group == "invoices":
            body = build_draft(args, "invoice", "delivered", "--deliver")
        else:
            body = build_draft(args, "bill", "open", "--open")
        return _write(args, "POST", base, body)
    raise UsageError(f"unknown command {group} {action}")


def _write(args: argparse.Namespace, method: str, path: str, body: Any) -> Any:
    if args.dry_run:
        return {"dry_run": True, "method": method, "path": path, "body": body}
    return request(method, path, body=body)


def _parser() -> argparse.ArgumentParser:
    out = argparse.ArgumentParser(add_help=False)
    out.add_argument("--compact", action="store_true", help="print JSON on one line")
    parser = argparse.ArgumentParser(
        prog="bigcapital",
        description="Read, and on request draft, the books of a self-hosted Bigcapital over its REST API.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"bigcapital (pill-bigcapital) {__version__}")
    groups = parser.add_subparsers(dest="group", required=True, metavar="COMMAND")

    groups.add_parser("whoami", parents=[out], help="the organization the API key reaches (checks the connection)", allow_abbrev=False)

    reports = groups.add_parser("reports", help="financial statements", allow_abbrev=False).add_subparsers(dest="action", required=True, metavar="REPORT")
    for name, title in (("trial-balance", "trial balance"), ("balance-sheet", "balance sheet"), ("profit-loss", "profit and loss"), ("general-ledger", "general ledger"), ("journal", "journal of every transaction")):
        sub = reports.add_parser(name, parents=[out], help=title, allow_abbrev=False)
        sub.add_argument("--from", dest="from_date", type=_date, help="first day, YYYY-MM-DD")
        sub.add_argument("--to", dest="to_date", type=_date, help="last day, YYYY-MM-DD")
        sub.add_argument("--basis", choices=("accrual", "cash"))
        sub.add_argument("--no-zero", action="store_true", help="leave out accounts at zero")
        sub.add_argument("--account", action="append", type=_id, metavar="ID", help="only this account (repeat for more)")

    for group, noun in (("accounts", "account"), ("journals", "manual journal"), ("invoices", "sale invoice"), ("bills", "bill"), ("customers", "customer"), ("vendors", "vendor")):
        actions = groups.add_parser(group, help=f"{noun}s", allow_abbrev=False).add_subparsers(dest="action", required=True, metavar="ACTION")
        listing = actions.add_parser("list", parents=[out], help=f"list {noun}s", allow_abbrev=False)
        if group == "accounts":
            listing.add_argument("--inactive", action="store_true", help="only inactive accounts")
        else:
            listing.add_argument("--page", type=_positive_int)
            listing.add_argument("--page-size", type=_positive_int)
        actions.add_parser("get", parents=[out], help=f"one {noun}", allow_abbrev=False).add_argument("id", type=_id)
        if group == "journals":
            create = actions.add_parser("create", parents=[out], help="draft a manual journal (published only with --publish)", allow_abbrev=False)
            create.add_argument("--date", type=_date, required=True)
            create.add_argument("--entry", action="append", metavar="ACCOUNT_ID:DEBIT:CREDIT[:NOTE]", help="one line; repeat for each (debits must equal credits)")
            create.add_argument("--reference")
            create.add_argument("--description")
            create.add_argument("--journal-number")
            create.add_argument("--currency", metavar="CODE")
            create.add_argument("--exchange-rate", metavar="RATE")
            create.add_argument("--publish", action="store_true", help="post it to the books now instead of saving a draft")
            create.add_argument("--dry-run", action="store_true", help="print the request and send nothing")
            publish = actions.add_parser("publish", parents=[out], help="post a draft manual journal to the books", allow_abbrev=False)
            publish.add_argument("id", type=_id)
            publish.add_argument("--dry-run", action="store_true", help="print the request and send nothing")
        if group in ("invoices", "bills"):
            create = actions.add_parser("create", parents=[out], help=f"draft a {noun}", allow_abbrev=False)
            create.add_argument("--data", required=True, metavar="JSON", help=f"the {noun}'s fields as Bigcapital's API names them")
            create.add_argument("--deliver" if group == "invoices" else "--open", action="store_true", help="mark it delivered" if group == "invoices" else "open it (it then counts as payable)")
            create.add_argument("--dry-run", action="store_true", help="print the request and send nothing")
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        result = run(args)
    except UsageError as err:
        print(f"bigcapital: {err}", file=sys.stderr)
        return EXIT_USAGE
    except ApiError as err:
        print(f"bigcapital: {err}", file=sys.stderr)
        return EXIT_API
    if result is not EMPTY:
        if getattr(args, "compact", False):
            print(json.dumps(result, ensure_ascii=False, separators=(",", ":"), default=str))
        else:
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
