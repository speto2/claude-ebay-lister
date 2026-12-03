import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
COMPS_SCRIPT = SCRIPTS / "comps.py"


def comp(price, **kw):
    d = {"source": "ebay_sold", "status": "sold", "price": price, "shipping": 0,
         "condition": "used", "date": "2026-11-01", "title": "T%s" % price}
    d.update(kw)
    return d


def active(price, **kw):
    kw.setdefault("source", "ebay_active")
    kw.setdefault("status", "active")
    return comp(price, **kw)


class CompsBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def stats(self, comps, *args, item="widget", raw=None, stdin=None):
        path = self.tmp / "in.json"
        path.write_text(raw if raw is not None else json.dumps({"item": item, "comps": comps}))
        argv = [sys.executable, str(COMPS_SCRIPT), "stats", "--file", str(path), *args]
        if stdin is not None:
            argv = [sys.executable, str(COMPS_SCRIPT), "stats", "--file", "-", *args]
        p = subprocess.run(argv, capture_output=True, text=True, input=stdin, cwd=str(self.tmp))
        return p.returncode, json.loads(p.stdout)

    def ok(self, comps, *args, **kw):
        code, out = self.stats(comps, *args, **kw)
        self.assertEqual(code, 0, out)
        return out


class TestBasicStats(CompsBase):
    def test_sold_stats_and_bands(self):
        prices = [10, 20, 30, 40, 50]
        out = self.ok([comp(p) for p in prices])
        s = out["sold"]
        self.assertEqual(s["n"], 5)
        self.assertEqual((s["min"], s["max"]), (10, 50))
        self.assertEqual(s["q1"], 20)
        self.assertEqual(s["median"], 30)
        self.assertEqual(s["q3"], 40)
        self.assertEqual(s["mean"], 30)
        self.assertEqual(s["trimmed_mean"], 30)
        self.assertIsNone(out["active"])
        self.assertEqual(out["confidence"], "medium")
        self.assertEqual(out["bands"]["quick"]["value"], 20)
        self.assertEqual(out["bands"]["recommended"]["value"], 30)
        self.assertEqual(out["bands"]["patient"]["value"], 40)
        self.assertEqual(out["bands"]["recommended"]["rounded"], 29.99)
        self.assertEqual(out["counts"], {"input": 5, "used_sold": 5, "used_active": 0,
                                         "excluded": 0, "upper_bound": 0, "retail_reference": 0})
        self.assertEqual(out["item"], "widget")

    def test_total_includes_shipping_and_null_shipping(self):
        out = self.ok([comp(10, shipping=5), comp(20, shipping=None), comp(30, shipping=0)])
        self.assertEqual(out["sold"]["min"], 15)
        self.assertEqual(out["sold"]["median"], 20)
        self.assertEqual(out["sold"]["max"], 30)

    def test_quartiles_inclusive_method(self):
        out = self.ok([comp(p) for p in (1, 2, 3, 4)])
        self.assertEqual(out["sold"]["q1"], 1.75)
        self.assertEqual(out["sold"]["median"], 2.5)
        self.assertEqual(out["sold"]["q3"], 3.25)

    def test_single_comp(self):
        out = self.ok([comp(42)])
        s = out["sold"]
        self.assertEqual((s["n"], s["q1"], s["median"], s["q3"], s["trimmed_mean"]), (1, 42, 42, 42, 42))
        self.assertEqual(out["confidence"], "low")
        self.assertIsNone(out["bands"])
        self.assertTrue(out["warnings"])

    def test_two_comps(self):
        out = self.ok([comp(10), comp(20)])
        self.assertEqual(out["sold"]["median"], 15)
        self.assertEqual(out["sold"]["q1"], 12.5)

    def test_trimmed_mean_drops_extremes(self):
        # n=10, trim 0.1 -> floor(1.0)=1 dropped from each end: mean of 11..18 = 14.5,
        # while the untrimmed mean is pulled up by the 22 to 14.8.
        prices = [10, 11, 12, 13, 14, 15, 16, 17, 18, 22]
        out = self.ok([comp(p) for p in prices], "--trim", "0.1")
        self.assertEqual(out["counts"]["used_sold"], 10)
        self.assertEqual(out["sold"]["trimmed_mean"], 14.5)
        self.assertEqual(out["sold"]["mean"], 14.8)
        self.assertEqual(out["bands"]["recommended"]["value"], 14.5)  # median, also 14.5

    def test_recommended_band_is_median_not_mean(self):
        # With 3-9 comps the 10% trim drops nothing, so a mean would be dragged by one
        # high sale; the recommended band must use the median.
        out = self.ok([comp(p) for p in (10, 20, 90)])
        self.assertEqual(out["sold"]["mean"], 40)
        self.assertEqual(out["sold"]["median"], 20)
        self.assertEqual(out["bands"]["recommended"]["value"], 20)

    def test_trim_zero_equals_mean(self):
        out = self.ok([comp(p) for p in (10, 11, 12, 13, 100)], "--trim", "0")
        self.assertEqual(out["sold"]["trimmed_mean"], out["sold"]["mean"])

    def test_trim_default_small_n_drops_nothing(self):
        out = self.ok([comp(p) for p in (10, 20, 30)])
        self.assertEqual(out["sold"]["trimmed_mean"], 20)

    def test_rounding_two_decimals(self):
        out = self.ok([comp(10.005), comp(10.0), comp(10.01)])
        for k in ("min", "q1", "median", "q3", "max", "mean", "trimmed_mean"):
            self.assertEqual(out["sold"][k], round(out["sold"][k], 2))

    def test_empty_comps(self):
        out = self.ok([])
        self.assertIsNone(out["sold"])
        self.assertIsNone(out["active"])
        self.assertIsNone(out["bands"])
        self.assertIsNone(out["sell_through"])
        self.assertEqual(out["confidence"], "low")
        self.assertTrue(out["warnings"])

    def test_stdin(self):
        payload = json.dumps({"item": "x", "comps": [comp(10), comp(20), comp(30)]})
        code, out = self.stats(None, stdin=payload)
        self.assertEqual(code, 0)
        self.assertEqual(out["sold"]["n"], 3)

    def test_unicode_title_roundtrip(self):
        out = self.ok([comp(10, title="Café ☃ \U0001F600")], "--condition", "new")
        self.assertEqual(out["excluded"][0]["title"], "Café ☃ \U0001F600")


