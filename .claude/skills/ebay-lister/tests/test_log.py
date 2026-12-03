import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
LOG_SCRIPT = SCRIPTS / "log.py"

COLUMNS = ["date_listed", "slug", "title", "category", "condition", "format", "list_price",
           "shipping_charged", "sold_price", "date_sold", "days_to_sell", "status", "notes"]


class LogBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.log = self.tmp / "sub" / "dir" / "log.csv"

    def run_log(self, *args, use_log=True, cwd=None):
        argv = [sys.executable, str(LOG_SCRIPT), args[0]]
        if use_log:
            argv += ["--log", str(self.log)]
        argv += list(args[1:])
        p = subprocess.run(argv, capture_output=True, text=True, cwd=cwd or str(self.tmp))
        return p.returncode, json.loads(p.stdout)

    def ok(self, *args, **kw):
        code, out = self.run_log(*args, **kw)
        self.assertEqual(code, 0, out)
        return out

    def add(self, slug="nikon-f3", title="Nikon F3 Film Camera", price="150", **extra):
        args = ["add", "--slug", slug, "--title=" + title, "--list-price", price]
        for k, v in extra.items():
            args.append("--%s=%s" % (k.replace("_", "-"), v))
        return self.ok(*args)

    def rows_on_disk(self):
        with open(self.log, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))


class TestAdd(LogBase):
    def test_creates_parent_dir_and_header(self):
        self.add(date="2026-11-01")
        with open(self.log, newline="", encoding="utf-8") as fh:
            header = next(csv.reader(fh))
        self.assertEqual(header, COLUMNS)

    def test_add_row_output_and_disk(self):
        out = self.add(category="cameras", condition="used", format="auction",
                       shipping_charged="12.5", notes="clean, tested", date="2026-11-01")
        row = out["row"]
        self.assertEqual(row["slug"], "nikon-f3")
        self.assertEqual(row["list_price"], 150.0)
        self.assertEqual(row["shipping_charged"], 12.5)
        self.assertEqual(row["status"], "listed")
        self.assertEqual(row["date_listed"], "2026-11-01")
        self.assertIsNone(row["sold_price"])
        self.assertIsNone(row["days_to_sell"])
        disk = self.rows_on_disk()
        self.assertEqual(len(disk), 1)
        self.assertEqual(disk[0]["notes"], "clean, tested")
        self.assertEqual(disk[0]["format"], "auction")

    def test_defaults(self):
        row = self.add()["row"]
        self.assertEqual(row["format"], "fixed")
        self.assertEqual(row["shipping_charged"], 0.0)
        self.assertEqual(row["category"], "")
        self.assertRegex(row["date_listed"], r"^\d{4}-\d{2}-\d{2}$")

    def test_duplicate_slug_rejected(self):
        self.add()
        code, out = self.run_log("add", "--slug", "nikon-f3", "--title", "x", "--list-price", "1")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "slug_exists")
        self.assertEqual(len(self.rows_on_disk()), 1)

    def test_duplicate_slug_case_insensitive(self):
        self.add()
        code, out = self.run_log("add", "--slug", "NIKON-F3", "--title", "x", "--list-price", "1")
        self.assertEqual(code, 2)

    def test_title_with_commas_quotes_newlines_unicode(self):
        title = 'Sony "WH-1000XM4", black\nCafé ☃ \U0001F600'
        self.add(slug="sony", title=title)
        self.assertEqual(self.rows_on_disk()[0]["title"], title)
        self.assertEqual(self.ok("list")["rows"][0]["title"], title)

    def test_multiple_adds_append(self):
        self.add("a", "A")
        self.add("b", "B")
        self.assertEqual([r["slug"] for r in self.rows_on_disk()], ["a", "b"])

    def test_header_not_duplicated(self):
        self.add("a", "A")
        self.add("b", "B")
        with open(self.log, encoding="utf-8") as fh:
            self.assertEqual(fh.read().count("date_listed,slug"), 1)

    def test_validation_errors(self):
        bad = [
            ["add", "--slug", "", "--title", "t", "--list-price", "1"],
            ["add", "--slug", "s", "--title", "", "--list-price", "1"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "0"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "-3"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "abc"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "nan"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "1", "--shipping-charged", "-1"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "1", "--format", "bin"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "1", "--date", "2026-13-01"],
            ["add", "--slug", "s", "--title", "t", "--list-price", "1", "--date", "tomorrow"],
            ["add", "--title", "t", "--list-price", "1"],
        ]
        for args in bad:
            code, out = self.run_log(*args)
            self.assertEqual(code, 2, args)
            self.assertIn("error", out)
            self.assertIn("message", out)
        self.assertFalse(self.log.exists() and self.rows_on_disk())

    def test_default_log_path_is_relative_to_cwd(self):
        code, out = self.run_log("add", "--slug", "s", "--title", "t", "--list-price", "5", use_log=False)
        self.assertEqual(code, 0)
        self.assertTrue((self.tmp / "listings" / "log.csv").is_file())

    def test_no_temp_files_left_behind(self):
        self.add()
        self.assertEqual([p.name for p in self.log.parent.iterdir()], ["log.csv"])


