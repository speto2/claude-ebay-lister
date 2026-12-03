#!/usr/bin/env python3
"""Listing log: a CSV of what you listed and what it sold for.

Subcommands: add, sold, update, search, list. Default log: ./listings/log.csv
(override with --log PATH). Prints JSON to stdout.
Errors: {"error": code, "message": text}, exit 2 (bad input/config) or 3 (other).
"""
import argparse
import csv
import datetime
import json
import math
import os
import re
import sys
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

DEFAULT_LOG = os.path.join("listings", "log.csv")
COLUMNS = ["date_listed", "slug", "title", "category", "condition", "format", "list_price",
           "shipping_charged", "sold_price", "date_sold", "days_to_sell", "status", "notes"]
MONEY_COLUMNS = ("list_price", "shipping_charged", "sold_price")
FORMATS = ("fixed", "auction")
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


# ---------- validation ----------

def parse_money(text, name, positive=False):
    try:
        value = float(text)
    except (TypeError, ValueError):
        raise ToolError("bad_arguments", "%s must be a number, got %r" % (name, text))
    if not math.isfinite(value):
        raise ToolError("bad_arguments", "%s must be a finite number, got %r" % (name, text))
    if positive and value <= 0:
        raise ToolError("bad_arguments", "%s must be greater than 0, got %s" % (name, text))
    if value < 0:
        raise ToolError("bad_arguments", "%s must be >= 0, got %s" % (name, text))
    return Decimal(repr(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_date(text, name):
    if text is None:
        return datetime.date.today()
    if DATE_RE.match(text):
        try:
            return datetime.date.fromisoformat(text)
        except ValueError:
            pass
    raise ToolError("bad_arguments", "%s must be a real date in YYYY-MM-DD form, got %r" % (name, text))


def safe_text(value):
    """Neutralise spreadsheet formula injection: prefix a leading = + - @ with a single quote."""
    if value and value[0] in "=+-@":
        return "'" + value
    return value


def require_text(value, name):
    value = (value or "").strip()
    if not value:
        raise ToolError("bad_arguments", "%s must not be empty" % name)
    return value


# ---------- storage ----------

def atomic_write(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".log-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(path))
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def load_rows(path, create=True):
    """Read all rows. A missing or empty file yields no rows; with create=True it also gets a header."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        if create:
            atomic_write(path, [])
        return []
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != COLUMNS:
                raise ToolError("bad_log_header", "log header does not match the expected columns (%s): %s"
                                % (",".join(COLUMNS), path))
            return [{c: (r.get(c) or "") for c in COLUMNS} for r in reader]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise ToolError("log_unreadable", "cannot read log %s: %s" % (path, exc), 3)


def public_row(row):
    out = dict(row)
    for col in MONEY_COLUMNS:
        try:
            out[col] = float(row[col]) if row[col] != "" else None
        except ValueError:
            out[col] = None
    try:
        out["days_to_sell"] = int(row["days_to_sell"]) if row["days_to_sell"] != "" else None
    except ValueError:
        out["days_to_sell"] = None
    return out


def find_row(rows, slug):
    key = slug.strip().lower()
    for row in rows:
        if row["slug"].lower() == key:
            return row
    raise ToolError("slug_not_found", "no log row with slug %r" % slug)


# ---------- commands ----------

def cmd_add(args):
    slug = require_text(args.slug, "--slug")
    title = require_text(args.title, "--title")
    list_price = parse_money(args.list_price, "--list-price", positive=True)
    shipping = parse_money(args.shipping_charged, "--shipping-charged")
    date = parse_date(args.date, "--date")
    rows = load_rows(args.log)
    if any(r["slug"].lower() == slug.lower() for r in rows):
        raise ToolError("slug_exists", "slug %r is already in the log; use 'update' or pick a new slug" % slug)
    row = {c: "" for c in COLUMNS}
    row.update({
        "date_listed": date.isoformat(), "slug": slug, "title": safe_text(title),
        "category": safe_text(args.category or ""), "condition": safe_text(args.condition or ""),
        "format": args.format, "list_price": "%.2f" % list_price,
        "shipping_charged": "%.2f" % shipping, "status": "listed", "notes": safe_text(args.notes or ""),
    })
    rows.append(row)
    atomic_write(args.log, rows)
    return {"row": public_row(row)}


def cmd_sold(args):
    price = parse_money(args.price, "--price", positive=True)
    date = parse_date(args.date, "--date")
    rows = load_rows(args.log)
    row = find_row(rows, args.slug)
    if row["status"] == "sold" and not args.force:
        raise ToolError("already_sold", "slug %r is already marked sold (%s for %s); pass --force to overwrite"
                        % (row["slug"], row["date_sold"], row["sold_price"]))
    try:
        listed = datetime.date.fromisoformat(row["date_listed"])
    except ValueError:
        raise ToolError("bad_log_row", "row %r has an invalid date_listed %r" % (row["slug"], row["date_listed"]))
    if date < listed:
        raise ToolError("bad_arguments", "--date %s is before date_listed %s" % (date.isoformat(), row["date_listed"]))
    row.update({"sold_price": "%.2f" % price, "date_sold": date.isoformat(),
                "days_to_sell": str((date - listed).days), "status": "sold"})
    atomic_write(args.log, rows)
    return {"row": public_row(row)}


def cmd_update(args):
    if args.list_price is None and args.status is None and args.notes is None:
        raise ToolError("bad_arguments", "update needs at least one of --list-price, --status, --notes")
    price = parse_money(args.list_price, "--list-price", positive=True) if args.list_price is not None else None
    rows = load_rows(args.log)
    row = find_row(rows, args.slug)
    if price is not None:
        row["list_price"] = "%.2f" % price
    if args.status is not None:
        row["status"] = args.status
    if args.notes is not None:
        row["notes"] = safe_text(args.notes)
    atomic_write(args.log, rows)
    return {"row": public_row(row)}


def cmd_search(args):
    words = args.q.lower().split()
    if not words:
        raise ToolError("bad_arguments", "--q must contain at least one word")
    matches = []
    for row in load_rows(args.log, create=False):
        haystack = " ".join((row["title"], row["category"], row["slug"])).lower()
        if all(w in haystack for w in words):
            matches.append(public_row(row))
    return {"rows": matches}


def cmd_list(args):
    rows = load_rows(args.log, create=False)
    if args.status:
        rows = [r for r in rows if r["status"] == args.status]
    return {"rows": [public_row(r) for r in rows]}


# ---------- CLI ----------

def build_parser():
    parser = JsonArgumentParser(description="Listing log (CSV)")
    sub = parser.add_subparsers(dest="command", parser_class=JsonArgumentParser)
    sub.required = True

    def new(name, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--log", default=DEFAULT_LOG, help="log path (default %s)" % DEFAULT_LOG)
        return p

    p = new("add", "record a new listing")
    p.add_argument("--slug", required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--category", default="")
    p.add_argument("--condition", default="")
    p.add_argument("--format", choices=FORMATS, default="fixed")
    p.add_argument("--list-price", required=True)
    p.add_argument("--shipping-charged", default="0")
    p.add_argument("--date", default=None, help="date listed, YYYY-MM-DD (default today)")
    p.add_argument("--notes", default="")
    p.set_defaults(func=cmd_add)

    p = new("sold", "mark a listing sold")
    p.add_argument("--slug", required=True)
    p.add_argument("--price", required=True)
    p.add_argument("--date", default=None, help="date sold, YYYY-MM-DD (default today)")
    p.add_argument("--force", action="store_true", help="overwrite an already-sold row")
    p.set_defaults(func=cmd_sold)

    p = new("update", "change list price, status or notes")
    p.add_argument("--slug", required=True)
    p.add_argument("--list-price", default=None)
    p.add_argument("--status", choices=("listed", "ended"), default=None)
    p.add_argument("--notes", default=None)
    p.set_defaults(func=cmd_update)

    p = new("search", "find rows where every word appears in title, category or slug")
    p.add_argument("--q", required=True)
    p.set_defaults(func=cmd_search)

    p = new("list", "list rows, optionally by status")
    p.add_argument("--status", choices=("listed", "sold", "ended"), default=None)
    p.set_defaults(func=cmd_list)
    return parser


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        print(json.dumps(args.func(args), indent=2))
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
