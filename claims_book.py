#!/usr/bin/env python3
"""claims-book: offline lost/damaged shipment claims ledger for small shippers.

Record courier incidents (lost or damaged parcels), track each claim from
open to paid or rejected, and see recovery rates per courier plus how old the
open claims are.

Zero-dependency. Python 3.9+. Single JSON store written with atomic replace.

Data model
----------
claim: id, date (incident date), courier, awb, kind ("lost" or "damaged"),
       value (order value in rupees), claim (claimed amount in rupees),
       status ("open", "filed", "approved", "rejected", "paid"),
       status_date, recovered (rupees actually recovered, 0 until paid)

Aging in `report` uses an explicit --as-of date (default: today) so the same
data always gives the same report on the same --as-of.
"""

import argparse
import csv
import datetime
import json
import os
import sys
import tempfile
from decimal import Decimal, InvalidOperation

DB_VERSION = 1

STATUSES = ("open", "filed", "approved", "rejected", "paid")
KINDS = ("lost", "damaged")


class ClaimsError(Exception):
    """User-facing error: printed with exit code 2."""


def parse_money(value, field):
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise ClaimsError("invalid %s amount %r" % (field, value))
    return amount.quantize(Decimal("0.01"))


def parse_date(value, field):
    try:
        return datetime.date.fromisoformat(str(value).strip()).isoformat()
    except (ValueError, AttributeError):
        raise ClaimsError("invalid %s date %r (want YYYY-MM-DD)" % (field, value))


def today_iso():
    return datetime.date.today().isoformat()


def empty_db():
    return {"version": DB_VERSION, "claims": [], "counters": {"claim": 0}}


def load_db(path):
    if not os.path.exists(path):
        return empty_db()
    with open(path, "r", encoding="utf-8") as handle:
        try:
            data = json.load(handle)
        except json.JSONDecodeError as exc:
            raise ClaimsError("store %s is not valid JSON: %s" % (path, exc))
    if data.get("version") != DB_VERSION:
        raise ClaimsError("store %s has unsupported version %r" % (path, data.get("version")))
    return data


