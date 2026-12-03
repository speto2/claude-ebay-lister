#!/usr/bin/env python3
"""eBay fee calculator: net payout and profit for a given sale price.

Subcommands: net, table, categories. Prints JSON to stdout.
Errors: {"error": code, "message": text}, exit 2 (bad input/config) or 3 (other).
Money is computed with Decimal, rounded half-up to cents per fee component, and
printed as floats with 2 decimals.
"""
import argparse
import datetime
import json
import math
import sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

DEFAULT_FEES_FILE = Path(__file__).resolve().parent.parent / "data" / "fees.json"
DEFAULT_SELLER_CONFIG = "seller.local.json"
STORE_CHOICES = ("none", "starter", "basic", "premium", "anchor", "enterprise")
ASSUMED_TAX_RATE = Decimal("0.07")
STALE_DAYS = 90
CENT = Decimal("0.01")
MAX_MONEY = 100000000  # 100 million; anything larger is a typo, not a sale


class ToolError(Exception):
    def __init__(self, code, message, exit_code=2):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


class JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise ToolError("bad_arguments", message)


# ---------- helpers ----------

def dec(value):
    return Decimal(str(value))


def cents(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def out_money(value):
    return float(cents(value))


def parse_number(text, name, minimum=None, maximum=None, positive=False):
    try:
        value = float(text)
    except (TypeError, ValueError):
        raise ToolError("bad_arguments", "%s must be a number, got %r" % (name, text))
    if math.isnan(value) or math.isinf(value):
        raise ToolError("bad_arguments", "%s must be a finite number, got %r" % (name, text))
    if positive and value <= 0:
        raise ToolError("bad_arguments", "%s must be greater than 0, got %s" % (name, text))
    if minimum is not None and value < minimum:
        raise ToolError("bad_arguments", "%s must be >= %s, got %s" % (name, minimum, text))
    if maximum is not None and value > maximum:
        hint = " (use a fraction, e.g. 0.07 for 7%)" if maximum == 1 else ""
        raise ToolError("bad_arguments", "%s must be <= %s%s, got %s" % (name, maximum, hint, text))
    return dec(value)


def parse_money(text, name, positive=False):
    """Money input: validated, then rounded half-up to cents (so bracket tests are cent-exact)."""
    value = cents(parse_number(text, name, minimum=0, maximum=MAX_MONEY))
    if positive and value <= 0:
        raise ToolError("bad_arguments", "%s must be at least 0.01, got %s" % (name, text))
    return value


def load_json_file(path, what):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise ToolError("file_not_found", "%s not found: %s" % (what, path))
    except (OSError, ValueError) as exc:
        raise ToolError("bad_json", "cannot read %s %s: %s" % (what, path, exc))


def load_fees(path):
    data = load_json_file(path, "fees file")
    if not isinstance(data, dict) or not isinstance(data.get("categories"), dict) \
            or not isinstance(data.get("per_order_fee"), dict):
        raise ToolError("bad_fees_file", "fees file must be an object with 'categories' and 'per_order_fee'")
    return data


def load_seller_config(path_arg):
    """Explicit path: must exist. No path: ./seller.local.json if present, else {}."""
    if path_arg is None:
        default = Path(DEFAULT_SELLER_CONFIG)
        if not default.is_file():
            return {}
        path = str(default)
    else:
        path = path_arg
    try:
        with open(path, "r", encoding="utf-8") as fh:
            text = fh.read()
    except FileNotFoundError:
        raise ToolError("file_not_found", "seller config not found: %s" % path)
    except (OSError, UnicodeDecodeError) as exc:
        raise ToolError("bad_json", "cannot read seller config %s: %s" % (path, exc))
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ToolError("bad_json", "cannot parse seller config %s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise ToolError("bad_seller_config", "seller config must be a JSON object: %s" % path)
    return data


def validate_rate_spec(spec, where):
    def bad(msg):
        raise ToolError("bad_fees_file", "%s: %s" % (where, msg))

    if not isinstance(spec, dict):
        bad("rate spec must be an object")
    kind = spec.get("type")
    if kind == "marginal":
        items, limit_key = spec.get("tiers"), "up_to"
    elif kind == "whole_amount":
        items, limit_key = spec.get("brackets"), "max_total"
    else:
        bad("unknown rate spec type %r (expected 'marginal' or 'whole_amount')" % (kind,))
    if not isinstance(items, list) or not items:
        bad("tiers/brackets must be a non-empty list")
    prev = None
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            bad("entry %d must be an object" % i)
        rate = item.get("rate")
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 <= rate <= 1:
            bad("entry %d has an invalid rate" % i)
        limit = item.get(limit_key)
        last = i == len(items) - 1
        if limit is None:
            if not last:
                bad("only the last entry may have a null %s" % limit_key)
        else:
            if isinstance(limit, bool) or not isinstance(limit, (int, float)) or limit < 0:
                bad("entry %d has an invalid %s" % (i, limit_key))
            if last:
                bad("the last entry must have %s null" % limit_key)
            if prev is not None and limit <= prev:
                bad("%s values must be strictly increasing" % limit_key)
            prev = limit
    return kind, items


def apply_rate_spec(spec, base, where):
    """Return (fvf, charges_per_order_fee)."""
    kind, items = validate_rate_spec(spec, where)
    if kind == "marginal":
        fee = Decimal(0)
        lower = Decimal(0)
        for tier in items:
            upper = None if tier["up_to"] is None else dec(tier["up_to"])
            top = base if upper is None else min(base, upper)
            if top > lower:
                fee += (top - lower) * dec(tier["rate"])
            if upper is None or base <= upper:
                break
            lower = upper
        return cents(fee), True
    for bracket in items:
        limit = bracket["max_total"]
        if limit is None or base <= dec(limit):
            return cents(base * dec(bracket["rate"])), bool(bracket.get("per_order_fee", True))
    raise ToolError("bad_fees_file", "%s: no bracket matched" % where)  # unreachable after validation


def verification_warnings(fees):
    last = fees.get("last_verified")
    if last is None:
        return ["fees.json last_verified is null: fee rates are not verified against eBay's fee page"]
    try:
        when = datetime.date.fromisoformat(str(last))
    except ValueError:
        return ["fees.json last_verified %r is not a valid YYYY-MM-DD date" % (last,)]
    age = (datetime.date.today() - when).days
    if age > STALE_DAYS:
        return ["fees.json last_verified is %d days old (more than %d days): re-check eBay's fee page"
                % (age, STALE_DAYS)]
    return []


# ---------- core ----------

def resolve_context(args):
    """Merge CLI flags with seller config into a context dict (shared by net/table)."""
    config = load_seller_config(args.seller_config)
    warnings = []
    assumptions = []

    if args.store is not None:
        store = args.store
    elif "store_subscription" in config:
        store = config["store_subscription"]
    else:
        store = "none"
        assumptions.append("store subscription assumed 'none' (no --store and no seller config value)")
    if store not in STORE_CHOICES:
        raise ToolError("bad_seller_config" if args.store is None else "bad_arguments",
                        "store must be one of %s, got %r" % (", ".join(STORE_CHOICES), store))

    if args.tax_rate is not None:
        tax_rate = parse_number(args.tax_rate, "--tax-rate", minimum=0, maximum=1)
    elif "est_buyer_sales_tax_rate" in config:
        tax_rate = parse_number(config["est_buyer_sales_tax_rate"], "est_buyer_sales_tax_rate",
                                minimum=0, maximum=1)
    else:
        tax_rate = ASSUMED_TAX_RATE
        warnings.append("assumed 7% buyer sales tax (no --tax-rate and no est_buyer_sales_tax_rate in seller config)")

    return {
        "store": store,
        "tax_rate": tax_rate,
        "warnings": warnings,
        "assumptions": assumptions,
        "shipping_charged": parse_money(args.shipping_charged, "--shipping-charged"),
        "shipping_cost": parse_money(args.shipping_cost, "--shipping-cost"),
        "item_cost": parse_money(args.item_cost, "--item-cost"),
        "promoted_rate": parse_number(args.promoted_rate, "--promoted-rate", minimum=0, maximum=1),
        "international": bool(args.international),
        "category": args.category,
    }


def compute_net(price, ctx, fees):
    warnings = list(ctx["warnings"])
    assumptions = list(ctx["assumptions"])
    warnings.extend(verification_warnings(fees))

    key = ctx["category"]
    categories = fees["categories"]
    if key not in categories:
        raise ToolError("unknown_category", "unknown category %r; run 'fees.py categories' (known: %s)"
                        % (key, ", ".join(sorted(categories))))
    category = categories[key]
    if not category.get("verified"):
        warnings.append("category %r rates are unverified" % key)

    store = ctx["store"]
    discounted = store in fees.get("discounted_store_subscriptions", [])
    spec = category.get("no_store")
    store_applied = False
    if discounted:
        if category.get("store") is not None:
            spec = category["store"]
            store_applied = True
        else:
            warnings.append("store rate for category %r is unknown; fell back to the no_store rate" % key)
    elif store == "starter":
        warnings.append("store 'starter': discount is unverified, no-store rates applied")

    ship_charged = ctx["shipping_charged"]
    tax = cents((price + ship_charged) * ctx["tax_rate"])
    base = price + ship_charged + tax

    fvf, charges_order_fee = apply_rate_spec(spec, base, "category %r" % key)

    po = fees["per_order_fee"]
    if charges_order_fee:
        order_fee = dec(po["at_or_below"]) if base <= dec(po["threshold"]) else dec(po["above"])
    else:
        order_fee = Decimal(0)

    intl_fee = Decimal(0)
    if ctx["international"]:
        intl_fee = cents(base * dec(fees["international_fee_rate"]))
        assumptions.append("international fee applied; it is not charged when using eBay International Shipping")

    promoted_fee = Decimal(0)
    if ctx["promoted_rate"] > 0:
        promoted_fee = cents(base * ctx["promoted_rate"])
        assumptions.append("promoted fee = promoted rate x fee base (price + shipping charged + tax); "
                           "eBay's actual promoted base is unverified")

    assumptions.append("sales tax is collected and remitted by eBay, so it is in the fee base but not in payout")
    assumptions.append("single-item order; one per-order fee")

    total_fees = fvf + order_fee + intl_fee + promoted_fee
    gross = price + ship_charged
    payout = gross - total_fees
    profit = payout - ctx["shipping_cost"] - ctx["item_cost"]
    margin = profit / gross * 100

    return {
        "inputs": {
            "price": out_money(price),
            "shipping_charged": out_money(ship_charged),
            "shipping_cost": out_money(ctx["shipping_cost"]),
            "item_cost": out_money(ctx["item_cost"]),
            "tax_rate": float(ctx["tax_rate"]),
            "store": store,
            "category": key,
            "promoted_rate": float(ctx["promoted_rate"]),
            "international": ctx["international"],
        },
        "tax": out_money(tax),
        "fvf": out_money(fvf),
        "order_fee": out_money(order_fee),
        "international_fee": out_money(intl_fee),
        "promoted_fee": out_money(promoted_fee),
        "total_fees": out_money(total_fees),
        "payout": out_money(payout),
        "profit": out_money(profit),
        "margin_pct": out_money(margin),
        "store_rates_applied": store_applied,
        "assumptions": assumptions,
        "warnings": warnings,
    }


# ---------- CLI ----------

def build_parser():
    parser = JsonArgumentParser(description="eBay fee calculator")
    sub = parser.add_subparsers(dest="command", parser_class=JsonArgumentParser)
    sub.required = True

    def common(p, with_price_flag):
        if with_price_flag:
            p.add_argument("--price", required=True, help="item sale price")
        else:
            p.add_argument("--prices", required=True, help="comma-separated prices, e.g. 80,100,120")
        p.add_argument("--shipping-charged", default="0", help="shipping the buyer pays (default 0)")
        p.add_argument("--shipping-cost", default="0", help="your actual shipping cost (default 0)")
        p.add_argument("--item-cost", default="0", help="what you paid for the item (default 0)")
        p.add_argument("--tax-rate", default=None, help="buyer sales tax as a fraction, e.g. 0.07")
        p.add_argument("--store", default=None, help="store subscription: " + "|".join(STORE_CHOICES))
        p.add_argument("--category", default="default", help="category key (see 'categories')")
        p.add_argument("--promoted-rate", default="0", help="Promoted Listings ad rate as a fraction")
        p.add_argument("--international", action="store_true", help="apply the international fee")
        p.add_argument("--seller-config", default=None, help="seller config JSON (default ./seller.local.json)")
        p.add_argument("--fees-file", default=str(DEFAULT_FEES_FILE), help="fee schedule JSON")

    common(sub.add_parser("net", help="net payout for one price"), True)
    common(sub.add_parser("table", help="net payout for several prices"), False)
    cat = sub.add_parser("categories", help="list fee categories")
    cat.add_argument("--fees-file", default=str(DEFAULT_FEES_FILE), help="fee schedule JSON")
    return parser


def run(args):
    fees = load_fees(args.fees_file)
    if args.command == "categories":
        return {"categories": [
            {"key": k, "label": v.get("label", k), "verified": bool(v.get("verified"))}
            for k, v in fees["categories"].items()
        ]}
    ctx = resolve_context(args)
    if args.command == "net":
        price = parse_money(args.price, "--price", positive=True)
        return compute_net(price, ctx, fees)
    parts = [p.strip() for p in args.prices.split(",") if p.strip()]
    if not parts:
        raise ToolError("bad_arguments", "--prices must list at least one price")
    prices = [parse_money(p, "price %r in --prices" % p, positive=True) for p in parts]
    return {"rows": [compute_net(p, ctx, fees) for p in prices]}


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        result = run(args)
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
