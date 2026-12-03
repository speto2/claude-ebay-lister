#!/usr/bin/env python3
"""Thin eBay Browse + Taxonomy API client (stdlib only, Python 3.9+).

Used by the ebay-lister skill to find comparable listings, pick a category,
list required item specifics and mine competitor listings. Every subcommand
prints JSON to stdout. Errors print {"error": "<code>", "message": "..."}
and exit nonzero: 2 = bad input / missing config, 3 = upstream/network error.

Configuration (process env first, then ./.env, or --env-file PATH):
    EBAY_CLIENT_ID, EBAY_CLIENT_SECRET   required (copy .env.example to .env)
    EBAY_ENV          production (default) | sandbox
    EBAY_MARKETPLACE  default EBAY_US
    EBAY_CACHE_DIR    optional; default ./.cache (token + category tree cache)

Without credentials the skill can still work in browser-only mode.

Usage examples (run from the project root):
    python3 .claude/skills/ebay-lister/scripts/ebay_api.py check
    python3 .claude/skills/ebay-lister/scripts/ebay_api.py search --q "canon ef 50mm f1.8" \
        --condition used --buying fixed --price-min 40 --limit 50 --zip 00000
    python3 .claude/skills/ebay-lister/scripts/ebay_api.py search --gtin 0013803123456
    python3 .claude/skills/ebay-lister/scripts/ebay_api.py categories --q "camera lens"
    python3 .claude/skills/ebay-lister/scripts/ebay_api.py aspects --category-id 3323
    python3 .claude/skills/ebay-lister/scripts/ebay_api.py item --id "v1|1234567890|0"

The client secret and access token are never printed. Seller usernames/IDs
are never emitted (output is built from a whitelist of fields).
"""
import argparse
import base64
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

EXIT_BAD_INPUT = 2
EXIT_UPSTREAM = 3

BASE_URLS = {
    "production": "https://api.ebay.com",
    "sandbox": "https://api.sandbox.ebay.com",
}
OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"
TOKEN_PATH = "/identity/v1/oauth2/token"
TOKEN_MIN_REMAINING = 300  # seconds; refresh when less than 5 min left
HTTP_TIMEOUT = 30

# Browse `conditionIds` filter values (pipe-joined in the filter).
CONDITION_IDS = {
    "new": ["1000"],
    "open_box": ["1500"],
    # 2000 certified refurb, 2010/2020/2030 excellent/very good/good refurb,
    # 2500 seller refurbished.
    "refurbished": ["2000", "2010", "2020", "2030", "2500"],
    # 3000 Used; 4000-6000 are the Very Good/Good/Acceptable grades used by
    # books, media and a few other categories.
    "used": ["3000", "4000", "5000", "6000"],
    "for_parts": ["7000"],
}
BUYING_OPTIONS = {
    "fixed": ["FIXED_PRICE"],
    "auction": ["AUCTION"],
    "all": ["FIXED_PRICE", "AUCTION"],
}
SORT_VALUES = {"best": None, "price_asc": "price", "price_desc": "-price",
               "newest": "newlyListed"}

MISSING_CREDS_MSG = (
    "EBAY_CLIENT_ID and EBAY_CLIENT_SECRET are not set. Copy .env.example to "
    ".env and fill in your eBay developer keys (https://developer.ebay.com/my/keys), "
    "or export them in your shell. The skill can still work in browser-only mode "
    "without API keys."
)


class ApiError(Exception):
    def __init__(self, code, message, exit_code=EXIT_UPSTREAM):
        super().__init__(message)
        self.code = code
        self.message = message
        self.exit_code = exit_code


# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

def parse_env_text(text):
    """Parse simple KEY=VALUE lines. Skips blanks and # comments, strips quotes."""
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            out[key] = value
    return out


