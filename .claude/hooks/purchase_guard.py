#!/usr/bin/env python3
"""Purchase guard for the Claude in Chrome browser tools (project hook).

The ebay-lister skill must never buy, bid, make offers, pay, check out, post
listings, or message anyone. This hook enforces that for the
mcp__claude-in-chrome__* tools:

  pre   PreToolUse. Denies navigation to checkout, cart, payment, bid, offer,
        shipping-label and subscription pages. Denies clicks, typing, form
        input, uploads and page-changing JavaScript, except on read-only eBay
        pages (search, browse, Terapeak research). Denies any batch tool call
        that contains an interaction, because the hook cannot see which page
        each step of a batch lands on.
  post  PostToolUse. After a read-only call (navigate, screenshot, page read,
        read-only script), records each tab's current URL from the "Tab
        Context" block in the tool result, so "pre" knows which page a click
        acts on. After an interaction (click, typing, form input, page-changing
        script, batch), forgets that tab's URL: the page may still be loading,
        so the next interaction is denied until a read call refreshes it.

JavaScript network calls (fetch, XMLHttpRequest, sendBeacon, WebSocket) are
denied on every page.

Hook JSON arrives on stdin. "pre" fails closed: if it cannot tell what a call
does or which page it acts on, it denies. "post" never blocks.
"""
import json
import os
import re
import sys
import tempfile
from urllib.parse import urlsplit

# Tools that only read the browser state.
READ_ONLY_TOOLS = {
    "tabs_context_mcp", "tabs_context", "read_page", "get_page_text", "find",
    "read_console_messages", "read_network_requests", "gif_creator",
    "resize_window", "update_plan", "tabs_close_mcp", "switch_browser",
}
READ_ONLY_PREFIXES = ("read_", "get_", "list_")
# Tools whose only effect is navigation; their URLs are checked separately.
NAVIGATION_TOOLS = {"navigate", "tabs_create_mcp", "tabs_create"}
# Tools that always change something on the page.
INTERACTION_TOOLS = {"form_input", "upload_image", "file_upload"}
# computer-tool actions that do not change the page.
READ_ACTIONS = {
    "screenshot", "scroll", "scroll_to", "zoom", "hover", "wait",
    "mouse_move", "cursor_position",
}

EBAY_HOST = re.compile(r"(www\.)?ebay\.(com|ca|co\.uk|com\.au|de|fr|it|es|ie|at|ch|nl|be|pl)$")
# eBay pages where clicks and typing are allowed (read-only research pages).
READ_ONLY_EBAY_PATHS = ("/sch/", "/b/", "/sh/research")

MONEY_HOST_LABELS = {"pay", "payments", "checkout", "cart", "offer", "paypal", "bid", "bids"}
MONEY_SEGMENTS = {
    "checkout", "cart", "basket", "pay", "payment", "payments", "billing",
    "purchase", "buy", "buynow", "bin", "bid", "bids", "placebid", "makebid",
    "offer", "offers", "makeoffer", "bestoffer", "ship", "shippinglabel",
    "shipping-label", "printlabel", "label", "labels", "lbl", "subscribe",
    "subscription", "subscriptions", "promoted", "rxo",
}
MONEY_SEGMENT_PREFIXES = (
    "checkout", "payment", "purchase", "subscri", "makebid", "makeoffer",
    "placebid", "addtocart",
)
MONEY_QUERY = re.compile(
    r"makebid|makeoffer|placeoffer|placebid|bin(confirm|checkout)|addtocart|add_to_cart|checkout|buyitnow",
    re.I,
)

MUTATING_JS = re.compile(
    r"\.click\s*\(|\.submit\s*\(|requestSubmit|dispatchEvent"
    r"|new\s+(Mouse|Pointer|Keyboard|Input|Submit|Touch)Event"
    r"|\.(value|checked)\s*=(?!=)|innerHTML\s*=(?!=)|\.setAttribute\s*\("
    r"|\bfetch\s*\(|XMLHttpRequest|sendBeacon"
    r"|\blocation(\.href)?\s*=(?!=)|location\.(assign|replace)\s*\(|window\.open\s*\("
    r"|execCommand|\.focus\s*\(|\.(trigger|simulate)\s*\(",
    re.I,
)
NETWORK_JS = re.compile(
    r"\bfetch\s*\(|XMLHttpRequest|sendBeacon|new\s+Request\s*\(|WebSocket|EventSource",
    re.I,
)
PURCHASE_WORDS = re.compile(
    r"buy\s*it\s*now|buy\s*now|place\s*bid|confirm\s*and\s*pay|add\s*to\s*cart|check\s*out|checkout"
    r"|make\s*(an\s*)?offer|submit\s*offer|send\s*offer|pay\s*now|commit\s*to\s*buy|purchase"
    r"|binBtn|bidBtn|atcBtn|makeOffer|pay\.ebay|offer\.ebay|paypal",
    re.I,
)
URL_IN_TEXT = re.compile(r"https?://[^\s'\"`)]+", re.I)

