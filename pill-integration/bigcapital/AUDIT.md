# Bigcapital: audit

Audited 2026-12-18. The client's tests, its wheel build and install, and every command below ran in a clean cloud sandbox. They ran against a stand-in Bigcapital that serves the response examples of Bigcapital's own published API reference (https://docs.bigcapital.app/api-reference), checks the API key and organization header, and logs each request.

| | |
|---|---|
| Upstream | https://github.com/pill-tech/pill-bigcapital |
| License | `Apache-2.0` |
| Program | `bigcapital` (open_source_cli, runtime `cli`) |
| Pin | `uv` `pill-bigcapital` at exactly `0.1.0`, `no_auto_update: true`, wheels only (`--no-build`) |
| Auth | `api_key_guided`: the address and an optional organization id as fields, the API key as a secret |
| Category | `business_finance` / `accounting_finance` |
| Access | Read-only (reads) and Standard (drafts) |

## Why a client of its own

Bigcapital is open-source accounting software you run yourself. It is licensed AGPL-3.0, and so is the one existing third-party MCP server for it, which bundles Bigcapital's SDK. No permissively licensed client was on npm, PyPI or a release page.

`pill-bigcapital` is a small client written for this integration:

- It holds no Bigcapital code. It sends HTTP requests to the REST API your own instance serves, as documented in Bigcapital's API reference.
- It depends on nothing outside Python's standard library: the wheel's metadata has no `Requires-Dist`.
- It is Apache-2.0 licensed, and its source is public.

## Commands

| Level | Commands | Request |
|---|---|---|
| Read-only | `whoami` | `GET /api/organization/current` (the connection test) |
| Read-only | `accounts list`, `accounts get ID` | `GET /api/accounts[/{id}]` |
| Read-only | `reports trial-balance`, `balance-sheet`, `profit-loss`, `general-ledger`, `journal` with `--from`, `--to`, `--basis`, `--no-zero`, `--account` | `GET /api/reports/trial-balance-sheet`, `/balance-sheet`, `/profit-loss-sheet`, `/general-ledger`, `/journal` |
| Read-only | `journals`, `invoices`, `bills`, `customers`, `vendors`: `list` (`--page`, `--page-size`) and `get ID` | `GET /api/manual-journals`, `/sale-invoices`, `/bills`, `/customers`, `/vendors` |
| Standard | `journals create --date D --entry ACCOUNT_ID:DEBIT:CREDIT[:NOTE] ...` | `POST /api/manual-journals` with `publish: false` unless `--publish` |
| Standard | `journals publish ID` | `PATCH /api/manual-journals/{id}/publish` |
| Standard | `invoices create --data JSON`, `bills create --data JSON` | `POST /api/sale-invoices` (`delivered: false` unless `--deliver`), `POST /api/bills` (`open: false` unless `--open`) |

Each level is enforced by `runtime.tier_subcommands`: a read-only grant runs only the read commands. Every write has `--dry-run`, which prints the request and sends nothing. The client has no delete, edit, void, reopen or close command, so none can be granted.

A manual journal is checked before it is sent. It needs at least two lines, each with a debit or a credit but not both, and debits equal to credits in exact decimals. An unbalanced journal is refused with exit 2, and nothing is ever balanced for the caller.

## Connection

- `BIGCAPITAL_URL` is the address the member opens Bigcapital at. A trailing `/api` is dropped.
- Plain `http` is accepted only for loopback, Tailscale's 100.64.0.0/10 and fd7a:115c:a1e0::/48 ranges, and `.ts.net` names, which WireGuard already encrypts. Anywhere else the client refuses it before sending anything.
- The key goes in `Authorization: Bearer`, and the optional `BIGCAPITAL_ORGANIZATION_ID` in the `organization-id` header, as Bigcapital's API reference describes.
- Redirects are never followed, so the key is only ever sent to `BIGCAPITAL_URL`.
- Error messages never repeat the key.
- An answer is capped at 64 MiB, and each request times out after 60 s.

## What it was checked against

The stand-in served 22 pages of Bigcapital's API reference:

- the organization
- accounts
- the five reports
- manual journals: list, details, create and publish
- invoices, bills, customers and vendors: list, details, and create where offered

Every route served Bigcapital's own response example where the page gives one. Where a page gives none, it served an object built from the schema's field examples. Four pages document no answer body at all: vendor list and details, and invoice and bill create. For those it answered `null`.

Results:

- **Reads.** Each of the 18 read commands made exactly one request: the right path and query, the key, the organization header, and `Accept: application/json`. Each printed the served JSON unchanged.
- **Trial balance.** The answer keeps the reference's `data.accounts[]` rows with `debit`, `credit`, `balance` and `currency_code`.
- **Drafts.** `journals create` sent `date`, `publish: false` and indexed `entries` with `accountId`, `debit` and `credit`. That covers what `CreateManualJournalDto` requires, and the stand-in refuses a body that lacks a required field.
- **Refused before sending.** No request was made for an unbalanced journal, a `--dry-run`, an invoice marked delivered without `--deliver`, plain http to a public host, or an unknown command (`journals delete`).
- **Server refusals.** A wrong key gave exit 1 with `HTTP 401`, and the key did not appear in any output. A missing organization header gave the stand-in's 400 message.

## Telemetry

None. The client sends requests to `BIGCAPITAL_URL` only. The wheel's code names no other address, and the stand-in's log showed every request going to the configured `/api`.

## Updates

No self-update command exists. A new version is a re-pin.

## Network

Only the member's own Bigcapital address, which they type in. `permissions.network` cannot name it ahead of time.

## Credentials

The API key is sealed, and Pill gives it to each run as `BIGCAPITAL_API_KEY`. Bigcapital lets the member revoke the key at any time.

## Platforms

macOS and Linux. Windows was not checked.