class TestSold(LogBase):
    def test_sold_sets_fields(self):
        self.add(date="2026-11-01")
        out = self.ok("sold", "--slug", "nikon-f3", "--price", "140.5", "--date", "2026-11-11")
        row = out["row"]
        self.assertEqual(row["sold_price"], 140.5)
        self.assertEqual(row["date_sold"], "2026-11-11")
        self.assertEqual(row["days_to_sell"], 10)
        self.assertEqual(row["status"], "sold")
        disk = self.rows_on_disk()[0]
        self.assertEqual(disk["status"], "sold")
        self.assertEqual(disk["days_to_sell"], "10")

    def test_sold_same_day_is_zero_days(self):
        self.add(date="2026-11-01")
        row = self.ok("sold", "--slug", "nikon-f3", "--price", "1", "--date", "2026-11-01")["row"]
        self.assertEqual(row["days_to_sell"], 0)

    def test_sold_default_date_today(self):
        self.add(date="2020-01-01")
        row = self.ok("sold", "--slug", "nikon-f3", "--price", "1")["row"]
        self.assertRegex(row["date_sold"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertGreater(row["days_to_sell"], 0)

    def test_sold_before_listed_rejected(self):
        self.add(date="2026-11-10")
        code, out = self.run_log("sold", "--slug", "nikon-f3", "--price", "5", "--date", "2026-11-01")
        self.assertEqual(code, 2)
        self.assertEqual(self.rows_on_disk()[0]["status"], "listed")

    def test_sold_unknown_slug(self):
        self.add()
        code, out = self.run_log("sold", "--slug", "nope", "--price", "5")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "slug_not_found")

    def test_sold_bad_price(self):
        self.add()
        for p in ("0", "-1", "x"):
            code, _ = self.run_log("sold", "--slug", "nikon-f3", "--price", p)
            self.assertEqual(code, 2, p)

    def test_sold_only_touches_target_row(self):
        self.add("a", "A")
        self.add("b", "B")
        self.ok("sold", "--slug", "b", "--price", "9")
        rows = {r["slug"]: r for r in self.rows_on_disk()}
        self.assertEqual(rows["a"]["status"], "listed")
        self.assertEqual(rows["b"]["status"], "sold")

    def test_sold_on_missing_log_errors_not_found(self):
        code, out = self.run_log("sold", "--slug", "a", "--price", "5")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "slug_not_found")