GUARD = "Purchase guard (.claude/hooks/purchase_guard.py): "
POLICY = (
    " This project never buys, bids, makes offers, pays, checks out, posts listings,"
    " or messages anyone. If the task needs this step, stop and ask the user to do it."
)


def short_name(tool_name):
    return (tool_name or "").split("__")[-1]


def state_path(session_id):
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id or "no-session")
    return os.path.join(tempfile.gettempdir(), "claude-purchase-guard", safe + ".json")


def load_state(session_id):
    try:
        with open(state_path(session_id)) as f:
            data = json.load(f)
        if isinstance(data, dict):
            data.setdefault("tabs", {})
            return data
    except (OSError, ValueError):
        pass
    return {"tabs": {}, "last": None}


def save_state(session_id, state):
    path = state_path(session_id)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)


def walk_dicts(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk_dicts(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_dicts(v)


def walk_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from walk_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk_strings(v)


def split_url(url):
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, re.I):
        if not re.match(r"^[\w-]+(\.[\w-]+)+(/|$)", url):
            return None  # "back", "forward", relative paths: not a URL
        url = "https://" + url
    try:
        return urlsplit(url)
    except ValueError:
        return None


def is_money_url(url):
    u = split_url(url)
    if u is None:
        return False
    host = (u.hostname or "").lower()
    if set(host.split(".")) & MONEY_HOST_LABELS:
        return True
    path = u.path.lower()
    for seg in path.split("/"):
        if seg in MONEY_SEGMENTS or seg.startswith(MONEY_SEGMENT_PREFIXES):
            return True
    if not path.startswith("/sch/") and MONEY_QUERY.search(u.query or ""):
        return True
    return False


def is_read_only_page(url):
    if not url:
        return False
    u = split_url(url)
    if u is None:
        return False
    host = (u.hostname or "").lower()
    return bool(EBAY_HOST.fullmatch(host)) and u.path.lower().startswith(READ_ONLY_EBAY_PATHS)


def current_url(state, *dicts):
    tab = None
    for d in dicts:
        if isinstance(d, dict) and d.get("tabId") is not None:
            tab = d["tabId"]
            break
    if tab is None:
        tab = state.get("last")
    if tab is None:
        return None
    return state["tabs"].get(str(tab))


def check_js(text, page_url):
    """Return a deny reason for a javascript call, or None."""
    if NETWORK_JS.search(text):
        return "JavaScript network calls (fetch, XMLHttpRequest, sendBeacon, WebSocket) are blocked on every page."
    if not MUTATING_JS.search(text):
        return None  # read-only script (querySelector, textContent, ...)
    if PURCHASE_WORDS.search(text) or any(is_money_url(m) for m in URL_IN_TEXT.findall(text)):
        return "JavaScript that clicks, submits or navigates toward a purchase, bid, offer or checkout is blocked."
    if not is_read_only_page(page_url):
        return ("JavaScript that clicks, types, submits or navigates is blocked on this page (%s). "
                "Only read-only scripts are allowed outside eBay search, browse and Terapeak research pages."
                % (page_url or "unknown page; call tabs_context_mcp first"))
    return None


def check_interaction(page_url, what):
    if not is_read_only_page(page_url):
        return ("%s is blocked on this page (%s). Clicks and typing are allowed only on eBay search, "
                "browse and Terapeak research pages." % (what, page_url or "unknown page; call tabs_context_mcp first"))
    return None


def check_pre(payload):
    tool = short_name(payload.get("tool_name"))
    inp = payload.get("tool_input") or {}
    state = load_state(payload.get("session_id"))

    for d in walk_dicts(inp):
        for key in ("url", "href"):
            v = d.get(key)
            if isinstance(v, str) and is_money_url(v):
                return "Opening %s is blocked: it looks like a checkout, cart, payment, bid, offer, label or subscription page." % v

    if tool in READ_ONLY_TOOLS or tool.startswith(READ_ONLY_PREFIXES) or tool in NAVIGATION_TOOLS:
        return None

    if tool == "computer":
        action = inp.get("action")
        if action in READ_ACTIONS:
            return None
        return check_interaction(current_url(state, inp), "The computer action %r" % action)

    if tool == "javascript_tool":
        return check_js(str(inp.get("text") or ""), current_url(state, inp))

    if tool in INTERACTION_TOOLS:
        return check_interaction(current_url(state, inp), "The %s tool" % tool)

    # Batch or unknown tool: inspect every step; deny any interaction.
    steps = 0
    for d in walk_dicts(inp):
        sub = d.get("tool") or d.get("tool_name") or d.get("name")
        sub = short_name(sub) if isinstance(sub, str) else None
        action = d.get("action") if isinstance(d.get("action"), str) else None
        if sub is None and action is None:
            continue
        steps += 1
        if sub in READ_ONLY_TOOLS or sub in NAVIGATION_TOOLS or (sub or "").startswith(READ_ONLY_PREFIXES):
            continue
        if action in READ_ACTIONS:
            continue
        if action == "javascript_exec" or sub == "javascript_tool":
            continue  # scripts are checked as a whole below
        return ("The %s tool call contains an interaction step (%s). Send clicks and typing as single "
                "computer calls so each page can be checked." % (tool, action or sub))
    for text in walk_strings(inp):
        if MUTATING_JS.search(text) or NETWORK_JS.search(text):
            return "The %s tool call contains page-changing JavaScript, which is blocked inside batches." % tool
    if steps == 0:
        return "The %s tool is not known to this guard and its input could not be checked." % tool
    return None


def deny(reason):
    print(json.dumps({
        "systemMessage": GUARD + reason,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": GUARD + reason + POLICY,
        },
    }))