class TestConfidence(CompsBase):
    def test_levels(self):
        self.assertEqual(self.ok([comp(10), comp(11)])["confidence"], "low")
        self.assertEqual(self.ok([comp(10 + i) for i in range(3)])["confidence"], "medium")
        self.assertEqual(self.ok([comp(10 + i) for i in range(9)])["confidence"], "medium")
        self.assertEqual(self.ok([comp(100 + i) for i in range(10)])["confidence"], "high")


class TestExclusions(CompsBase):
    def reasons(self, out):
        return {e["index"]: e["reason"] for e in out["excluded"]}

    def test_invalid_price(self):
        out = self.ok([comp(0), comp(-5), comp(10)])
        self.assertEqual(self.reasons(out), {0: "invalid_price", 1: "invalid_price"})
        self.assertEqual(out["excluded"][0]["title"], "T0")
        self.assertEqual(out["counts"]["used_sold"], 1)

    def test_lot(self):
        out = self.ok([comp(50, is_lot=True), comp(10)])
        self.assertEqual(self.reasons(out), {0: "lot"})

    def test_for_parts_excluded_by_default(self):
        out = self.ok([comp(5, condition="for_parts"), comp(10)])
        self.assertEqual(self.reasons(out), {0: "for_parts"})

    def test_for_parts_excluded_when_other_condition_requested(self):
        out = self.ok([comp(5, condition="for_parts"), comp(10, condition="used")], "--condition", "used")
        self.assertEqual(self.reasons(out), {0: "for_parts"})

    def test_for_parts_kept_when_requested(self):
        out = self.ok([comp(5, condition="for_parts"), comp(10, condition="used")], "--condition", "for_parts")
        self.assertEqual(self.reasons(out), {1: "condition_mismatch"})
        self.assertEqual(out["sold"]["n"], 1)

    def test_condition_mismatch(self):
        out = self.ok([comp(10, condition="new"), comp(12, condition="used")], "--condition", "used")
        self.assertEqual(self.reasons(out), {0: "condition_mismatch"})

    def test_unknown_condition_kept(self):
        out = self.ok([comp(10, condition=None), comp(12, condition="used")], "--condition", "used")
        self.assertEqual(out["excluded"], [])
        self.assertEqual(out["sold"]["n"], 2)

    def test_no_condition_filter_keeps_all_known_conditions(self):
        out = self.ok([comp(10, condition="new"), comp(12, condition="used")])
        self.assertEqual(out["sold"]["n"], 2)

    def test_condition_normalised(self):
        out = self.ok([comp(10, condition="Open Box"), comp(12, condition="open-box"),
                       comp(14, condition="Pre-owned")], "--condition", "open_box")
        self.assertEqual(self.reasons(out), {2: "condition_mismatch"})
        out = self.ok([comp(10, condition="Pre-owned")], "--condition", "used")
        self.assertEqual(out["sold"]["n"], 1)

    def test_exclusion_order_first_reason_wins(self):
        out = self.ok([comp(-1, is_lot=True, condition="for_parts")])
        self.assertEqual(self.reasons(out), {0: "invalid_price"})
        out = self.ok([comp(10, is_lot=True, condition="for_parts")])
        self.assertEqual(self.reasons(out), {0: "lot"})

    def test_best_offer_goes_to_upper_bound_not_excluded(self):
        out = self.ok([comp(10), comp(20), comp(30), comp(99, best_offer_accepted=True, title="BO")])
        self.assertEqual(out["counts"]["upper_bound"], 1)
        self.assertEqual(out["counts"]["excluded"], 0)
        self.assertEqual(len(out["upper_bound"]), 1)
        self.assertEqual(out["upper_bound"][0]["index"], 3)
        self.assertEqual(out["upper_bound"][0]["title"], "BO")
        self.assertEqual(out["upper_bound"][0]["total"], 99)
        self.assertEqual(out["sold"]["n"], 3)
        self.assertEqual(out["sold"]["max"], 30)

    def test_include_best_offer_flag(self):
        out = self.ok([comp(10), comp(20), comp(99, best_offer_accepted=True)], "--include-best-offer")
        self.assertEqual(out["upper_bound"], [])
        self.assertEqual(out["sold"]["n"], 3)

    def test_best_offer_flag_ignored_for_active(self):
        out = self.ok([active(50, best_offer_accepted=True)])
        self.assertEqual(out["upper_bound"], [])
        self.assertEqual(out["active"]["n"], 1)

    def test_retail_reference_separated(self):
        out = self.ok([comp(10), comp(200, source="retail", status="active", title="MSRP", url="http://x")])
        self.assertEqual(out["counts"]["retail_reference"], 1)
        self.assertEqual(out["retail_reference"][0]["index"], 1)
        self.assertEqual(out["retail_reference"][0]["total"], 200)
        self.assertIsNone(out["active"])
        self.assertEqual(out["sold"]["n"], 1)

    def test_retail_after_best_offer_order(self):
        out = self.ok([comp(200, source="retail", best_offer_accepted=True)])
        self.assertEqual(out["counts"]["upper_bound"], 1)
        self.assertEqual(out["retail_reference"], [])

    def test_iqr_outlier_removed_when_n_ge_4(self):
        out = self.ok([comp(p) for p in (10, 11, 12, 13, 500)])
        self.assertEqual(self.reasons(out), {4: "outlier"})
        self.assertEqual(out["sold"]["n"], 4)

    def test_iqr_not_applied_below_4(self):
        out = self.ok([comp(p) for p in (10, 11, 500)])
        self.assertEqual(out["excluded"], [])

    def test_iqr_low_outlier(self):
        out = self.ok([comp(p) for p in (1, 100, 101, 102, 103)])
        self.assertEqual(self.reasons(out), {0: "outlier"})

    def test_iqr_per_group(self):
        sold = [comp(p) for p in (10, 11, 12, 13)]
        act = [active(p) for p in (100, 101, 102, 103, 900)]
        out = self.ok(sold + act)
        self.assertEqual(self.reasons(out), {8: "outlier"})
        self.assertEqual(out["sold"]["n"], 4)
        self.assertEqual(out["active"]["n"], 4)

    def test_iqr_applied_after_other_exclusions(self):
        # 4 real + lot + for_parts: outlier test on the 4 only, nothing else removed
        out = self.ok([comp(10), comp(11), comp(12), comp(13), comp(900, is_lot=True),
                       comp(1, condition="for_parts")])
        self.assertEqual(self.reasons(out), {4: "lot", 5: "for_parts"})

    def test_excluded_count(self):
        out = self.ok([comp(0), comp(10, is_lot=True), comp(5)])
        self.assertEqual(out["counts"]["excluded"], 2)
        self.assertEqual(out["counts"]["input"], 3)