class TestSoldTwice(LogBase):
    def test_second_sold_rejected_without_force(self):
        self.add(date="2026-11-01")
        self.ok("sold", "--slug", "nikon-f3", "--price", "100", "--date", "2026-11-05")
        code, out = self.run_log("sold", "--slug", "nikon-f3", "--price", "50", "--date", "2026-11-09")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "already_sold")
        row = self.rows_on_disk()[0]
        self.assertEqual((row["sold_price"], row["date_sold"]), ("100.00", "2026-11-05"))

    def test_force_overwrites(self):
        self.add(date="2026-11-01")
        self.ok("sold", "--slug", "nikon-f3", "--price", "100", "--date", "2026-11-05")
        row = self.ok("sold", "--slug", "nikon-f3", "--price", "50", "--date", "2026-11-09", "--force")["row"]
        self.assertEqual(row["sold_price"], 50.0)
        self.assertEqual(row["days_to_sell"], 8)


class TestReadOnlyDoesNotCreate(LogBase):
    def test_list_and_search_do_not_create_file(self):
        self.assertEqual(self.ok("list"), {"rows": []})
        self.assertEqual(self.ok("search", "--q", "x"), {"rows": []})
        self.assertFalse(self.log.exists())
        self.assertFalse(self.log.parent.exists())

    def test_empty_existing_file_untouched_by_read(self):
        self.log.parent.mkdir(parents=True)
        self.log.write_text("")
        self.assertEqual(self.ok("list"), {"rows": []})
        self.assertEqual(self.log.read_text(), "")

    def test_add_still_creates(self):
        self.add()
        self.assertTrue(self.log.is_file())


class TestCsvInjection(LogBase):
    def test_leading_formula_chars_prefixed_on_disk(self):
        for i, lead in enumerate("=+-@"):
            self.add("s%d" % i, lead + "cmd|' /C calc'!A0", category=lead + "cat", condition=lead + "c",
                     notes=lead + "n")
        for i, (row, lead) in enumerate(zip(self.rows_on_disk(), "=+-@")):
            self.assertEqual(row["title"], "'" + lead + "cmd|' /C calc'!A0")
            self.assertEqual(row["category"], "'" + lead + "cat")
            self.assertEqual(row["condition"], "'" + lead + "c")
            self.assertEqual(row["notes"], "'" + lead + "n")

    def test_update_notes_prefixed(self):
        self.add()
        self.ok("update", "--slug", "nikon-f3", "--notes", "=1+1")
        self.assertEqual(self.rows_on_disk()[0]["notes"], "'=1+1")

    def test_normal_text_and_inner_chars_untouched(self):
        self.add(title="Camera = great - mint @ home", notes="a=b")
        row = self.rows_on_disk()[0]
        self.assertEqual(row["title"], "Camera = great - mint @ home")
        self.assertEqual(row["notes"], "a=b")

    def test_rewrite_does_not_double_prefix(self):
        self.add(title="=SUM(1)")
        self.ok("update", "--slug", "nikon-f3", "--list-price", "5")
        self.ok("sold", "--slug", "nikon-f3", "--price", "5")
        self.assertEqual(self.rows_on_disk()[0]["title"], "'=SUM(1)")

    def test_numeric_negative_price_columns_not_affected(self):
        self.add()
        self.assertEqual(self.rows_on_disk()[0]["list_price"], "150.00")


class TestUpdate(LogBase):
    def test_update_fields(self):
        self.add()
        row = self.ok("update", "--slug", "nikon-f3", "--list-price", "120", "--status", "ended",
                      "--notes", "relist later")["row"]
        self.assertEqual(row["list_price"], 120.0)
        self.assertEqual(row["status"], "ended")
        self.assertEqual(row["notes"], "relist later")
        self.assertEqual(self.rows_on_disk()[0]["list_price"], "120.00")

    def test_update_partial_leaves_others(self):
        self.add(notes="orig")
        row = self.ok("update", "--slug", "nikon-f3", "--list-price", "99")["row"]
        self.assertEqual(row["notes"], "orig")
        self.assertEqual(row["status"], "listed")

    def test_update_requires_a_change(self):
        self.add()
        code, out = self.run_log("update", "--slug", "nikon-f3")
        self.assertEqual(code, 2)

    def test_update_rejects_sold_status(self):
        self.add()
        code, out = self.run_log("update", "--slug", "nikon-f3", "--status", "sold")
        self.assertEqual(code, 2)

    def test_update_unknown_slug(self):
        self.add()
        code, out = self.run_log("update", "--slug", "zzz", "--notes", "x")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "slug_not_found")

    def test_update_bad_price(self):
        self.add()
        code, _ = self.run_log("update", "--slug", "nikon-f3", "--list-price", "-1")
        self.assertEqual(code, 2)

    def test_update_notes_can_be_cleared(self):
        self.add(notes="x")
        row = self.ok("update", "--slug", "nikon-f3", "--notes", "")["row"]
        self.assertEqual(row["notes"], "")


