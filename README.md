# claims-book

Offline lost/damaged shipment claims ledger for small shippers. Record every
courier incident (lost or damaged parcel), move each claim from open to paid
or rejected, and see recovery rates per courier plus how old the open claims
are. The answer to "how much has FastEx actually paid us back this month, and
which claims have been sitting for weeks" without a spreadsheet.

Zero dependencies. Python 3.9+. Single file. Data lives in one JSON store
written with atomic replace.

## Why this exists

Razorpay's [Fix My Itch](https://razorpay.com/m/fix-my-itch/) list includes
the problem "Why do courier companies lose or damage 5% of packages?"
(Logistics, itch score 75.2, entry re-verified live on the itch page on
2026-11-29). The list is AI-curated from crowdsourced problems; inclusion is
not proof of market demand. This tool does not reduce losses - it keeps the
paperwork straight so the losses that do happen actually get claimed and
tracked to recovery.

## Landscape (checked 2026-11-29)

A web search on 2026-11-29 for courier damage/loss claims software surfaced
several commercial products: ShipScience SimpleClaims, Reveni, ClickShip,
Datashyp, Verilo, Seekr Parcel, Shipup, and Shopify-app claims automation.
Most automate claim filing against specific carriers or e-commerce platforms
for a subscription. Claims management as a category is well covered; this
repo makes no uniqueness claim. It differs only in scope: free, offline,
single file, no carrier or platform integration, a ledger you own.

## Install

```sh
curl -O https://raw.githubusercontent.com/mehul82099/claims-book/main/claims_book.py
python3 claims_book.py --help
```

No pip install, no dependencies. Python 3.9 or newer.

## Usage

The demo below was run verbatim. Record incidents, then move each claim
through `open -> filed -> approved -> paid` (or `rejected`):

```console
$ python3 claims_book.py --db demo.json add --courier FastEx --awb AWB1001 --kind lost --value 1200.00 --claim 1200.00 --date 2026-11-10
added claim C1 (lost AWB1001, FastEx, claim 1200.00 of 1200.00)
$ python3 claims_book.py --db demo.json add --courier FastEx --awb AWB1002 --kind damaged --value 500.00 --claim 500.00 --date 2026-11-15
added claim C2 (damaged AWB1002, FastEx, claim 500.00 of 500.00)
$ python3 claims_book.py --db demo.json add --courier SlowPost --awb SP8890 --kind lost --value 300.00 --claim 300.00 --date 2026-11-18
added claim C3 (lost SP8890, SlowPost, claim 300.00 of 300.00)
$ python3 claims_book.py --db demo.json update C1 --status filed --on 2026-11-12
claim C1 -> filed on 2026-11-12
$ python3 claims_book.py --db demo.json update C1 --status paid --on 2026-11-25 --recovered 750.00
claim C1 -> paid on 2026-11-25 (recovered 750.00)
$ python3 claims_book.py --db demo.json update C2 --status filed --on 2026-11-16
claim C2 -> filed on 2026-11-16
```

Totals and the per-courier report with open-claim aging:

```console
$ python3 claims_book.py --db demo.json status
claims: 3 (open 1, filed 1, approved 0, rejected 0, paid 1)
claimed: 2000.00, recovered: 750.00, outstanding: 1250.00
$ python3 claims_book.py --db demo.json report --as-of 2026-11-30
claims-book report (as of 2026-11-30)
FastEx: 2 claim(s) (1 lost, 1 damaged), claimed 1700.00, recovered 750.00 (44.1%)
  C1 2026-11-10 lost AWB1001: claim 1200.00, paid since 2026-11-25
  C2 2026-11-15 damaged AWB1002: claim 500.00, filed since 2026-11-16, open 15 day(s)
SlowPost: 1 claim(s) (1 lost, 0 damaged), claimed 300.00, recovered 0.00 (0.0%)
  C3 2026-11-18 lost SP8890: claim 300.00, open since 2026-11-18, open 12 day(s)
open claims: 2
```

Export everything for a spreadsheet or your accountant:

```console
$ python3 claims_book.py --db demo.json export claims.csv
wrote claims.csv
```

## How aging works

`report --as-of DATE` measures each unresolved claim's age from its incident
date to the as-of date. `--as-of` defaults to today; pass it explicitly when
you need a reproducible report. Claims marked `paid` or `rejected` stop
aging. Recovery rate is recovered divided by claimed, per courier; partial
recoveries count (C1 above claimed 1200 and recovered 750).

Status moves are recorded with a date (`--on`, default today) so "filed
since" is always visible. A paid claim requires the recovered amount; the
recovered amount only applies to paid claims.

## Limits

- A ledger, not a filing tool: it does not submit claims to any courier,
  insurer or platform, and sends no reminders.
- No shipment tracking or courier API integration; you type the AWB and the
  outcome yourself.
- One currency (amounts are plain rupee decimals), one incident per claim
  record, no attachments (keep photos and courier replies in your own
  folders).
- Not insurance, legal or accounting advice.
- Durability is limited to the tested behavior: the JSON store is written by
  atomic replace, so a failed write does not truncate the previous store.
  Keep your own backups; nothing else is guaranteed.

## Tests

```sh
python3 -m unittest -v
```

27 tests cover add/update validation, the paid-requires-recovered rule,
status-date handling, counts and money totals, per-courier recovery rates,
as-of aging (deterministic, no dependence on the local clock), CSV export,
persistence, corrupt and wrong-version stores, and atomic-write behavior.
CI runs the same suite on Ubuntu and Windows with Python 3.9 and 3.13.

## License

MIT. Copyright (c) 2026 Mehul Jhabak. See [LICENSE](LICENSE).