class TestSellThroughAndBands(CompsBase):
    def test_sell_through_ebay_sources_only(self):
        comps = [comp(10), comp(11), comp(12), active(20), comp(13, source="mercari"),
                 active(30, source="facebook")]
        out = self.ok(comps)
        self.assertEqual(out["sell_through"], 0.75)

    def test_sell_through_counts_terapeak(self):
        out = self.ok([comp(10, source="terapeak"), active(20)])
        self.assertEqual(out["sell_through"], 0.5)

    def test_sell_through_null_without_ebay_comps(self):
        out = self.ok([comp(10, source="mercari")])
        self.assertIsNone(out["sell_through"])

    def test_sell_through_after_exclusions(self):
        out = self.ok([comp(10), active(20, is_lot=True)])
        self.assertEqual(out["sell_through"], 1.0)

    def test_active_fallback_bands_with_warning(self):
        out = self.ok([active(p) for p in (10, 20, 30)])
        self.assertIsNone(out["sold"])
        self.assertEqual(out["bands"]["quick"]["value"], 15)
        self.assertEqual(out["bands"]["recommended"]["value"], 20)
        self.assertEqual(out["bands"]["patient"]["value"], 25)
        self.assertTrue(any("active asking prices, which run high" in w for w in out["warnings"]))
        self.assertEqual(out["confidence"], "low")

    def test_sold_below_3_and_active_below_3_gives_null_bands(self):
        out = self.ok([comp(10), comp(20), active(30)])
        self.assertIsNone(out["bands"])
        self.assertTrue(out["warnings"])

    def test_few_sold_uses_active(self):
        out = self.ok([comp(10), comp(20)] + [active(p) for p in (50, 60, 70)])
        self.assertEqual(out["bands"]["recommended"]["value"], 60)
        self.assertTrue(any("active asking prices" in w for w in out["warnings"]))

    def test_active_below_recommended_warning(self):
        out = self.ok([comp(p) for p in (100, 110, 120)] + [active(p) for p in (50, 60, 70)])
        self.assertEqual(out["bands"]["recommended"]["value"], 110)
        self.assertTrue(any("active competition priced below recommended" in w for w in out["warnings"]))
        self.assertFalse(any("run high" in w for w in out["warnings"]))

    def test_no_competition_warning_when_active_higher(self):
        out = self.ok([comp(p) for p in (10, 11, 12)] + [active(p) for p in (50, 60, 70)])
        self.assertFalse(any("competition" in w for w in out["warnings"]))

    def test_rounded_values(self):
        out = self.ok([comp(p) for p in (19.2, 20.5, 21.8)])  # trimmed mean = 20.5
        self.assertEqual(out["bands"]["recommended"]["value"], 20.5)
        self.assertEqual(out["bands"]["recommended"]["rounded"], 20.99)
        self.assertEqual(out["bands"]["quick"]["rounded"], 19.99)  # q1 = 19.85 -> 20 - .01

    def test_rounded_floor_is_99_cents(self):
        out = self.ok([comp(0.2), comp(0.3), comp(0.4)])
        self.assertEqual(out["bands"]["recommended"]["rounded"], 0.99)