def save_db(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(prefix=".claims-book-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def find_claim(data, claim_id):
    for claim in data["claims"]:
        if claim["id"] == claim_id:
            return claim
    raise ClaimsError("unknown claim id %s" % claim_id)


def cmd_add(args):
    data = load_db(args.db)
    kind = args.kind.lower()
    if kind not in KINDS:
        raise ClaimsError("kind %r (want lost or damaged)" % args.kind)
    value = parse_money(args.value, "value")
    claim_amount = parse_money(args.claim, "claim")
    if value <= 0:
        raise ClaimsError("value must be positive")
    if claim_amount <= 0:
        raise ClaimsError("claim amount must be positive")
    date = parse_date(args.date, "incident")
    data["counters"]["claim"] += 1
    claim_id = "C%d" % data["counters"]["claim"]
    data["claims"].append({
        "id": claim_id,
        "date": date,
        "courier": args.courier.strip(),
        "awb": args.awb.strip(),
        "kind": kind,
        "value": str(value),
        "claim": str(claim_amount),
        "status": "open",
        "status_date": date,
        "recovered": "0.00",
    })
    save_db(args.db, data)
    print("added claim %s (%s %s, %s, claim %.2f of %.2f)"
          % (claim_id, kind, args.awb.strip(), args.courier.strip(),
             claim_amount, value))


def cmd_update(args):
    data = load_db(args.db)
    claim = find_claim(data, args.claim_id)
    status = args.status.lower()
    if status not in STATUSES:
        raise ClaimsError("status %r (want one of: %s)" % (args.status, ", ".join(STATUSES)))
    if claim["status"] == status:
        raise ClaimsError("claim %s is already %s" % (claim["id"], status))
    status_date = parse_date(args.on, "status") if args.on else today_iso()
    if status == "paid":
        if args.recovered is None:
            raise ClaimsError("--recovered is required when marking a claim paid")
        recovered = parse_money(args.recovered, "recovered")
        if recovered <= 0:
            raise ClaimsError("recovered amount must be positive for a paid claim")
        claim["recovered"] = str(recovered)
    elif args.recovered is not None:
        raise ClaimsError("--recovered only applies when marking a claim paid")
    claim["status"] = status
    claim["status_date"] = status_date
    save_db(args.db, data)
    extra = " (recovered %.2f)" % Decimal(claim["recovered"]) if status == "paid" else ""
    print("claim %s -> %s on %s%s" % (claim["id"], status, status_date, extra))


def cmd_status(args):
    data = load_db(args.db)
    by_status = {s: 0 for s in STATUSES}
    claimed = Decimal("0")
    recovered = Decimal("0")
    for claim in data["claims"]:
        by_status[claim["status"]] += 1
        claimed += Decimal(claim["claim"])
        recovered += Decimal(claim["recovered"])
    print("claims: %d (%s)"
          % (len(data["claims"]),
             ", ".join("%s %d" % (s, by_status[s]) for s in STATUSES)))
    print("claimed: %.2f, recovered: %.2f, outstanding: %.2f"
          % (claimed, recovered, claimed - recovered))


def build_report(data, as_of):
    lines = ["claims-book report (as of %s)" % as_of]
    as_of_date = datetime.date.fromisoformat(as_of)
    couriers = {}
    for claim in data["claims"]:
        couriers.setdefault(claim["courier"], []).append(claim)
    if not couriers:
        lines.append("no claims yet")
        return lines
    total_open = 0
    for courier in sorted(couriers):
        rows = couriers[courier]
        claimed = sum(Decimal(c["claim"]) for c in rows)
        recovered = sum(Decimal(c["recovered"]) for c in rows)
        open_rows = [c for c in rows if c["status"] not in ("paid", "rejected")]
        total_open += len(open_rows)
        rate = (recovered / claimed * 100).quantize(Decimal("0.1")) if claimed else Decimal("0")
        lines.append("%s: %d claim(s) (%d lost, %d damaged), claimed %.2f, recovered %.2f (%.1f%%)"
                     % (courier, len(rows),
                        sum(1 for c in rows if c["kind"] == "lost"),
                        sum(1 for c in rows if c["kind"] == "damaged"),
                        claimed, recovered, rate))
        for claim in sorted(rows, key=lambda c: (c["date"], int(c["id"][1:]))):
            age = (as_of_date - datetime.date.fromisoformat(claim["date"])).days
            open_note = ""
            if claim["status"] not in ("paid", "rejected"):
                open_note = ", open %d day(s)" % age
            lines.append("  %s %s %s %s: claim %.2f, %s since %s%s"
                         % (claim["id"], claim["date"], claim["kind"], claim["awb"],
                            Decimal(claim["claim"]), claim["status"],
                            claim["status_date"], open_note))
    lines.append("open claims: %d" % total_open)
    return lines


def cmd_report(args):
    as_of = parse_date(args.as_of, "as-of") if args.as_of else today_iso()
    data = load_db(args.db)
    for line in build_report(data, as_of):
        print(line)


def cmd_export(args):
    data = load_db(args.db)
    with open(args.out, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "date", "courier", "awb", "kind", "value",
                         "claim", "status", "status_date", "recovered"])
        for claim in sorted(data["claims"], key=lambda c: int(c["id"][1:])):
            writer.writerow([claim["id"], claim["date"], claim["courier"],
                             claim["awb"], claim["kind"], claim["value"],
                             claim["claim"], claim["status"],
                             claim["status_date"], claim["recovered"]])
    print("wrote %s" % args.out)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="claims-book",
        description="Offline lost/damaged shipment claims ledger (zero-dependency).")
    parser.add_argument("--db", default="claims-book.json",
                        help="path to the JSON store (default: claims-book.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add", help="record a lost or damaged shipment claim")
    p.add_argument("--courier", required=True, help="courier name")
    p.add_argument("--awb", required=True, help="tracking / AWB number")
    p.add_argument("--kind", required=True, help="lost or damaged")
    p.add_argument("--value", required=True, help="order value in rupees")
    p.add_argument("--claim", required=True, help="claimed amount in rupees")
    p.add_argument("--date", required=True, help="incident date YYYY-MM-DD")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("update", help="move a claim to a new status")
    p.add_argument("claim_id")
    p.add_argument("--status", required=True,
                   help="one of: %s" % ", ".join(STATUSES))
    p.add_argument("--on", help="status date YYYY-MM-DD (default: today)")
    p.add_argument("--recovered", help="amount recovered (required for paid)")
    p.set_defaults(func=cmd_update)

    p = sub.add_parser("status", help="counts and money totals")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("report", help="per-courier recovery and open-claim aging")
    p.add_argument("--as-of", dest="as_of",
                   help="aging reference date YYYY-MM-DD (default: today)")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("export", help="write all claims to a CSV")
    p.add_argument("out", help="output CSV path")
    p.set_defaults(func=cmd_export)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except ClaimsError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
