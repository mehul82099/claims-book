import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(REPO_ROOT, "claims_book.py")


def run_cli(db, *args):
    cmd = [sys.executable, CLI, "--db", db] + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, cwd=REPO_ROOT)


class ClaimsBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "store.json")

    def tearDown(self):
        self.tmp.cleanup()

    def load_db(self):
        with open(self.db, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def add(self, courier="FastEx", awb="AWB1001", kind="lost",
            value="1200.00", claim="1200.00", date="2026-11-10"):
        result = run_cli(self.db, "add", "--courier", courier, "--awb", awb,
                         "--kind", kind, "--value", value, "--claim", claim,
                         "--date", date)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def update(self, claim_id, status, on=None, recovered=None, expect=0):
        args = ["update", claim_id, "--status", status]
        if on:
            args += ["--on", on]
        if recovered is not None:
            args += ["--recovered", recovered]
        result = run_cli(self.db, *args)
        self.assertEqual(result.returncode, expect, result.stderr or result.stdout)
        return result

    def test_add(self):
        result = self.add()
        self.assertIn("added claim C1", result.stdout)
        claim = self.load_db()["claims"][0]
        self.assertEqual(claim["status"], "open")
        self.assertEqual(claim["status_date"], "2026-11-10")
        self.assertEqual(claim["recovered"], "0.00")

    def test_add_bad_kind(self):
        result = run_cli(self.db, "add", "--courier", "X", "--awb", "A1",
                         "--kind", "stolen", "--value", "10", "--claim", "10",
                         "--date", "2026-11-10")
        self.assertEqual(result.returncode, 2)
        self.assertIn("lost or damaged", result.stderr)

    def test_add_bad_value(self):
        result = run_cli(self.db, "add", "--courier", "X", "--awb", "A1",
                         "--kind", "lost", "--value", "abc", "--claim", "10",
                         "--date", "2026-11-10")
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid", result.stderr)

    def test_add_nonpositive_amounts_rejected(self):
        result = run_cli(self.db, "add", "--courier", "X", "--awb", "A1",
                         "--kind", "lost", "--value", "0", "--claim", "10",
                         "--date", "2026-11-10")
        self.assertEqual(result.returncode, 2)
        self.assertIn("positive", result.stderr)
        result = run_cli(self.db, "add", "--courier", "X", "--awb", "A1",
                         "--kind", "lost", "--value", "10", "--claim", "-5",
                         "--date", "2026-11-10")
        self.assertEqual(result.returncode, 2)

    def test_add_bad_date(self):
        result = run_cli(self.db, "add", "--courier", "X", "--awb", "A1",
                         "--kind", "lost", "--value", "10", "--claim", "10",
                         "--date", "10/11/2026")
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid", result.stderr)

    def test_update_status_flow(self):
        self.add()
        self.assertIn("-> filed", self.update("C1", "filed", on="2026-11-12").stdout)
        self.assertIn("-> approved", self.update("C1", "approved", on="2026-11-20").stdout)
        claim = self.load_db()["claims"][0]
        self.assertEqual(claim["status"], "approved")
        self.assertEqual(claim["status_date"], "2026-11-20")

    def test_update_paid_requires_recovered(self):
        self.add()
        result = run_cli(self.db, "update", "C1", "--status", "paid")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--recovered is required", result.stderr)

    def test_update_paid_records_recovery(self):
        self.add()
        result = self.update("C1", "paid", on="2026-11-25", recovered="900.00")
        self.assertIn("recovered 900.00", result.stdout)
        claim = self.load_db()["claims"][0]
        self.assertEqual(claim["recovered"], "900.00")

    def test_update_paid_recovered_must_be_positive(self):
        self.add()
        result = run_cli(self.db, "update", "C1", "--status", "paid",
                         "--recovered", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("positive", result.stderr)

    def test_update_recovered_only_for_paid(self):
        self.add()
        result = run_cli(self.db, "update", "C1", "--status", "filed",
                         "--recovered", "100")
        self.assertEqual(result.returncode, 2)
        self.assertIn("only applies", result.stderr)

    def test_update_same_status_rejected(self):
        self.add()
        result = run_cli(self.db, "update", "C1", "--status", "open")
        self.assertEqual(result.returncode, 2)
        self.assertIn("already open", result.stderr)

    def test_update_unknown_status(self):
        self.add()
        result = run_cli(self.db, "update", "C1", "--status", "closed")
        self.assertEqual(result.returncode, 2)
        self.assertIn("want one of", result.stderr)

    def test_update_unknown_claim(self):
        self.add()
        result = run_cli(self.db, "update", "C99", "--status", "filed")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown claim id", result.stderr)

    def test_update_default_status_date_is_today(self):
        self.add()
        self.update("C1", "filed")
        claim = self.load_db()["claims"][0]
        import datetime
        self.assertEqual(claim["status_date"], datetime.date.today().isoformat())

    def test_status_counts_and_totals(self):
        self.add(awb="A1", claim="1000.00", value="1000.00")
        self.add(awb="A2", claim="500.00", value="500.00", kind="damaged")
        self.update("C1", "paid", on="2026-11-20", recovered="800.00")
        result = run_cli(self.db, "status")
        self.assertIn("claims: 2 (open 1, filed 0, approved 0, rejected 0, paid 1)",
                      result.stdout)
        self.assertIn("claimed: 1500.00, recovered: 800.00, outstanding: 700.00",
                      result.stdout)

    def test_report_empty(self):
        result = run_cli(self.db, "report", "--as-of", "2026-11-30")
        self.assertIn("no claims yet", result.stdout)

    def test_report_per_courier_and_recovery_rate(self):
        self.add(courier="FastEx", awb="A1", claim="1000.00", value="1000.00")
        self.add(courier="FastEx", awb="A2", claim="500.00", value="500.00",
                 kind="damaged", date="2026-11-15")
        self.add(courier="SlowPost", awb="B1", claim="300.00", value="300.00",
                 date="2026-11-18")
        self.update("C1", "paid", on="2026-11-25", recovered="750.00")
        result = run_cli(self.db, "report", "--as-of", "2026-11-30")
        out = result.stdout
        self.assertIn("claims-book report (as of 2026-11-30)", out)
        self.assertIn("FastEx: 2 claim(s) (1 lost, 1 damaged), claimed 1500.00, recovered 750.00 (50.0%)", out)
        self.assertIn("SlowPost: 1 claim(s) (1 lost, 0 damaged), claimed 300.00, recovered 0.00 (0.0%)", out)
        self.assertIn("open claims: 2", out)

    def test_report_aging_uses_as_of(self):
        self.add(date="2026-11-10")
        result = run_cli(self.db, "report", "--as-of", "2026-11-30")
        self.assertIn("open 20 day(s)", result.stdout)
        result = run_cli(self.db, "report", "--as-of", "2026-11-15")
        self.assertIn("open 5 day(s)", result.stdout)

    def test_report_resolved_claims_not_aged(self):
        self.add()
        self.update("C1", "rejected", on="2026-11-12")
        result = run_cli(self.db, "report", "--as-of", "2026-11-30")
        self.assertNotIn("open ", result.stdout.split("open claims")[0].split("C1")[1] if "C1" in result.stdout else "")
        self.assertIn("rejected since 2026-11-12", result.stdout)
        self.assertIn("open claims: 0", result.stdout)

    def test_report_bad_as_of(self):
        result = run_cli(self.db, "report", "--as-of", "Nov 30")
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid", result.stderr)

    def test_export_csv(self):
        self.add(awb="A1")
        self.add(awb="A2", kind="damaged", courier="SlowPost", date="2026-11-15")
        self.update("C1", "paid", on="2026-11-25", recovered="900.00")
        out = os.path.join(self.tmp.name, "out.csv")
        result = run_cli(self.db, "export", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(out, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["id"], "C1")
        self.assertEqual(rows[0]["status"], "paid")
        self.assertEqual(rows[0]["recovered"], "900.00")
        self.assertEqual(rows[1]["status"], "open")

    def test_persistence_across_invocations(self):
        self.add()
        result = run_cli(self.db, "status")
        self.assertIn("claims: 1", result.stdout)

    def test_store_file_valid_json_no_temp_leftovers(self):
        self.add()
        with open(self.db, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["version"], 1)
        leftovers = [n for n in os.listdir(self.tmp.name)
                     if n.startswith(".claims-book-")]
        self.assertEqual(leftovers, [])

    def test_corrupt_store_rejected(self):
        with open(self.db, "w", encoding="utf-8") as handle:
            handle.write("{bad")
        result = run_cli(self.db, "status")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not valid JSON", result.stderr)

    def test_unsupported_version_rejected(self):
        with open(self.db, "w", encoding="utf-8") as handle:
            json.dump({"version": 99}, handle)
        result = run_cli(self.db, "status")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unsupported version", result.stderr)

    def test_paise_precision(self):
        self.add(claim="99.99", value="99.99")
        self.update("C1", "paid", on="2026-11-20", recovered="99.99")
        result = run_cli(self.db, "status")
        self.assertIn("outstanding: 0.00", result.stdout)

    def test_claim_ids_increment(self):
        self.add(awb="A1")
        self.add(awb="A2")
        ids = [c["id"] for c in self.load_db()["claims"]]
        self.assertEqual(ids, ["C1", "C2"])


if __name__ == "__main__":
    unittest.main()