def read_env_file(path):
    """Read and parse an env file; unreadable/undecodable -> exit 2 bad_input."""
    try:
        return parse_env_text(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ApiError("bad_input", "cannot read env file %s (%s)"
                       % (path, type(exc).__name__), EXIT_BAD_INPUT)


def load_env(env_file=None, environ=None):
    """Return config dict. Process env wins over the .env file."""
    environ = os.environ if environ is None else environ
    file_vars = {}
    if env_file:
        path = Path(env_file)
        if not path.is_file():
            raise ApiError("bad_input", "env file not found: %s" % env_file,
                           EXIT_BAD_INPUT)
        file_vars = read_env_file(path)
    else:
        path = Path.cwd() / ".env"
        if path.is_file():
            file_vars = read_env_file(path)
    cfg = {}
    for key in ("EBAY_CLIENT_ID", "EBAY_CLIENT_SECRET", "EBAY_ENV",
                "EBAY_MARKETPLACE", "EBAY_CACHE_DIR"):
        val = environ.get(key) or file_vars.get(key) or ""
        cfg[key] = val.strip()
    cfg["EBAY_ENV"] = (cfg["EBAY_ENV"] or "production").lower()
    cfg["EBAY_MARKETPLACE"] = cfg["EBAY_MARKETPLACE"] or "EBAY_US"
    return cfg


def validate_config(cfg):
    if not cfg.get("EBAY_CLIENT_ID") or not cfg.get("EBAY_CLIENT_SECRET"):
        raise ApiError("missing_credentials", MISSING_CREDS_MSG, EXIT_BAD_INPUT)
    if cfg["EBAY_ENV"] not in BASE_URLS:
        raise ApiError("bad_input", "EBAY_ENV must be production or sandbox",
                       EXIT_BAD_INPUT)


# --------------------------------------------------------------------------
# Small file helpers (cache, mode 0700 dir / 0600 files)
# --------------------------------------------------------------------------

def cache_dir_for(cfg):
    if cfg.get("EBAY_CACHE_DIR"):
        return Path(cfg["EBAY_CACHE_DIR"])
    return Path.cwd() / ".cache"


def read_json_file(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_private_json(directory, name, data):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    path = directory / name
    # Create a fresh 0600 temp file (O_EXCL: never follows a planted symlink),
    # then atomically replace the target (a symlink at `path` is replaced, not followed).
    tmp = directory / ("%s.%d.%s.tmp" % (name, os.getpid(), os.urandom(4).hex()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise


def try_write_private_json(directory, name, data):
    """Best-effort cache write: a read-only/unwritable cache must not break a call."""
    try:
        write_private_json(directory, name, data)
    except OSError:
        pass


# --------------------------------------------------------------------------
# HTTP + auth
# --------------------------------------------------------------------------

def client_id_hash(client_id):
    return hashlib.sha256(client_id.encode("utf-8")).hexdigest()[:16]


def http_request(method, url, headers=None, body=None):
    """Return (status, parsed_json_or_None). Raises ApiError on network failure."""
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=headers or {},
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            status = resp.getcode()
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        status = exc.code
        try:
            raw = exc.read()
        except Exception:
            raw = b""
    except (urllib.error.URLError, OSError) as exc:
        raise ApiError("network_error", "could not reach eBay: %s" % exc)
    try:
        parsed = json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        parsed = None
    return status, parsed


def error_message(payload, status):
    """Extract a readable message from an eBay error payload."""
    if isinstance(payload, dict):
        errs = payload.get("errors")
        if isinstance(errs, list) and errs and isinstance(errs[0], dict):
            msg = errs[0].get("message") or errs[0].get("longMessage")
            if msg:
                return "HTTP %s: %s" % (status, msg)
        if payload.get("error_description"):
            return "HTTP %s: %s" % (status, payload["error_description"])
        if payload.get("error"):
            return "HTTP %s: %s" % (status, payload["error"])
    return "HTTP %s from eBay" % status


class EbayClient:
    def __init__(self, cfg, cache_dir=None):
        self.cfg = cfg
        self.env = cfg["EBAY_ENV"]
        self.marketplace = cfg["EBAY_MARKETPLACE"]
        self.base = BASE_URLS[self.env]
        self.cache_dir = Path(cache_dir) if cache_dir else cache_dir_for(cfg)
        self.token_from_cache = False
        self._token = None

    # -- token -----------------------------------------------------------
    def _token_file(self):
        return self.cache_dir / "ebay_token.json"

    def _cached_token(self, now):
        data = read_json_file(self._token_file())
        if not isinstance(data, dict):
            return None
        if data.get("env") != self.env:
            return None
        if data.get("client_id_hash") != client_id_hash(self.cfg["EBAY_CLIENT_ID"]):
            return None
        try:
            if float(data["expires_at"]) - now <= TOKEN_MIN_REMAINING:
                return None
        except (KeyError, TypeError, ValueError):
            return None
        return data.get("access_token") or None

    def _mint_token(self, now):
        creds = "%s:%s" % (self.cfg["EBAY_CLIENT_ID"], self.cfg["EBAY_CLIENT_SECRET"])
        headers = {
            "Authorization": "Basic " + base64.b64encode(creds.encode("utf-8")).decode("ascii"),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        body = urllib.parse.urlencode(
            {"grant_type": "client_credentials", "scope": OAUTH_SCOPE})
        status, payload = http_request("POST", self.base + TOKEN_PATH, headers, body)
        if status != 200 or not isinstance(payload, dict) or not payload.get("access_token"):
            raise ApiError("auth_failed",
                           "token request failed (%s). Check EBAY_CLIENT_ID / "
                           "EBAY_CLIENT_SECRET and EBAY_ENV."
                           % error_message(payload, status))
        token = payload["access_token"]
        try:
            ttl = int(payload.get("expires_in", 7200))
        except (TypeError, ValueError):
            ttl = 7200
        try_write_private_json(self.cache_dir, "ebay_token.json", {
            "access_token": token,
            "expires_at": now + ttl,
            "env": self.env,
            "client_id_hash": client_id_hash(self.cfg["EBAY_CLIENT_ID"]),
        })
        return token

    def get_token(self, force=False):
        now = time.time()
        if not force:
            if self._token:
                return self._token
            cached = self._cached_token(now)
            if cached:
                self.token_from_cache = True
                self._token = cached
                return cached
        self.token_from_cache = False
        self._token = self._mint_token(now)
        return self._token

    # -- API calls ---------------------------------------------------------
    def api_get(self, path, params=None, extra_headers=None):
        url = self.base + path
        if params:
            query = urllib.parse.urlencode(
                {k: v for k, v in params.items() if v is not None},
                quote_via=urllib.parse.quote)
            if query:
                url += "?" + query
        for attempt in (0, 1):
            headers = {
                "Authorization": "Bearer " + self.get_token(force=(attempt == 1)),
                "Accept": "application/json",
                "X-EBAY-C-MARKETPLACE-ID": self.marketplace,
            }
            headers.update(extra_headers or {})
            status, payload = http_request("GET", url, headers)
            if status == 401 and attempt == 0:
                continue
            break
        if status != 200:
            raise ApiError("api_error", error_message(payload, status))
        if not isinstance(payload, dict):
            raise ApiError("api_error", "empty or non-JSON response from eBay")
        return payload


# --------------------------------------------------------------------------
# search
# --------------------------------------------------------------------------

def build_filter(condition=None, buying="all", price_min=None, price_max=None,
                 currency="USD"):
    """Build the Browse `filter` string. buyingOptions is always included."""
    if buying not in BUYING_OPTIONS:
        raise ApiError("bad_input", "buying must be fixed|auction|all", EXIT_BAD_INPUT)
    parts = ["buyingOptions:{%s}" % "|".join(BUYING_OPTIONS[buying])]
    if condition:
        if condition not in CONDITION_IDS:
            raise ApiError("bad_input", "condition must be one of: %s"
                           % ", ".join(CONDITION_IDS), EXIT_BAD_INPUT)
        parts.append("conditionIds:{%s}" % "|".join(CONDITION_IDS[condition]))
    if price_min is not None or price_max is not None:
        if (price_min is not None and price_max is not None
                and float(price_min) > float(price_max)):
            raise ApiError("bad_input", "--price-min is greater than --price-max",
                           EXIT_BAD_INPUT)
        lo = "" if price_min is None else _num(price_min)
        hi = "" if price_max is None else _num(price_max)
        parts.append("price:[%s..%s]" % (lo, hi))
        parts.append("priceCurrency:%s" % currency)
    return ",".join(parts)


def _num(value):
    f = float(value)
    if not math.isfinite(f) or f < 0:
        raise ApiError("bad_input", "price bounds must be finite and >= 0",
                       EXIT_BAD_INPUT)
    return str(int(f)) if f == int(f) else repr(f)


def finite_float(text):
    """argparse type: a finite float (rejects nan/inf)."""
    try:
        f = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("not a number: %r" % text)
    if not math.isfinite(f):
        raise argparse.ArgumentTypeError("must be a finite number: %r" % text)
    return f


def to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def money(obj):
    """Float from an eBay {value, currency} object, or None."""
    return to_float(obj.get("value")) if isinstance(obj, dict) else None


def cheapest_shipping(item):
    """Cheapest shippingOptions cost; 0.0 when free; None when unknown."""
    costs = []
    for opt in item.get("shippingOptions") or []:
        if not isinstance(opt, dict):
            continue
        cost = money(opt.get("shippingCost"))
        if cost is None and str(opt.get("shippingCostType", "")).upper() == "FREE":
            cost = 0.0
        if cost is not None:
            costs.append(cost)
    return min(costs) if costs else None


def trim_item_summary(item):
    """Whitelist-only projection of an itemSummary (drops seller info)."""
    price = money(item.get("price"))
    shipping = cheapest_shipping(item)
    total = round(price + shipping, 2) if price is not None and shipping is not None else None
    price_obj = item.get("price") if isinstance(item.get("price"), dict) else {}
    image = item.get("image") if isinstance(item.get("image"), dict) else {}
    loc = item.get("itemLocation") if isinstance(item.get("itemLocation"), dict) else {}
    bid_count = item.get("bidCount")
    return {
        "item_id": item.get("itemId"),
        "title": item.get("title"),
        "price": price,
        "currency": price_obj.get("currency"),
        "shipping": shipping,
        "total_price": total,
        "condition": item.get("condition"),
        "condition_id": item.get("conditionId"),
        "buying_options": item.get("buyingOptions") or [],
        "bid_count": int(bid_count) if isinstance(bid_count, (int, float, str))
        and str(bid_count).isdigit() else None,
        "current_bid": money(item.get("currentBidPrice")),
        "url": item.get("itemWebUrl"),
        "image_url": image.get("imageUrl"),
        "item_location_country": loc.get("country"),
        "listed_at": item.get("itemCreationDate"),
    }


def enduser_ctx(zip_code, marketplace):
    suffix = marketplace.split("_")[-1]
    country = suffix if len(suffix) == 2 and suffix.isalpha() else "US"
    return "contextualLocation=country%%3D%s%%2Czip%%3D%s" % (
        country.upper(), urllib.parse.quote(str(zip_code), safe=""))


def cmd_search(client, args):
    if not (args.q or args.gtin or args.category_id):
        raise ApiError("bad_input", "provide at least one of --q, --gtin, --category-id",
                       EXIT_BAD_INPUT)
    if not 1 <= args.limit <= 200:
        raise ApiError("bad_input", "--limit must be 1..200", EXIT_BAD_INPUT)
    if args.offset < 0:
        raise ApiError("bad_input", "--offset must be >= 0", EXIT_BAD_INPUT)
    flt = build_filter(args.condition, args.buying, args.price_min, args.price_max,
                       args.currency)
    params = {
        "q": args.q, "gtin": args.gtin, "category_ids": args.category_id,
        "filter": flt, "limit": str(args.limit),
        "offset": str(args.offset) if args.offset else None,
        "sort": SORT_VALUES[args.sort],
    }
    headers = {}
    if args.zip:
        headers["X-EBAY-C-ENDUSERCTX"] = enduser_ctx(args.zip, client.marketplace)
    data = client.api_get("/buy/browse/v1/item_summary/search", params, headers)
    items = [trim_item_summary(i) for i in data.get("itemSummaries") or []
             if isinstance(i, dict)]
    used = {"q": args.q, "gtin": args.gtin, "category_id": args.category_id,
            "condition": args.condition, "buying": args.buying,
            "price_min": args.price_min, "price_max": args.price_max,
            "limit": args.limit, "offset": args.offset, "sort": args.sort,
            "zip": args.zip, "filter": flt}
    return {
        "query": {k: v for k, v in used.items() if v is not None},
        "total": data.get("total", len(items)),
        "count": len(items),
        "items": items,
    }


# --------------------------------------------------------------------------
# taxonomy
# --------------------------------------------------------------------------

def get_tree_id(client):
    path = client.cache_dir / "ebay_category_tree.json"
    cache = read_json_file(path)
    cache = cache if isinstance(cache, dict) else {}
    if cache.get(client.marketplace):
        return cache[client.marketplace]
    data = client.api_get("/commerce/taxonomy/v1/get_default_category_tree_id",
                          {"marketplace_id": client.marketplace})
    tree_id = data.get("categoryTreeId")
    if not tree_id:
        raise ApiError("api_error", "no categoryTreeId in eBay response")
    cache[client.marketplace] = str(tree_id)
    try_write_private_json(client.cache_dir, "ebay_category_tree.json", cache)
    return str(tree_id)


def build_category_path(suggestion):
    """'Root > Parent > Leaf' from categoryTreeNodeAncestors (+ the category)."""
    ancestors = [a for a in suggestion.get("categoryTreeNodeAncestors") or []
                 if isinstance(a, dict)]
    if all(isinstance(a.get("categoryTreeNodeLevel"), int) for a in ancestors):
        ancestors.sort(key=lambda a: a["categoryTreeNodeLevel"])
    names = [a.get("categoryName") for a in ancestors if a.get("categoryName")]
    leaf = (suggestion.get("category") or {}).get("categoryName")
    if leaf:
        names.append(leaf)
    return " > ".join(names)


def cmd_categories(client, args):
    if not args.q or not args.q.strip():
        raise ApiError("bad_input", "--q is required", EXIT_BAD_INPUT)
    tree_id = get_tree_id(client)
    data = client.api_get(
        "/commerce/taxonomy/v1/category_tree/%s/get_category_suggestions"
        % urllib.parse.quote(tree_id, safe=""), {"q": args.q})
    suggestions = []
    for s in data.get("categorySuggestions") or []:
        cat = s.get("category") or {}
        suggestions.append({"category_id": cat.get("categoryId"),
                            "name": cat.get("categoryName"),
                            "path": build_category_path(s)})
    return {"tree_id": tree_id, "suggestions": suggestions}


def trim_aspects(raw_aspects, max_values=30):
    """Trim taxonomy aspects; required first, then recommended, then others."""
    out = []
    for a in raw_aspects or []:
        c = a.get("aspectConstraint") or {}
        values = [v.get("localizedValue") for v in a.get("aspectValues") or []
                  if isinstance(v, dict) and v.get("localizedValue")]
        out.append({
            "name": a.get("localizedAspectName"),
            "required": bool(c.get("aspectRequired")),
            "usage": c.get("aspectUsage"),
            "mode": c.get("aspectMode"),
            "multi": c.get("itemToAspectCardinality") == "MULTI",
            "values": values[:max(0, max_values)],
        })
    rank = {"RECOMMENDED": 0, "OPTIONAL": 1}
    # sort() is stable, so eBay's order is kept within each group.
    out.sort(key=lambda x: (0 if x["required"] else 1, rank.get(x["usage"], 2)))
    return out


def cmd_aspects(client, args):
    if not str(args.category_id).strip().isdigit():
        raise ApiError("bad_input", "--category-id must be numeric", EXIT_BAD_INPUT)
    tree_id = get_tree_id(client)
    data = client.api_get(
        "/commerce/taxonomy/v1/category_tree/%s/get_item_aspects_for_category"
        % urllib.parse.quote(tree_id, safe=""), {"category_id": args.category_id})
    return {"category_id": str(args.category_id),
            "aspects": trim_aspects(data.get("aspects"), args.max_values)}


# --------------------------------------------------------------------------
# item
# --------------------------------------------------------------------------

def trim_item(item):
    aspects = {}
    for a in item.get("localizedAspects") or []:
        if isinstance(a, dict) and a.get("name"):
            aspects[a["name"]] = a.get("value")
    price = item.get("price") if isinstance(item.get("price"), dict) else {}
    urls = []
    main = (item.get("image") or {}).get("imageUrl")
    if main:
        urls.append(main)
    for img in item.get("additionalImages") or []:
        if isinstance(img, dict) and img.get("imageUrl") and img["imageUrl"] not in urls:
            urls.append(img["imageUrl"])
    return {
        "item_id": item.get("itemId"),
        "title": item.get("title"),
        "price": to_float(price.get("value")),
        "currency": price.get("currency"),
        "condition": item.get("condition"),
        "condition_description": item.get("conditionDescription"),
        "aspects": aspects,
        "short_description": item.get("shortDescription"),
        "url": item.get("itemWebUrl"),
        "image_urls": urls,
    }


def cmd_item(client, args):
    if not args.id or not args.id.strip():
        raise ApiError("bad_input", "--id is required", EXIT_BAD_INPUT)
    data = client.api_get("/buy/browse/v1/item/%s"
                          % urllib.parse.quote(args.id.strip(), safe=""))
    return trim_item(data)


def cmd_check(client, args):
    client.get_token()
    return {"ok": True, "env": client.env, "marketplace": client.marketplace,
            "token_cached": client.token_from_cache}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

class JsonArgumentParser(argparse.ArgumentParser):
    """Report usage errors as JSON on stdout with exit code 2."""

    def error(self, message):
        emit({"error": "bad_input", "message": message})
        sys.exit(EXIT_BAD_INPUT)


def build_parser():
    p = JsonArgumentParser(
        prog="ebay_api.py",
        description="eBay Browse/Taxonomy helper for the ebay-lister skill (JSON output).")
    p.add_argument("--env-file", help="path to a KEY=VALUE env file (default ./.env)")
    # Also accept --env-file after the subcommand. SUPPRESS keeps a value given
    # before the subcommand from being overwritten by the subparser's default.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--env-file", default=argparse.SUPPRESS,
                        help="path to a KEY=VALUE env file (default ./.env)")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("check", help="mint/validate an OAuth token", parents=[common])

    s = sub.add_parser("search", help="search active listings (Browse API)",
                       parents=[common])
    s.add_argument("--q")
    s.add_argument("--gtin")
    s.add_argument("--category-id")
    s.add_argument("--condition", choices=list(CONDITION_IDS))
    s.add_argument("--buying", choices=list(BUYING_OPTIONS), default="all")
    s.add_argument("--price-min", type=finite_float)
    s.add_argument("--price-max", type=finite_float)
    s.add_argument("--currency", default="USD")
    s.add_argument("--limit", type=int, default=50)
    s.add_argument("--offset", type=int, default=0)
    s.add_argument("--sort", choices=list(SORT_VALUES), default="best")
    s.add_argument("--zip", help="buyer ZIP so shipping costs reflect location")

    c = sub.add_parser("categories", help="suggest categories for a text query",
                       parents=[common])
    c.add_argument("--q", required=True)

    a = sub.add_parser("aspects", help="item specifics for a leaf category",
                       parents=[common])
    a.add_argument("--category-id", required=True)
    a.add_argument("--max-values", type=int, default=30)

    i = sub.add_parser("item", help="trimmed details of one listing",
                       parents=[common])
    i.add_argument("--id", required=True)
    return p


COMMANDS = {"check": cmd_check, "search": cmd_search, "categories": cmd_categories,
            "aspects": cmd_aspects, "item": cmd_item}


def emit(obj):
    sys.stdout.write(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def scrub(text, secrets):
    """Remove secrets/tokens and auth header material from a message."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "***")
    return text


def main(argv=None, environ=None):
    args = build_parser().parse_args(argv)
    cfg = None
    client = None
    try:
        cfg = load_env(args.env_file, environ)
        validate_config(cfg)
        client = EbayClient(cfg)
        emit(COMMANDS[args.command](client, args))
        return 0
    except ApiError as err:
        emit({"error": err.code, "message": scrub(err.message, _secrets(cfg, client))})
        return err.exit_code
    except Exception as exc:  # keep the JSON contract; never show a traceback
        detail = scrub(str(exc), _secrets(cfg, client))[:200]
        if any(w in detail.lower() for w in ("authorization", "bearer ", "basic ")):
            detail = "details withheld"
        msg = type(exc).__name__ + (": " + detail if detail else "")
        emit({"error": "internal_error", "message": msg})
        return EXIT_UPSTREAM


def _secrets(cfg, client):
    out = [(cfg or {}).get("EBAY_CLIENT_SECRET")]
    if client is not None:
        out.append(client._token)
        data = read_json_file(client._token_file())
        if isinstance(data, dict):
            out.append(data.get("access_token"))
    return out


if __name__ == "__main__":
    sys.exit(main())
