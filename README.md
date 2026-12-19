# pill-bigcapital

A small command line for the REST API of a [Bigcapital](https://bigcapital.app) you host yourself. It reads the chart of accounts, the trial balance, balance sheet, profit and loss, general ledger and journal reports, manual journals, invoices, bills, customers and vendors. On request it drafts a manual journal, an invoice or a bill, and publishes a draft manual journal.

It is not affiliated with Bigcapital. It holds no Bigcapital code: it only sends HTTP requests to the API your own instance serves. It depends on nothing outside Python's standard library, sends no telemetry and checks for no updates.

## Settings

| Variable | |
|---|---|
| `BIGCAPITAL_URL` | The address you open Bigcapital at, such as `https://books.example.com`. Plain `http` is accepted only for this machine or a Tailscale address. |
| `BIGCAPITAL_API_KEY` | An API key made in Bigcapital (`bc_...`), sent as `Authorization: Bearer`. |
| `BIGCAPITAL_ORGANIZATION_ID` | Optional: the organization to work in, sent as the `organization-id` header. |

Redirects are never followed, so the key is only ever sent to `BIGCAPITAL_URL`.

## Commands

```
bigcapital whoami
bigcapital accounts list | get ID
bigcapital reports trial-balance | balance-sheet | profit-loss | general-ledger | journal [--from D] [--to D] [--basis accrual|cash] [--no-zero] [--account ID ...]
bigcapital journals list | get ID
bigcapital invoices list | get ID
bigcapital bills list | get ID
bigcapital customers list | get ID
bigcapital vendors list | get ID

bigcapital journals create --date D --entry ACCOUNT_ID:DEBIT:CREDIT[:NOTE] ... [--publish] [--dry-run]
bigcapital journals publish ID [--dry-run]
bigcapital invoices create --data JSON [--deliver] [--dry-run]
bigcapital bills create --data JSON [--open] [--dry-run]
```

Every answer is Bigcapital's own JSON (`--compact` for one line). A journal whose debits and credits differ is refused before anything is sent; nothing is ever balanced for you. Journals, invoices and bills are saved as drafts unless `--publish`, `--deliver` or `--open` is given. There is no delete, edit, void or reopen command.

Exit codes: 0 done, 1 Bigcapital or the network refused, 2 the call was not valid.

## Install

```
uv tool install pill-bigcapital==0.1.0
```

Releases are published from this repository's `v*` tags only, by GitHub Actions through PyPI's Trusted Publisher, after a maintainer approves each one.

## License

Apache-2.0: see [LICENSE](LICENSE).

Source: https://github.com/pill-tech/pill-bigcapital