class TestSearchList(LogBase):
    def setUp(self):
        super().setUp()
        self.add("nikon-f3", "Nikon F3 Film Camera", category="Cameras")
        self.add("canon-ae1", "Canon AE-1 Program", category="Cameras")
        self.add("sony-xm4", "Sony WH-1000XM4 Headphones", category="Audio")
        self.ok("sold", "--slug", "sony-xm4", "--price", "150")

    def test_search_all_words_case_insensitive(self):
        rows = self.ok("search", "--q", "nIkOn camera")["rows"]
        self.assertEqual([r["slug"] for r in rows], ["nikon-f3"])

    def test_search_matches_category_and_slug(self):
        self.assertEqual(len(self.ok("search", "--q", "cameras")["rows"]), 2)
        self.assertEqual([r["slug"] for r in self.ok("search", "--q", "ae1")["rows"]], ["canon-ae1"])
        self.assertEqual([r["slug"] for r in self.ok("search", "--q", "audio sony")["rows"]], ["sony-xm4"])

    def test_search_words_may_hit_different_fields(self):
        self.assertEqual([r["slug"] for r in self.ok("search", "--q", "canon cameras")["rows"]], ["canon-ae1"])

    def test_search_no_match(self):
        self.assertEqual(self.ok("search", "--q", "leica")["rows"], [])

    def test_search_does_not_match_notes(self):
        self.ok("update", "--slug", "nikon-f3", "--notes", "leica lens included")
        self.assertEqual(self.ok("search", "--q", "leica")["rows"], [])

    def test_search_empty_query_error(self):
        code, out = self.run_log("search", "--q", "   ")
        self.assertEqual(code, 2)

    def test_list_all_and_filter(self):
        self.assertEqual(len(self.ok("list")["rows"]), 3)
        self.assertEqual([r["slug"] for r in self.ok("list", "--status", "sold")["rows"]], ["sony-xm4"])
        self.assertEqual(len(self.ok("list", "--status", "listed")["rows"]), 2)
        self.assertEqual(self.ok("list", "--status", "ended")["rows"], [])

    def test_list_bad_status(self):
        code, out = self.run_log("list", "--status", "weird")
        self.assertEqual(code, 2)

    def test_list_empty_log(self):
        other = self.tmp / "empty.csv"
        p = subprocess.run([sys.executable, str(LOG_SCRIPT), "list", "--log", str(other)],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(p.stdout), {"rows": []})
        self.assertFalse(other.exists())  # read-only commands do not create the log


class TestCorruptLog(LogBase):
    def test_wrong_header_is_error(self):
        self.log.parent.mkdir(parents=True)
        self.log.write_text("a,b,c\n1,2,3\n")
        code, out = self.run_log("list")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "bad_log_header")
        self.assertEqual(self.log.read_text(), "a,b,c\n1,2,3\n")

    def test_hand_edited_numbers_do_not_crash_list(self):
        self.add()
        rows = self.rows_on_disk()
        rows[0]["list_price"] = "abc"
        with open(self.log, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(rows)
        out = self.ok("list")
        self.assertIsNone(out["rows"][0]["list_price"])


if __name__ == "__main__":
    unittest.main()