class TestValidation(CompsBase):
    def err(self, comps=None, raw=None, needle=None):
        code, out = self.stats(comps, raw=raw)
        self.assertEqual(code, 2, out)
        self.assertIn("error", out)
        if needle:
            self.assertIn(needle, out["message"])
        return out

    def test_bad_json(self):
        self.err(raw="{nope")

    def test_top_level_not_object(self):
        self.err(raw="[]")

    def test_comps_not_list(self):
        self.err(raw=json.dumps({"item": "x", "comps": {}}))

    def test_missing_comps(self):
        self.err(raw=json.dumps({"item": "x"}))

    def test_comp_not_object_names_index(self):
        self.err([comp(10), 5], needle="1")

    def test_bad_source_names_index(self):
        self.err([comp(10), comp(11, source="craigslist")], needle="comps[1]")

    def test_bad_status(self):
        self.err([comp(10, status="pending")], needle="comps[0]")

    def test_price_not_number(self):
        self.err([comp(10), comp(10), comp("12")], needle="comps[2]")

    def test_price_bool_rejected(self):
        self.err([comp(True)], needle="comps[0]")

    def test_price_nan_rejected(self):
        self.err(raw='{"item":"x","comps":[{"source":"ebay_sold","status":"sold","price":NaN}]}',
                 needle="comps[0]")

    def test_missing_price(self):
        c = comp(10)
        del c["price"]
        self.err([c], needle="comps[0]")

    def test_bad_shipping(self):
        self.err([comp(10, shipping="free")], needle="comps[0]")
        self.err([comp(10, shipping=-3)], needle="comps[0]")

    def test_bad_date(self):
        self.err([comp(10, date="11/01/2026")], needle="comps[0]")
        self.err([comp(10, date="2026-13-45")], needle="comps[0]")

    def test_bad_bool_fields(self):
        self.err([comp(10, is_lot="yes")], needle="comps[0]")
        self.err([comp(10, best_offer_accepted=1)], needle="comps[0]")

    def test_bad_condition_type(self):
        self.err([comp(10, condition=5)], needle="comps[0]")

    def test_bad_cli_condition(self):
        code, out = self.stats([comp(10)], "--condition", "mint")
        self.assertEqual(code, 2)
        self.assertIn("error", out)

    def test_bad_trim(self):
        for t in ("-0.1", "0.5", "abc"):
            code, out = self.stats([comp(10)], "--trim", t)
            self.assertEqual(code, 2, t)
            self.assertIn("error", out)

    def test_missing_file(self):
        p = subprocess.run([sys.executable, str(COMPS_SCRIPT), "stats", "--file", str(self.tmp / "none.json")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("error", json.loads(p.stdout))

    def test_optional_fields_may_be_omitted(self):
        c = {"source": "ebay_sold", "status": "sold", "price": 10}
        out = self.ok([c, dict(c, price=11), dict(c, price=12)])
        self.assertEqual(out["sold"]["n"], 3)


class TestEbayConditionNames(CompsBase):
    GROUPS = {
        "new": ["New", "Brand New", "New with tags", "New with box", "NEW"],
        "open_box": ["New other (see details)", "New without tags", "New without box",
                     "New with defects", "Open box", "open-box"],
        "refurbished": ["Certified - Refurbished", "Excellent - Refurbished", "Very Good - Refurbished",
                        "Good - Refurbished", "Seller refurbished", "Manufacturer refurbished", "Refurbished"],
        "used": ["Used", "Pre-owned", "Like New", "Very Good", "Good", "Acceptable"],
    }

    def test_every_listed_name_matches_its_group(self):
        for group, names in self.GROUPS.items():
            for name in names:
                out = self.ok([comp(10, condition=name)], "--condition", group)
                self.assertEqual(out["excluded"], [], (group, name))
                self.assertEqual(out["sold"]["n"], 1, (group, name))
                self.assertFalse(any("condition" in w.lower() for w in out["warnings"]), (group, name))

    def test_names_do_not_match_other_groups(self):
        for group, names in self.GROUPS.items():
            other = "used" if group != "used" else "new"
            for name in names:
                out = self.ok([comp(10, condition=name)], "--condition", other)
                self.assertEqual([e["reason"] for e in out["excluded"]], ["condition_mismatch"], (group, name))

    def test_for_parts_names(self):
        for name in ("For parts or not working", "for parts", "FOR-PARTS"):
            out = self.ok([comp(10, condition=name)])
            self.assertEqual([e["reason"] for e in out["excluded"]], ["for_parts"], name)

    def test_unknown_condition_kept_with_warning_listing_it(self):
        out = self.ok([comp(10, condition="Mint-ish"), comp(11, condition="Mint-ish"),
                       comp(12, condition="Gently loved"), comp(13, condition="used")], "--condition", "used")
        self.assertEqual(out["excluded"], [])
        self.assertEqual(out["sold"]["n"], 4)
        warning = [w for w in out["warnings"] if "Mint-ish" in w]
        self.assertEqual(len(warning), 1)
        self.assertIn("Gently loved", warning[0])

    def test_unknown_condition_warns_without_filter_too(self):
        out = self.ok([comp(10, condition="Weird")])
        self.assertTrue(any("Weird" in w for w in out["warnings"]))


class TestNewWarnings(CompsBase):
    def test_majority_excluded_warning(self):
        out = self.ok([comp(10), comp(11, is_lot=True), comp(12, is_lot=True)])
        self.assertTrue(any("excluded" in w and "50%" in w for w in out["warnings"]))

    def test_exactly_half_excluded_no_warning(self):
        out = self.ok([comp(10), comp(11, is_lot=True)])
        self.assertFalse(any("50%" in w for w in out["warnings"]))

    def test_best_offer_and_retail_not_counted_as_excluded_for_warning(self):
        out = self.ok([comp(10), comp(11, best_offer_accepted=True), comp(12, source="retail")])
        self.assertFalse(any("50%" in w for w in out["warnings"]))

    def test_unknown_shipping_warning_counts_kept_comps(self):
        out = self.ok([comp(10, shipping=None), comp(11, shipping=None), comp(12, shipping=3),
                       comp(99, shipping=None, is_lot=True)])
        self.assertIn("2 comps have unknown shipping; totals may be understated", out["warnings"])

    def test_no_unknown_shipping_warning_when_all_known(self):
        out = self.ok([comp(10, shipping=0), comp(11, shipping=4)])
        self.assertFalse(any("unknown shipping" in w for w in out["warnings"]))


class TestLargeData(CompsBase):
    def test_ten_thousand_comps(self):
        comps = [comp(100 + (i % 50)) for i in range(10000)]
        out = self.ok(comps)
        self.assertEqual(out["sold"]["n"], 10000)
        self.assertEqual(out["confidence"], "high")


if __name__ == "__main__":
    unittest.main()
