#!/usr/bin/env python3
"""Comparable-sales statistics for pricing an eBay listing.

Usage: comps.py stats --file PATH|- [--condition C] [--trim 0.1] [--include-best-offer]
Reads a JSON comps file, filters it, and prints stats, price bands and warnings as JSON.
Errors: {"error": code, "message": text}, exit 2 (bad input) or 3 (other).
"""
import argparse
import datetime
import json
import math
import re
import statistics
import sys
from decimal import Decimal, ROUND_HALF_UP

SOURCES = ("ebay_sold", "ebay_active", "terapeak", "mercari", "facebook", "swappa",
           "stockx", "discogs", "pricecharting", "tcgplayer", "retail", "other")
EBAY_SOURCES = ("ebay_sold", "ebay_active", "terapeak")
STATUSES = ("sold", "active")
CONDITIONS = ("new", "used", "open_box", "refurbished", "for_parts")
# eBay condition names (lowercased, punctuation collapsed to single spaces) -> canonical condition.
CONDITION_NAMES = {
    "new": "new", "brand new": "new", "new with tags": "new", "new with box": "new",
    "new other": "open_box", "new other see details": "open_box", "new without tags": "open_box",
    "new without box": "open_box", "new with defects": "open_box", "open box": "open_box",
    "certified refurbished": "refurbished", "excellent refurbished": "refurbished",
    "very good refurbished": "refurbished", "good refurbished": "refurbished",
    "seller refurbished": "refurbished", "manufacturer refurbished": "refurbished",
    "refurbished": "refurbished",
    "used": "used", "pre owned": "used", "preowned": "used", "like new": "used",
    "very good": "used", "good": "used", "acceptable": "used",
    "for parts or not working": "for_parts", "for parts": "for_parts", "parts or not working": "for_parts",
}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ToolError(Exception):
    def __init__(self, code, message, exit_code=2):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ToolError("bad_arguments", message)