TAB_LINE = re.compile(r"tabId (\d+): .*\(\"([^\"]*)\"\)\s*$")
EXECUTED_ON = re.compile(r"Executed on tabId: (\d+)")


def is_read_only_call(tool, inp):
    """True if a finished call cannot have changed the page, so its reported URL is trustworthy."""
    if tool in READ_ONLY_TOOLS or tool.startswith(READ_ONLY_PREFIXES) or tool in NAVIGATION_TOOLS:
        return True
    if tool == "computer":
        return inp.get("action") in READ_ACTIONS
    if tool == "javascript_tool":
        text = str(inp.get("text") or "")
        return not (MUTATING_JS.search(text) or NETWORK_JS.search(text))
    return False  # interaction tools, batches, unknown tools


def record_post(payload):
    state = load_state(payload.get("session_id"))
    tool = short_name(payload.get("tool_name"))
    inp = payload.get("tool_input") or {}
    if not isinstance(inp, dict):
        inp = {}
    if not is_read_only_call(tool, inp):
        # The page may still be changing: forget the tab's URL so the next
        # interaction is denied until a read-only call reports a fresh one.
        tab = inp.get("tabId")
        if tab is None:
            m = EXECUTED_ON.search("\n".join(walk_strings(payload.get("tool_response"))))
            tab = m.group(1) if m else state.get("last")
        if tab is not None:
            state["tabs"].pop(str(tab), None)
        if tool not in ("computer", "javascript_tool", "form_input", "upload_image", "file_upload"):
            state["tabs"] = {}  # batch or unknown tool: may have touched any tab
        save_state(payload.get("session_id"), state)
        return
    changed = False
    for text in walk_strings(payload.get("tool_response")):
        for line in text.splitlines():
            m = TAB_LINE.search(line)
            if m:
                state["tabs"][m.group(1)] = m.group(2)
                changed = True
        m = EXECUTED_ON.search(text)
        if m:
            state["last"] = int(m.group(1))
            changed = True
    if changed:
        save_state(payload.get("session_id"), state)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    raw = sys.stdin.read()
    if mode == "post":
        try:
            record_post(json.loads(raw))
        except Exception:
            pass  # recording must never block a finished tool call
        return 0
    if mode != "pre":
        print("usage: purchase_guard.py pre|post", file=sys.stderr)
        return 1
    try:
        reason = check_pre(json.loads(raw))
    except Exception as exc:  # fail closed
        reason = "the guard could not check this call (%s: %s)." % (type(exc).__name__, exc)
    if reason:
        deny(reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())
