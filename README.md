# bai2-control-check

A saved BAI2 file can state a trailer total or a record count that does not match the records above it.

![Checks](https://github.com/bde-labs/bai2-control-check/actions/workflows/checks.yml/badge.svg) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen) ![MIT](https://img.shields.io/badge/license-MIT-blue)

Run directly with `uvx --from git+https://github.com/bde-labs/bai2-control-check bai2-control-check`, or install with `pipx install git+https://github.com/bde-labs/bai2-control-check`. From a checkout, run `python3 -B -m bai2_control_check`.

```sh
python3 -B -m bai2_control_check samples/bad-account-count.bai2
```

```text
line 7 account-count stated 4 recomputed 5
verdict fail 1 bai
```

## What it checks

The tool joins continuations, checks trailer totals and physical record counts, and reports signs and type placement. `--json` before the file selects JSON output. Exit codes are 0 for clean, 1 for findings, and 2 for unreadable input. Run the file once per profile when you need both answers.

| Type codes | Meaning and inclusion |
| --- | --- |
| 001–099 | Status |
| 100 | Total credits |
| 101–399 | Credit |
| 400 | Total debits |
| 401–699 | Debit |
| 700–799 | Loan |
| 890 | Detail only; `--profile netsuite` leaves type `16` code `890` out of the account sum. The default `bai` profile includes it. |
| 900–999 | Customized |

Codes 900–919 are status codes for placement. A minus on those codes is still a sign finding. Record 03 accepts 900–999. Record 16 accepts 920–999 and rejects 900–919.

Source: “Type Code Ranges”, *BAI Cash Management Balance Reporting Specifications Version 2 (2005)*. Findings are `sign`, `type-level`, `status-extra`, `detail-orphan`, `account-open`, `account-orphan`, `account-total`, `account-count`, `group-open`, `group-orphan`, `group-total`, `group-accounts`, `group-count`, `file-total`, `file-groups`, and `file-count`.

## Scope and non-goals

This offline tool checks one synthetic version 2 file. It does not connect to a bank, reconcile a ledger, convert formats, or check balance continuity.

## Contributing

Issues, fixtures, and pull requests are welcome. Run `bash check` before contributing.