def r2(x):
    return float(Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def normalise_condition(value):
    """Return (canonical, unknown_text). Blank/None -> (None, None); unrecognised -> (None, original text)."""
    if value is None or not value.strip():
        return None, None
    key = re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
    canonical = CONDITION_NAMES.get(key)
    if canonical is None:
        return None, value.strip()
    return canonical, None


# ---------- input ----------

def is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_comp(i, c):
    def bad(msg):
        raise ToolError("invalid_comp", "comps[%d]: %s" % (i, msg))

    if not isinstance(c, dict):
        bad("must be an object")
    if c.get("source") not in SOURCES:
        bad("source must be one of %s, got %r" % (", ".join(SOURCES), c.get("source")))
    if c.get("status") not in STATUSES:
        bad("status must be 'sold' or 'active', got %r" % (c.get("status"),))
    if not is_number(c.get("price")):
        bad("price must be a finite number, got %r" % (c.get("price"),))
    ship = c.get("shipping")
    if ship is not None and (not is_number(ship) or ship < 0):
        bad("shipping must be null or a number >= 0, got %r" % (ship,))
    cond = c.get("condition")
    if cond is not None and not isinstance(cond, str):
        bad("condition must be a string or null, got %r" % (cond,))
    date = c.get("date")
    if date is not None:
        ok = isinstance(date, str) and DATE_RE.match(date)
        if ok:
            try:
                datetime.date.fromisoformat(date)
            except ValueError:
                ok = False
        if not ok:
            bad("date must be YYYY-MM-DD or null, got %r" % (date,))
    for flag in ("best_offer_accepted", "is_lot"):
        if flag in c and not isinstance(c[flag], bool):
            bad("%s must be true or false, got %r" % (flag, c[flag]))
    for text_key in ("title", "url", "note"):
        if c.get(text_key) is not None and not isinstance(c[text_key], str):
            bad("%s must be a string or null" % text_key)


def parse_input(text):
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ToolError("bad_json", "input is not valid JSON: %s" % exc)
    if not isinstance(data, dict):
        raise ToolError("invalid_input", "input must be a JSON object with 'item' and 'comps'")
    if not isinstance(data.get("comps"), list):
        raise ToolError("invalid_input", "'comps' must be a list")
    if not isinstance(data.get("item", ""), str):
        raise ToolError("invalid_input", "'item' must be a string")
    for i, c in enumerate(data["comps"]):
        validate_comp(i, c)
    return data


def read_source(path):
    if path == "-":
        return sys.stdin.read()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except FileNotFoundError:
        raise ToolError("file_not_found", "comps file not found: %s" % path)
    except OSError as exc:
        raise ToolError("file_unreadable", "cannot read %s: %s" % (path, exc))


# ---------- stats ----------

def quartiles(values):
    if len(values) == 1:
        return values[0], values[0], values[0]
    return tuple(statistics.quantiles(values, n=4, method="inclusive"))


def group_stats(totals, trim):
    if not totals:
        return None
    data = sorted(totals)
    n = len(data)
    q1, med, q3 = quartiles(data)
    k = int(Decimal(n) * Decimal(str(trim)))
    middle = data[k:n - k] or data
    return {
        "n": n,
        "min": r2(data[0]),
        "q1": r2(q1),
        "median": r2(statistics.median(data)),
        "trimmed_mean": r2(statistics.fmean(middle)),
        "q3": r2(q3),
        "max": r2(data[-1]),
        "mean": r2(statistics.fmean(data)),
    }


def make_band(x):
    rounded = max(0.99, math.floor(x + 0.5) - 0.01)
    return {"value": r2(x), "rounded": r2(rounded)}


def entry(i, c, total):
    return {"index": i, "title": c.get("title") or "", "source": c["source"], "total": total,
            "url": c.get("url"), "note": c.get("note")}


def compute(data, condition=None, trim=0.1, include_best_offer=False):
    comps = data["comps"]
    excluded, upper_bound, retail = [], [], []
    kept = {"sold": [], "active": []}  # lists of (index, comp, total)

    def exclude(i, c, total, reason):
        excluded.append({"index": i, "title": c.get("title") or "", "reason": reason, "total": total})

    unknown_conditions = []
    for i, c in enumerate(comps):
        total = r2(c["price"] + (c.get("shipping") or 0))
        comp_cond, unknown = normalise_condition(c.get("condition"))
        if unknown is not None and unknown not in unknown_conditions:
            unknown_conditions.append(unknown)
        if c["price"] <= 0:
            exclude(i, c, total, "invalid_price")
        elif c.get("is_lot", False):
            exclude(i, c, total, "lot")
        elif comp_cond == "for_parts" and condition != "for_parts":
            exclude(i, c, total, "for_parts")
        elif condition is not None and comp_cond is not None and comp_cond != condition:
            exclude(i, c, total, "condition_mismatch")
        elif c["status"] == "sold" and c.get("best_offer_accepted", False) and not include_best_offer:
            upper_bound.append(entry(i, c, total))
        elif c["source"] == "retail":
            retail.append(entry(i, c, total))
        else:
            kept[c["status"]].append((i, c, total))

    # IQR outliers, per status group, only when the group has at least 4 comps.
    for status, items in kept.items():
        if len(items) >= 4:
            totals = sorted(t for _, _, t in items)
            q1, _, q3 = quartiles(totals)
            iqr = q3 - q1
            low, high = q1 - 1.5 * iqr, q3 + 1.5 * iqr
            survivors = []
            for i, c, t in items:
                if t < low or t > high:
                    exclude(i, c, t, "outlier")
                else:
                    survivors.append((i, c, t))
            kept[status] = survivors
    excluded.sort(key=lambda e: e["index"])

    sold_totals = [t for _, _, t in kept["sold"]]
    active_totals = [t for _, _, t in kept["active"]]
    sold = group_stats(sold_totals, trim)
    act = group_stats(active_totals, trim)
    sold_n, active_n = len(sold_totals), len(active_totals)

    ebay_sold = sum(1 for _, c, _ in kept["sold"] if c["source"] in EBAY_SOURCES)
    ebay_active = sum(1 for _, c, _ in kept["active"] if c["source"] in EBAY_SOURCES)
    sell_through = round(ebay_sold / (ebay_sold + ebay_active), 4) if ebay_sold + ebay_active else None

    confidence = "high" if sold_n >= 10 else "medium" if sold_n >= 3 else "low"

    warnings = []
    if unknown_conditions:
        warnings.append("unrecognised condition text kept without filtering: %s"
                        % ", ".join(repr(u) for u in unknown_conditions))
    if comps and len(excluded) / len(comps) > 0.5:
        warnings.append("more than 50%% of input comps were excluded (%d of %d); check the exclusion reasons"
                        % (len(excluded), len(comps)))
    unknown_ship = sum(1 for items in kept.values() for _, c, _ in items if c.get("shipping") is None)
    if unknown_ship:
        warnings.append("%d comps have unknown shipping; totals may be understated" % unknown_ship)
    bands = None
    if sold_n >= 3:
        bands = {"quick": make_band(sold["q1"]), "recommended": make_band(sold["median"]),
                 "patient": make_band(sold["q3"])}
        if active_n >= 3 and act["median"] < sold["median"]:
            warnings.append("active competition priced below recommended")
    elif active_n >= 3:
        bands = {"quick": make_band(act["q1"]), "recommended": make_band(act["median"]),
                 "patient": make_band(act["q3"])}
        warnings.append("no/few sold comps; bands based on active asking prices, which run high")
    else:
        warnings.append("not enough comps for price bands (need 3+ sold, or 3+ active as a fallback)")

    return {
        "item": data.get("item", ""),
        "counts": {"input": len(comps), "used_sold": sold_n, "used_active": active_n,
                   "excluded": len(excluded), "upper_bound": len(upper_bound),
                   "retail_reference": len(retail)},
        "sold": sold,
        "active": act,
        "upper_bound": upper_bound,
        "retail_reference": retail,
        "excluded": excluded,
        "sell_through": sell_through,
        "confidence": confidence,
        "bands": bands,
        "warnings": warnings,
    }


# ---------- CLI ----------

def build_parser():
    parser = JsonArgumentParser(description="Comparable-sales statistics")
    sub = parser.add_subparsers(dest="command", parser_class=JsonArgumentParser)
    sub.required = True
    p = sub.add_parser("stats", help="compute stats and price bands from a comps file")
    p.add_argument("--file", required=True, help="comps JSON path, or - for stdin")
    p.add_argument("--condition", choices=CONDITIONS, default=None, help="only keep this condition")
    p.add_argument("--trim", default="0.1", help="fraction trimmed from each end for trimmed_mean (0 to <0.5)")
    p.add_argument("--include-best-offer", action="store_true",
                   help="treat accepted best-offer sales as normal sold comps")
    return parser


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        try:
            trim = float(args.trim)
        except ValueError:
            raise ToolError("bad_arguments", "--trim must be a number, got %r" % args.trim)
        if not 0 <= trim < 0.5:
            raise ToolError("bad_arguments", "--trim must be >= 0 and < 0.5, got %s" % args.trim)
        data = parse_input(read_source(args.file))
        result = compute(data, args.condition, trim, args.include_best_offer)
        print(json.dumps(result, indent=2))
        return 0
    except ToolError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}))
        return exc.exit_code
    except SystemExit as exc:  # --help
        return exc.code if isinstance(exc.code, int) else 0
    except Exception as exc:  # pragma: no cover
        print(json.dumps({"error": "internal_error", "message": "%s: %s" % (type(exc).__name__, exc)}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
