import datetime
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
FEES_SCRIPT = SCRIPTS / "fees.py"
REAL_FEES = SCRIPTS.parent / "data" / "fees.json"


def run(*args, cwd=None):
    p = subprocess.run(
        [sys.executable, str(FEES_SCRIPT), *args],
        capture_output=True, text=True, cwd=cwd,
    )
    return p.returncode, json.loads(p.stdout)


class FeesTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.fees = json.loads(REAL_FEES.read_text())
        self.fees["last_verified"] = datetime.date.today().isoformat()
        for c in self.fees["categories"].values():
            c["verified"] = True
        self.fees_path = self.write_fees(self.fees)

    def write_fees(self, data, name="fees.json"):
        p = self.tmp / name
        p.write_text(json.dumps(data))
        return str(p)

    def net(self, *args, cwd=None):
        return run("net", "--fees-file", self.fees_path, *args, cwd=cwd or str(self.tmp))


class TestNetMath(FeesTestBase):
    def test_check_case(self):
        code, out = self.net("--price", "100", "--tax-rate", "0")
        self.assertEqual(code, 0)
        self.assertEqual(out["tax"], 0.0)
        self.assertEqual(out["fvf"], 13.60)
        self.assertEqual(out["order_fee"], 0.40)
        self.assertEqual(out["international_fee"], 0.0)
        self.assertEqual(out["promoted_fee"], 0.0)
        self.assertEqual(out["total_fees"], 14.00)
        self.assertEqual(out["payout"], 86.00)
        self.assertEqual(out["profit"], 86.00)
        self.assertEqual(out["margin_pct"], 86.0)
        self.assertFalse(out["store_rates_applied"])
        self.assertEqual(out["warnings"], [])

    def test_tax_in_fee_base_not_in_payout(self):
        code, out = self.net("--price", "100", "--shipping-charged", "10", "--tax-rate", "0.07")
        self.assertEqual(out["tax"], 7.70)
        # base = 117.70 -> fvf 16.0072 -> 16.01
        self.assertEqual(out["fvf"], 16.01)
        self.assertEqual(out["order_fee"], 0.40)
        self.assertEqual(out["total_fees"], 16.41)
        self.assertEqual(out["payout"], 110 - 16.41)

    def test_profit_and_margin(self):
        code, out = self.net("--price", "100", "--tax-rate", "0", "--shipping-cost", "8", "--item-cost", "20")
        self.assertEqual(out["profit"], 58.00)
        self.assertEqual(out["margin_pct"], 58.0)

    def test_negative_profit(self):
        code, out = self.net("--price", "20", "--tax-rate", "0", "--item-cost", "30")
        self.assertLess(out["profit"], 0)
        self.assertLess(out["margin_pct"], 0)

    def test_order_fee_threshold_boundary(self):
        _, at = self.net("--price", "10", "--tax-rate", "0")
        _, above = self.net("--price", "10.01", "--tax-rate", "0")
        self.assertEqual(at["order_fee"], 0.30)
        self.assertEqual(above["order_fee"], 0.40)

    def test_order_fee_uses_tax_inclusive_total(self):
        # 9.50 + 7% tax = 10.165 -> over threshold
        _, out = self.net("--price", "9.50", "--tax-rate", "0.07")
        self.assertEqual(out["order_fee"], 0.40)

    def test_tiered_fvf_above_cap(self):
        _, out = self.net("--price", "10000", "--tax-rate", "0")
        # 7500*0.136 + 2500*0.0235 = 1020 + 58.75
        self.assertEqual(out["fvf"], 1078.75)

    def test_international_fee(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--international")
        self.assertEqual(out["international_fee"], 1.65)
        self.assertEqual(out["total_fees"], 15.65)
        self.assertTrue(out["inputs"]["international"])

    def test_promoted_fee_and_assumption(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--promoted-rate", "0.05")
        self.assertEqual(out["promoted_fee"], 5.00)
        self.assertEqual(out["total_fees"], 19.00)
        self.assertTrue(any("romoted" in a for a in out["assumptions"]))

    def test_no_promoted_assumption_when_unused(self):
        _, out = self.net("--price", "100", "--tax-rate", "0")
        self.assertFalse(any("romoted" in a for a in out["assumptions"]))

    def test_rounding_half_up_to_cents(self):
        # 0.136 * 0.25 = 0.034 -> 0.03 ; 0.136*0.05=0.0068
        _, out = self.net("--price", "5.15", "--tax-rate", "0")
        self.assertEqual(out["fvf"], 0.70)  # 0.7004
        self.assertEqual(out["order_fee"], 0.30)

    def test_inputs_echoed(self):
        _, out = self.net("--price", "50", "--tax-rate", "0.05", "--category", "jewelry")
        self.assertEqual(out["inputs"]["price"], 50.0)
        self.assertEqual(out["inputs"]["category"], "jewelry")
        self.assertEqual(out["inputs"]["tax_rate"], 0.05)
        self.assertEqual(out["inputs"]["store"], "none")


class TestStoreAndCategory(FeesTestBase):
    def test_store_discount_applied(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--store", "basic")
        self.assertEqual(out["fvf"], 12.70)
        self.assertTrue(out["store_rates_applied"])

    def test_store_none_no_discount(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--store", "none")
        self.assertEqual(out["fvf"], 13.60)
        self.assertFalse(out["store_rates_applied"])

    def test_starter_treated_as_no_discount_with_warning(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--store", "starter")
        self.assertEqual(out["fvf"], 13.60)
        self.assertFalse(out["store_rates_applied"])
        self.assertTrue(any("starter" in w for w in out["warnings"]))

    def test_store_rate_unknown_falls_back_with_warning(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--store", "premium", "--category", "jewelry")
        self.assertEqual(out["fvf"], 15.00)
        self.assertFalse(out["store_rates_applied"])
        self.assertTrue(any("store rate" in w.lower() for w in out["warnings"]))

    def test_athletic_shoes_at_150_whole_amount_no_order_fee(self):
        _, out = self.net("--price", "150", "--tax-rate", "0", "--category", "athletic_shoes")
        self.assertEqual(out["fvf"], 12.00)
        self.assertEqual(out["order_fee"], 0.0)

    def test_athletic_shoes_200(self):
        _, out = self.net("--price", "200", "--tax-rate", "0", "--category", "athletic_shoes")
        self.assertEqual(out["fvf"], 16.00)
        self.assertEqual(out["order_fee"], 0.0)
        self.assertEqual(out["payout"], 184.00)

    def test_athletic_shoes_100(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--category", "athletic_shoes")
        self.assertEqual(out["fvf"], 13.60)
        self.assertEqual(out["order_fee"], 0.40)

    def test_athletic_shoes_just_below_150(self):
        _, out = self.net("--price", "149.99", "--tax-rate", "0", "--category", "athletic_shoes")
        self.assertEqual(out["fvf"], 20.40)  # 13.6% of 149.99 = 20.39864
        self.assertEqual(out["order_fee"], 0.40)

    def test_sub_cent_inputs_round_to_cents_before_bracket_choice(self):
        # 149.994 -> 149.99 (below 150: 13.6% + order fee); 149.995 -> 150.00 (8%, no order fee)
        _, low = self.net("--price", "149.994", "--tax-rate", "0", "--category", "athletic_shoes")
        _, high = self.net("--price", "149.995", "--tax-rate", "0", "--category", "athletic_shoes")
        self.assertEqual(low["inputs"]["price"], 149.99)
        self.assertEqual(low["order_fee"], 0.40)
        self.assertEqual(high["inputs"]["price"], 150.00)
        self.assertEqual(high["order_fee"], 0.0)

    def test_price_rounding_to_zero_is_error(self):
        code, out = self.net("--price", "0.004")
        self.assertEqual(code, 2)

    def test_athletic_shoes_threshold_uses_total_with_shipping_and_tax(self):
        # price 140 + ship 5 + 5% tax = 152.25 -> >= 150 bracket
        _, out = self.net("--price", "140", "--shipping-charged", "5", "--tax-rate", "0.05",
                          "--category", "athletic_shoes")
        self.assertEqual(out["fvf"], round(152.25 * 0.08, 2))
        self.assertEqual(out["order_fee"], 0.0)

    def test_jewelry_6000_whole_amount_lower_rate(self):
        _, out = self.net("--price", "6000", "--tax-rate", "0", "--category", "jewelry")
        self.assertEqual(out["fvf"], 540.00)
        self.assertEqual(out["order_fee"], 0.40)

    def test_jewelry_5000_boundary_is_inclusive(self):
        _, out = self.net("--price", "5000", "--tax-rate", "0", "--category", "jewelry")
        self.assertEqual(out["fvf"], 750.00)

    def test_jewelry_5000_01_drops_to_lower_rate(self):
        _, out = self.net("--price", "5000.01", "--tax-rate", "0", "--category", "jewelry")
        self.assertEqual(out["fvf"], 450.00)

    def test_watches_2000_marginal_three_tiers(self):
        _, out = self.net("--price", "2000", "--tax-rate", "0", "--category", "watches")
        self.assertEqual(out["fvf"], 215.00)  # 1000*0.15 + 1000*0.065

    def test_watches_above_7500(self):
        _, out = self.net("--price", "8000", "--tax-rate", "0", "--category", "watches")
        # 150 + 6500*0.065 + 500*0.03 = 150 + 422.5 + 15
        self.assertEqual(out["fvf"], 587.50)

    def test_books_media_rate(self):
        _, out = self.net("--price", "20", "--tax-rate", "0", "--category", "books_media")
        self.assertEqual(out["fvf"], 3.06)

    def test_trading_cards_ebay_worked_example(self):
        # eBay's example: $9,500 card + 6% tax = $10,070 order total.
        # 13.25% * 7500 = 993.75 ; 2.35% * 2570 = 60.395 -> FVF 1054.15 (half-up);
        # eBay's quoted $1,054.55 equals FVF + the $0.40 per-order fee.
        _, out = self.net("--price", "9500", "--tax-rate", "0.06", "--category", "trading_cards")
        self.assertEqual(out["tax"], 570.00)
        self.assertEqual(out["fvf"], 1054.15)
        self.assertEqual(out["order_fee"], 0.40)
        self.assertEqual(out["total_fees"], 1054.55)

    def test_old_category_key_removed(self):
        code, out = self.net("--price", "100", "--category", "sneakers_150_plus")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "unknown_category")

    def test_international_assumption_mentions_ebay_international_shipping(self):
        _, out = self.net("--price", "100", "--tax-rate", "0", "--international")
        self.assertTrue(any("International Shipping" in a for a in out["assumptions"]))

    def test_malformed_rate_spec_is_config_error(self):
        bad = json.loads(json.dumps(self.fees))
        bad["categories"]["default"]["no_store"] = {"type": "bogus"}
        path = self.write_fees(bad, "badspec.json")
        code, out = run("net", "--fees-file", path, "--price", "10", "--tax-rate", "0", cwd=str(self.tmp))
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "bad_fees_file")

    def test_unknown_category_error(self):
        code, out = self.net("--price", "100", "--category", "nope")
        self.assertEqual(code, 2)
        self.assertEqual(out["error"], "unknown_category")

    def test_unverified_category_warning(self):
        self.fees["categories"]["default"]["verified"] = False
        path = self.write_fees(self.fees, "f2.json")
        code, out = run("net", "--fees-file", path, "--price", "100", "--tax-rate", "0", cwd=str(self.tmp))
        self.assertTrue(any("unverified" in w.lower() for w in out["warnings"]))


class TestVerificationWarnings(FeesTestBase):
    def _warn(self, last_verified):
        self.fees["last_verified"] = last_verified
        path = self.write_fees(self.fees, "f3.json")
        _, out = run("net", "--fees-file", path, "--price", "100", "--tax-rate", "0", cwd=str(self.tmp))
        return out["warnings"]

    def test_null_last_verified(self):
        self.assertTrue(any("last_verified" in w for w in self._warn(None)))

    def test_stale_last_verified(self):
        old = (datetime.date.today() - datetime.timedelta(days=91)).isoformat()
        self.assertTrue(any("90 days" in w for w in self._warn(old)))

    def test_fresh_last_verified_boundary(self):
        d = (datetime.date.today() - datetime.timedelta(days=90)).isoformat()
        self.assertEqual(self._warn(d), [])

    def test_bad_date_string(self):
        self.assertTrue(any("last_verified" in w for w in self._warn("yesterday")))


class TestSellerConfig(FeesTestBase):
    def _cfg(self, data, name="seller.json"):
        p = self.tmp / name
        p.write_text(json.dumps(data))
        return str(p)

    def test_default_tax_assumed_with_warning(self):
        _, out = self.net("--price", "100")
        self.assertEqual(out["inputs"]["tax_rate"], 0.07)
        self.assertEqual(out["inputs"]["store"], "none")
        self.assertTrue(any("assumed 7% buyer sales tax" in w for w in out["warnings"]))

    def test_explicit_config_supplies_store_and_tax(self):
        cfg = self._cfg({"store_subscription": "basic", "est_buyer_sales_tax_rate": 0.0})
        _, out = self.net("--price", "100", "--seller-config", cfg)
        self.assertEqual(out["inputs"]["store"], "basic")
        self.assertEqual(out["inputs"]["tax_rate"], 0.0)
        self.assertEqual(out["fvf"], 12.70)
        self.assertFalse(any("assumed 7%" in w for w in out["warnings"]))

    def test_flags_override_config(self):
        cfg = self._cfg({"store_subscription": "basic", "est_buyer_sales_tax_rate": 0.1})
        _, out = self.net("--price", "100", "--seller-config", cfg, "--store", "none", "--tax-rate", "0")
        self.assertEqual(out["inputs"]["store"], "none")
        self.assertEqual(out["fvf"], 13.60)

    def test_cwd_seller_local_json_used(self):
        (self.tmp / "seller.local.json").write_text(
            json.dumps({"store_subscription": "premium", "est_buyer_sales_tax_rate": 0}))
        _, out = self.net("--price", "100")
        self.assertEqual(out["inputs"]["store"], "premium")

    def test_missing_explicit_config_is_error(self):
        code, out = self.net("--price", "100", "--seller-config", str(self.tmp / "missing.json"))
        self.assertEqual(code, 2)
        self.assertIn("error", out)

    def test_malformed_config_is_error(self):
        p = self.tmp / "bad.json"
        p.write_text("{not json")
        code, out = self.net("--price", "100", "--seller-config", str(p))
        self.assertEqual(code, 2)

    def test_invalid_store_in_config(self):
        cfg = self._cfg({"store_subscription": "gold"})
        code, out = self.net("--price", "100", "--seller-config", cfg)
        self.assertEqual(code, 2)

    def test_config_without_fields_still_assumes(self):
        cfg = self._cfg({"ship_from_zip": "00000"})
        _, out = self.net("--price", "100", "--seller-config", cfg)
        self.assertEqual(out["inputs"]["tax_rate"], 0.07)
        self.assertTrue(any("assumed 7%" in w for w in out["warnings"]))


class TestValidation(FeesTestBase):
    def _err(self, *args):
        code, out = self.net(*args)
        self.assertEqual(code, 2, out)
        self.assertIn("error", out)
        self.assertIn("message", out)
        return out

    def test_missing_price_is_json_error(self):
        self._err()

    def test_zero_price(self):
        self._err("--price", "0")

    def test_negative_price(self):
        self._err("--price", "-5")

    def test_non_numeric_price(self):
        self._err("--price", "abc")

    def test_nan_price(self):
        self._err("--price", "nan")

    def test_inf_price(self):
        self._err("--price", "inf")

    def test_negative_shipping(self):
        self._err("--price", "10", "--shipping-cost", "-1")

    def test_tax_rate_above_one(self):
        self._err("--price", "10", "--tax-rate", "7")

    def test_bad_store(self):
        self._err("--price", "10", "--store", "gold")

    def test_promoted_rate_out_of_range(self):
        self._err("--price", "10", "--promoted-rate", "1.5")

    def test_huge_numbers_are_bad_input_not_internal_error(self):
        for args in (["--price", "1e30"], ["--price", "1e400"], ["--price", "10", "--item-cost", "1e30"],
                     ["--price", "10", "--shipping-cost", "1e20"], ["--price", "inf"], ["--price", "nan"]):
            code, out = self.net(*args)
            self.assertEqual(code, 2, args)
            self.assertNotEqual(out["error"], "internal_error", args)

    def test_large_but_sane_price_ok(self):
        code, out = self.net("--price", "999999", "--tax-rate", "0")
        self.assertEqual(code, 0)

    def test_empty_explicit_seller_config_is_empty_object(self):
        p = self.tmp / "empty.json"
        p.write_text("")
        code, out = self.net("--price", "100", "--seller-config", str(p))
        self.assertEqual(code, 0)
        self.assertEqual(out["inputs"]["tax_rate"], 0.07)

    def test_whitespace_only_default_seller_config_ignored(self):
        (self.tmp / "seller.local.json").write_text("  \n")
        code, out = self.net("--price", "100")
        self.assertEqual(code, 0)

    def test_missing_fees_file(self):
        code, out = run("net", "--fees-file", str(self.tmp / "nope.json"), "--price", "10")
        self.assertEqual(code, 2)

    def test_malformed_fees_file(self):
        p = self.tmp / "bad.json"
        p.write_text("[]")
        code, out = run("net", "--fees-file", str(p), "--price", "10")
        self.assertEqual(code, 2)


class TestTable(FeesTestBase):
    def test_table_rows(self):
        code, out = run("table", "--fees-file", self.fees_path, "--prices", "80,100,120",
                        "--tax-rate", "0", cwd=str(self.tmp))
        self.assertEqual(code, 0)
        self.assertEqual([r["inputs"]["price"] for r in out["rows"]], [80.0, 100.0, 120.0])
        self.assertEqual(out["rows"][1]["payout"], 86.00)

    def test_table_passes_flags(self):
        _, out = run("table", "--fees-file", self.fees_path, "--prices", "100,200",
                     "--tax-rate", "0", "--store", "basic", "--item-cost", "10", cwd=str(self.tmp))
        self.assertEqual(out["rows"][0]["fvf"], 12.70)
        self.assertEqual(out["rows"][0]["profit"], round(100 - 12.70 - 0.40 - 10, 2))

    def test_table_bad_price_names_value(self):
        code, out = run("table", "--fees-file", self.fees_path, "--prices", "80,x",
                        "--tax-rate", "0", cwd=str(self.tmp))
        self.assertEqual(code, 2)

    def test_table_empty_prices(self):
        code, out = run("table", "--fees-file", self.fees_path, "--prices", "", cwd=str(self.tmp))
        self.assertEqual(code, 2)

    def test_table_tolerates_spaces(self):
        _, out = run("table", "--fees-file", self.fees_path, "--prices", "80, 100",
                     "--tax-rate", "0", cwd=str(self.tmp))
        self.assertEqual(len(out["rows"]), 2)


class TestCategoriesAndDefaults(FeesTestBase):
    def test_categories_listing(self):
        code, out = run("categories", "--fees-file", self.fees_path, cwd=str(self.tmp))
        self.assertEqual(code, 0)
        keys = [c["key"] for c in out["categories"]]
        self.assertIn("default", keys)
        self.assertIn("athletic_shoes", keys)
        self.assertEqual(set(out["categories"][0]), {"key", "label", "verified"})

    def test_shipped_fees_json_content(self):
        data = json.loads(REAL_FEES.read_text())
        datetime.date.fromisoformat(data["last_verified"])  # valid YYYY-MM-DD
        self.assertEqual(
            set(data["categories"]),
            {"default", "books_media", "trading_cards", "jewelry", "watches", "athletic_shoes"})
        self.assertIsNotNone(data["categories"]["default"]["store"])
        self.assertIsNone(data["categories"]["jewelry"]["store"])
        self.assertNotIn("starter", data["discounted_store_subscriptions"])
        self.assertEqual(data["international_fee_rate"], 0.0165)

    def test_default_fees_file_is_shipped_one(self):
        # no --fees-file: resolved relative to script, works from any cwd
        code, out = run("categories", cwd=str(self.tmp))
        self.assertEqual(code, 0)
        self.assertIn("default", [c["key"] for c in out["categories"]])

    def test_shipped_file_check_case(self):
        code, out = run("net", "--price", "100", "--tax-rate", "0", cwd=str(self.tmp))
        self.assertEqual(code, 0)
        self.assertEqual(out["fvf"], 13.60)
        self.assertEqual(out["order_fee"], 0.40)
        self.assertEqual(out["total_fees"], 14.00)
        self.assertEqual(out["payout"], 86.00)


if __name__ == "__main__":
    unittest.main()
