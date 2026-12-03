"""Offline tests for scripts/ebay_api.py (urllib.request.urlopen is mocked)."""
import base64
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ebay_api  # noqa: E402

SECRET = "test-secret-DO-NOT-LEAK"
TOKEN = "tok-abc-123"


class FakeResp:
    def __init__(self, payload, status=200):
        self._raw = json.dumps(payload).encode()
        self.status = status

    def read(self):
        return self._raw

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(status, payload=None):
    body = io.BytesIO(json.dumps(payload or {}).encode())
    return urllib.error.HTTPError("http://x", status, "err", {}, body)


class Router:
    """Fake urlopen: records requests, answers token/API calls from queues."""

    def __init__(self, api_responses=None, token="tok-1", expires_in=7200):
        self.api = list(api_responses or [])
        self.token = token
        self.expires_in = expires_in
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        if req.full_url.endswith("/identity/v1/oauth2/token"):
            return FakeResp({"access_token": self.token, "expires_in": self.expires_in,
                             "token_type": "Application Access Token"})
        nxt = self.api.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return FakeResp(nxt)

    def api_requests(self):
        return [r for r in self.requests if "/identity/" not in r.full_url]

    def token_requests(self):
        return [r for r in self.requests if "/identity/" in r.full_url]


def make_cfg(**over):
    cfg = {"EBAY_CLIENT_ID": "my-client-id", "EBAY_CLIENT_SECRET": SECRET,
           "EBAY_ENV": "production", "EBAY_MARKETPLACE": "EBAY_US",
           "EBAY_CACHE_DIR": ""}
    cfg.update(over)
    return cfg


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.cache = self.tmp / "cache"

    def client(self, **over):
        return ebay_api.EbayClient(make_cfg(**over), cache_dir=self.cache)

    def run_main(self, argv, router=None, environ=None):
        out = io.StringIO()
        err = io.StringIO()
        env = {"EBAY_CLIENT_ID": "my-client-id", "EBAY_CLIENT_SECRET": SECRET,
               "EBAY_CACHE_DIR": str(self.cache)}
        if environ is not None:
            env = environ
        patches = [mock.patch("urllib.request.urlopen", router or Router())]
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(err))
            # run in a dir with no .env so the repo's .env is never read
            st.enter_context(chdir(self.tmp))
            rc = ebay_api.main(argv, environ=env)
        return rc, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def chdir(path):
    old = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


class TestEnvParsing(Base):
    def test_parse_quotes_comments_blanks(self):
        text = '\n# comment\nEBAY_CLIENT_ID="abc"\nEBAY_CLIENT_SECRET=\'s3 cret\'\n' \
               "export EBAY_ENV=sandbox\n  \nNOEQUALS\nEBAY_MARKETPLACE = EBAY_GB \n"
        d = ebay_api.parse_env_text(text)
        self.assertEqual(d["EBAY_CLIENT_ID"], "abc")
        self.assertEqual(d["EBAY_CLIENT_SECRET"], "s3 cret")
        self.assertEqual(d["EBAY_ENV"], "sandbox")
        self.assertEqual(d["EBAY_MARKETPLACE"], "EBAY_GB")
        self.assertNotIn("NOEQUALS", d)

    def test_process_env_beats_file_and_defaults(self):
        f = self.tmp / "e.env"
        f.write_text("EBAY_CLIENT_ID=fromfile\nEBAY_CLIENT_SECRET=filesecret\n")
        cfg = ebay_api.load_env(str(f), environ={"EBAY_CLIENT_ID": "fromenv"})
        self.assertEqual(cfg["EBAY_CLIENT_ID"], "fromenv")
        self.assertEqual(cfg["EBAY_CLIENT_SECRET"], "filesecret")
        self.assertEqual(cfg["EBAY_ENV"], "production")
        self.assertEqual(cfg["EBAY_MARKETPLACE"], "EBAY_US")

    def test_default_dotenv_in_cwd(self):
        (self.tmp / ".env").write_text("EBAY_CLIENT_ID=cwdid\n")
        with chdir(self.tmp):
            cfg = ebay_api.load_env(environ={})
        self.assertEqual(cfg["EBAY_CLIENT_ID"], "cwdid")

    def test_missing_env_file_is_bad_input(self):
        rc, out, _ = self.run_main(["--env-file", str(self.tmp / "nope"), "check"])
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(out)["error"], "bad_input")


class TestMissingCreds(Base):
    def test_exit_2_json(self):
        rc, out, _ = self.run_main(["check"], environ={})
        self.assertEqual(rc, 2)
        data = json.loads(out)
        self.assertEqual(data["error"], "missing_credentials")
        self.assertIn(".env.example", data["message"])
        self.assertIn("browser-only", data["message"])

    def test_bad_args_json_exit_2(self):
        with self.assertRaises(SystemExit) as cm:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                ebay_api.main(["search", "--condition", "bogus"], environ={})
        self.assertEqual(cm.exception.code, 2)
        self.assertEqual(json.loads(out.getvalue())["error"], "bad_input")


class TestTokenCache(Base):
    def test_mint_request_shape_and_cache_perms(self):
        router = Router()
        with mock.patch("urllib.request.urlopen", router):
            self.assertEqual(self.client().get_token(), "tok-1")
        req = router.token_requests()[0]
        self.assertEqual(req.full_url, "https://api.ebay.com/identity/v1/oauth2/token")
        auth = req.get_header("Authorization")
        self.assertEqual(base64.b64decode(auth.split()[1]).decode(),
                         "my-client-id:" + SECRET)
        self.assertEqual(req.get_header("Content-type"), "application/x-www-form-urlencoded")
        self.assertEqual(req.data.decode(),
                         "grant_type=client_credentials&scope=https%3A%2F%2Fapi.ebay.com%2Foauth%2Fapi_scope")
        self.assertEqual(oct(os.stat(self.cache).st_mode & 0o777), "0o700")
        tf = self.cache / "ebay_token.json"
        self.assertEqual(oct(os.stat(tf).st_mode & 0o777), "0o600")
        data = json.loads(tf.read_text())
        self.assertEqual(set(data), {"access_token", "expires_at", "env", "client_id_hash"})
        self.assertNotIn("my-client-id", tf.read_text())

    def test_sandbox_base_url(self):
        router = Router()
        with mock.patch("urllib.request.urlopen", router):
            self.client(EBAY_ENV="sandbox").get_token()
        self.assertTrue(router.requests[0].full_url.startswith("https://api.sandbox.ebay.com/"))

    def test_reuse_valid_cache(self):
        router = Router()
        with mock.patch("urllib.request.urlopen", router):
            self.client().get_token()
            c2 = self.client()
            self.assertEqual(c2.get_token(), "tok-1")
        self.assertEqual(len(router.token_requests()), 1)
        self.assertTrue(c2.token_from_cache)

    def test_refresh_when_under_five_minutes(self):
        router = Router(token="tok-2")
        ebay_api.write_private_json(self.cache, "ebay_token.json", {
            "access_token": "old", "expires_at": time.time() + 120, "env": "production",
            "client_id_hash": ebay_api.client_id_hash("my-client-id")})
        with mock.patch("urllib.request.urlopen", router):
            self.assertEqual(self.client().get_token(), "tok-2")
        self.assertEqual(len(router.token_requests()), 1)

    def test_changed_client_or_env_invalidates(self):
        router = Router(token="tok-new")
        with mock.patch("urllib.request.urlopen", router):
            ebay_api.write_private_json(self.cache, "ebay_token.json", {
                "access_token": "old", "expires_at": time.time() + 3600,
                "env": "production", "client_id_hash": ebay_api.client_id_hash("my-client-id")})
            self.assertEqual(self.client(EBAY_CLIENT_ID="other-id").get_token(), "tok-new")
            # cache now belongs to other-id; original id must re-mint
            self.assertEqual(self.client().get_token(), "tok-new")
            self.assertEqual(len(router.token_requests()), 2)
            # env change also invalidates
            self.client(EBAY_ENV="sandbox").get_token()
            self.assertEqual(len(router.token_requests()), 3)

    def test_corrupt_cache_ignored(self):
        self.cache.mkdir(parents=True)
        (self.cache / "ebay_token.json").write_text("{not json")
        router = Router()
        with mock.patch("urllib.request.urlopen", router):
            self.assertEqual(self.client().get_token(), "tok-1")

    def test_token_failure_is_auth_failed(self):
        def boom(req, timeout=None):
            raise http_error(401, {"error": "invalid_client",
                                   "error_description": "client authentication failed"})
        with mock.patch("urllib.request.urlopen", boom):
            with self.assertRaises(ebay_api.ApiError) as cm:
                self.client().get_token()
        self.assertEqual(cm.exception.code, "auth_failed")
        self.assertEqual(cm.exception.exit_code, 3)


class TestRetryOn401(Base):
    def test_refresh_and_retry_once(self):
        calls = {"api": 0, "tok": 0}

        def fake(req, timeout=None):
            if "/identity/" in req.full_url:
                calls["tok"] += 1
                return FakeResp({"access_token": "t%d" % calls["tok"], "expires_in": 7200})
            calls["api"] += 1
            if req.get_header("Authorization") == "Bearer t1":
                raise http_error(401, {"errors": [{"message": "Invalid access token"}]})
            return FakeResp({"ok": 1})

        with mock.patch("urllib.request.urlopen", fake):
            self.assertEqual(self.client().api_get("/x"), {"ok": 1})
        self.assertEqual(calls, {"api": 2, "tok": 2})

    def test_second_401_is_error_not_loop(self):
        n = {"api": 0}

        def fake(req, timeout=None):
            if "/identity/" in req.full_url:
                return FakeResp({"access_token": "t", "expires_in": 7200})
            n["api"] += 1
            raise http_error(401, {"errors": [{"message": "nope"}]})

        with mock.patch("urllib.request.urlopen", fake):
            with self.assertRaises(ebay_api.ApiError) as cm:
                self.client().api_get("/x")
        self.assertEqual(n["api"], 2)
        self.assertEqual(cm.exception.exit_code, 3)

    def test_network_error_exit_3(self):
        def fake(req, timeout=None):
            raise urllib.error.URLError("dns down")
        with mock.patch("urllib.request.urlopen", fake):
            rc, out, _ = self.run_main(["check"], router=fake)
        self.assertEqual(rc, 3)
        self.assertEqual(json.loads(out)["error"], "network_error")


class TestFilter(unittest.TestCase):
    def test_default_buying_options_always_present(self):
        self.assertEqual(ebay_api.build_filter(), "buyingOptions:{FIXED_PRICE|AUCTION}")

    def test_buying_variants(self):
        self.assertEqual(ebay_api.build_filter(buying="fixed"), "buyingOptions:{FIXED_PRICE}")
        self.assertEqual(ebay_api.build_filter(buying="auction"), "buyingOptions:{AUCTION}")

    def test_condition_and_price_combined(self):
        f = ebay_api.build_filter("new", "fixed", 10, 49.5)
        self.assertEqual(f, "buyingOptions:{FIXED_PRICE},conditionIds:{1000},"
                            "price:[10..49.5],priceCurrency:USD")

    def test_open_ended_price(self):
        self.assertIn("price:[..20]", ebay_api.build_filter(price_max=20))
        self.assertIn("price:[5..]", ebay_api.build_filter(price_min=5))

    def test_condition_ids(self):
        ids = ebay_api.CONDITION_IDS
        self.assertEqual(ids["open_box"], ["1500"])
        self.assertEqual(ids["for_parts"], ["7000"])
        self.assertIn("3000", ids["used"])
        self.assertIn("2000", ids["refurbished"])
        self.assertIn("conditionIds:{2000|2010|2020|2030|2500}",
                      ebay_api.build_filter("refurbished"))

    def test_bad_condition(self):
        with self.assertRaises(ebay_api.ApiError):
            ebay_api.build_filter("mint")


SUMMARY = {
    "itemId": "v1|111|0", "title": "Widget",
    "price": {"value": "25.00", "currency": "USD"},
    "condition": "Used", "conditionId": "3000",
    "shippingOptions": [
        {"shippingCostType": "FIXED", "shippingCost": {"value": "8.50", "currency": "USD"}},
        {"shippingCostType": "FIXED", "shippingCost": {"value": "5.25", "currency": "USD"}}],
    "buyingOptions": ["FIXED_PRICE"],
    "itemWebUrl": "https://www.ebay.com/itm/111",
    "image": {"imageUrl": "https://i.ebayimg.com/a.jpg"},
    "itemLocation": {"country": "US", "postalCode": "00000"},
    "itemCreationDate": "2026-11-01T00:00:00.000Z",
    "seller": {"username": "someseller", "feedbackPercentage": "99.1"},
    "sellerUsername": "someseller",
}


class TestSearch(Base):
    def test_trim_strips_seller_and_computes_totals(self):
        t = ebay_api.trim_item_summary(SUMMARY)
        self.assertEqual(t["shipping"], 5.25)
        self.assertEqual(t["total_price"], 30.25)
        self.assertEqual(t["price"], 25.0)
        self.assertEqual(t["condition_id"], "3000")
        self.assertEqual(t["url"], "https://www.ebay.com/itm/111")
        self.assertEqual(t["item_location_country"], "US")
        self.assertNotIn("seller", json.dumps(t).lower())
        self.assertNotIn("someseller", json.dumps(t))
        self.assertNotIn("00000", json.dumps(t))

    def test_free_shipping_and_unknown_shipping_and_auction(self):
        free = dict(SUMMARY, shippingOptions=[
            {"shippingCostType": "FIXED", "shippingCost": {"value": "0.00", "currency": "USD"}}])
        t = ebay_api.trim_item_summary(free)
        self.assertEqual((t["shipping"], t["total_price"]), (0.0, 25.0))
        none = ebay_api.trim_item_summary({"itemId": "x", "price": {"value": "9.99"}})
        self.assertIsNone(none["shipping"])
        self.assertIsNone(none["total_price"])
        self.assertEqual(none["buying_options"], [])
        auc = ebay_api.trim_item_summary(dict(
            SUMMARY, buyingOptions=["AUCTION"], bidCount=7,
            currentBidPrice={"value": "12.50", "currency": "USD"}))
        self.assertEqual((auc["bid_count"], auc["current_bid"]), (7, 12.5))

    def test_search_requires_a_term(self):
        rc, out, _ = self.run_main(["search"])
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(out)["error"], "bad_input")

    def test_limit_validation(self):
        rc, out, _ = self.run_main(["search", "--q", "x", "--limit", "201"])
        self.assertEqual(rc, 2)

    def test_search_end_to_end_request_and_output(self):
        router = Router([{"total": 120, "itemSummaries": [SUMMARY]}])
        rc, out, _ = self.run_main(
            ["search", "--q", "red widget", "--condition", "used", "--buying", "fixed",
             "--price-min", "5", "--sort", "price_asc", "--limit", "10", "--zip", "00000"],
            router=router)
        self.assertEqual(rc, 0)
        req = router.api_requests()[0]
        self.assertIn("/buy/browse/v1/item_summary/search?", req.full_url)
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(req.full_url).query)
        self.assertEqual(qs["q"], ["red widget"])
        self.assertEqual(qs["sort"], ["price"])
        self.assertEqual(qs["limit"], ["10"])
        self.assertEqual(qs["filter"], [
            "buyingOptions:{FIXED_PRICE},conditionIds:{3000|4000|5000|6000},"
            "price:[5..],priceCurrency:USD"])
        self.assertEqual(req.get_header("X-ebay-c-marketplace-id"), "EBAY_US")
        self.assertEqual(req.get_header("X-ebay-c-enduserctx"),
                         "contextualLocation=country%3DUS%2Czip%3D00000")
        data = json.loads(out)
        self.assertEqual((data["total"], data["count"]), (120, 1))
        self.assertEqual(data["items"][0]["total_price"], 30.25)
        self.assertNotIn("someseller", out)
        self.assertEqual(data["query"]["q"], "red widget")

    def test_no_sort_param_for_best_and_default_filter(self):
        router = Router([{"total": 0}])
        rc, out, _ = self.run_main(["search", "--gtin", "0123456789012"], router=router)
        self.assertEqual(rc, 0)
        url = router.api_requests()[0].full_url
        self.assertNotIn("sort=", url)
        self.assertIn("gtin=0123456789012", url)
        self.assertIn("buyingOptions%3A%7BFIXED_PRICE%7CAUCTION%7D", url)
        self.assertNotIn("X-ebay-c-enduserctx", router.api_requests()[0].headers)
        self.assertEqual(json.loads(out)["items"], [])


class TestTaxonomy(Base):
    SUGG = {"categorySuggestions": [{
        "category": {"categoryId": "3323", "categoryName": "Lenses"},
        "categoryTreeNodeAncestors": [
            {"categoryName": "Cameras & Photo", "categoryTreeNodeLevel": 1},
            {"categoryName": "Lenses & Filters", "categoryTreeNodeLevel": 2}],
        "categoryTreeNodeLevel": 3}]}

    def test_path_building_sorts_root_first(self):
        s = dict(self.SUGG["categorySuggestions"][0])
        s["categoryTreeNodeAncestors"] = list(reversed(s["categoryTreeNodeAncestors"]))
        self.assertEqual(ebay_api.build_category_path(s),
                         "Cameras & Photo > Lenses & Filters > Lenses")

    def test_categories_caches_tree_id(self):
        router = Router([{"categoryTreeId": "0"}, self.SUGG, self.SUGG])
        rc, out, _ = self.run_main(["categories", "--q", "camera lens"], router=router)
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["tree_id"], "0")
        self.assertEqual(data["suggestions"][0], {
            "category_id": "3323", "name": "Lenses",
            "path": "Cameras & Photo > Lenses & Filters > Lenses"})
        urls = [r.full_url for r in router.api_requests()]
        self.assertIn("get_default_category_tree_id?marketplace_id=EBAY_US", urls[0])
        self.assertIn("/category_tree/0/get_category_suggestions?q=camera%20lens", urls[1])
        cached = json.loads((self.cache / "ebay_category_tree.json").read_text())
        self.assertEqual(cached, {"EBAY_US": "0"})
        # second run uses cached tree id: only one API request
        rc, _, _ = self.run_main(["categories", "--q", "camera lens"], router=router)
        self.assertEqual(rc, 0)
        self.assertEqual(len(router.api_requests()), 3)

    def test_aspects_ordering_and_trimming(self):
        raw = {"aspects": [
            {"localizedAspectName": "Color", "aspectConstraint": {
                "aspectRequired": False, "aspectUsage": "OPTIONAL",
                "aspectMode": "FREE_TEXT", "itemToAspectCardinality": "MULTI"}},
            {"localizedAspectName": "Brand", "aspectConstraint": {
                "aspectRequired": True, "aspectUsage": "RECOMMENDED",
                "aspectMode": "SELECTION_ONLY", "itemToAspectCardinality": "SINGLE"},
             "aspectValues": [{"localizedValue": "A"}, {"localizedValue": "B"},
                              {"localizedValue": "C"}]},
            {"localizedAspectName": "Type", "aspectConstraint": {
                "aspectRequired": False, "aspectUsage": "RECOMMENDED"}}]}
        out = ebay_api.trim_aspects(raw["aspects"], max_values=2)
        self.assertEqual([a["name"] for a in out], ["Brand", "Type", "Color"])
        self.assertTrue(out[0]["required"])
        self.assertEqual(out[0]["values"], ["A", "B"])
        self.assertEqual(out[0]["mode"], "SELECTION_ONLY")
        self.assertFalse(out[0]["multi"])
        self.assertTrue(out[2]["multi"])

    def test_aspects_cli(self):
        router = Router([{"categoryTreeId": "0"}, {"aspects": []}])
        rc, out, _ = self.run_main(["aspects", "--category-id", "3323"], router=router)
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"category_id": "3323", "aspects": []})
        self.assertIn("get_item_aspects_for_category?category_id=3323",
                      router.api_requests()[1].full_url)

    def test_aspects_rejects_non_numeric(self):
        rc, _, _ = self.run_main(["aspects", "--category-id", "abc"])
        self.assertEqual(rc, 2)


class TestItem(Base):
    def test_trim_item_no_seller(self):
        raw = {
            "itemId": "v1|1|0", "title": "T", "price": {"value": "10.00", "currency": "USD"},
            "condition": "Used", "conditionDescription": "Minor wear",
            "localizedAspects": [{"type": "STRING", "name": "Brand", "value": "Acme"},
                                 {"type": "STRING", "name": "Model", "value": "X1"}],
            "shortDescription": "short", "itemWebUrl": "https://www.ebay.com/itm/1",
            "image": {"imageUrl": "https://i/1.jpg"},
            "additionalImages": [{"imageUrl": "https://i/2.jpg"}, {"imageUrl": "https://i/1.jpg"}],
            "seller": {"username": "someseller"}, "sellerItemRevision": "3"}
        t = ebay_api.trim_item(raw)
        self.assertEqual(t["aspects"], {"Brand": "Acme", "Model": "X1"})
        self.assertEqual(t["image_urls"], ["https://i/1.jpg", "https://i/2.jpg"])
        self.assertEqual(t["price"], 10.0)
        self.assertNotIn("someseller", json.dumps(t))

    def test_item_id_is_url_quoted(self):
        router = Router([{"itemId": "v1|1|0"}])
        rc, out, _ = self.run_main(["item", "--id", "v1|1|0"], router=router)
        self.assertEqual(rc, 0)
        self.assertTrue(router.api_requests()[0].full_url.endswith("/buy/browse/v1/item/v1%7C1%7C0"))


class TestSecrets(Base):
    def test_secret_and_token_never_in_output(self):
        router = Router([{"total": 0}], token=TOKEN)
        for argv, r in ((["check"], Router(token=TOKEN)),
                        (["search", "--q", "x"], router)):
            rc, out, err = self.run_main(argv, router=r)
            self.assertEqual(rc, 0)
            for blob in (out, err):
                self.assertNotIn(SECRET, blob)
                self.assertNotIn(TOKEN, blob)

    def test_secret_scrubbed_from_error_message(self):
        def fake(req, timeout=None):
            raise http_error(400, {"error_description": "bad creds " + SECRET})
        rc, out, err = self.run_main(["check"], router=fake)
        self.assertEqual(rc, 3)
        self.assertNotIn(SECRET, out + err)

    def test_check_output_shape(self):
        rc, out, _ = self.run_main(["check"], router=Router())
        self.assertEqual(json.loads(out), {"ok": True, "env": "production",
                                           "marketplace": "EBAY_US", "token_cached": False})
        rc, out, _ = self.run_main(["check"], router=Router())
        self.assertTrue(json.loads(out)["token_cached"])


class TestRobustness(Base):
    def test_nan_and_inf_price_rejected_exit_2(self):
        for bad in ("nan", "inf", "-inf"):
            for flag in ("--price-min", "--price-max"):
                with self.assertRaises(SystemExit) as cm:
                    with contextlib.redirect_stdout(io.StringIO()) as out:
                        ebay_api.main(["search", "--q", "x", flag, bad],
                                      environ={"EBAY_CLIENT_ID": "i", "EBAY_CLIENT_SECRET": "s"})
                self.assertEqual(cm.exception.code, 2)
                self.assertEqual(json.loads(out.getvalue())["error"], "bad_input")

    def test_build_filter_rejects_nonfinite_and_bad_range(self):
        for kw in ({"price_min": float("nan")}, {"price_max": float("inf")},
                   {"price_min": -1}, {"price_min": 10, "price_max": 5}):
            with self.assertRaises(ebay_api.ApiError) as cm:
                ebay_api.build_filter(**kw)
            self.assertEqual(cm.exception.exit_code, 2)

    def test_bad_utf8_env_file_exit_2(self):
        f = self.tmp / "bad.env"
        f.write_bytes(b"EBAY_CLIENT_ID=\xff\xfe\n")
        rc, out, err = self.run_main(["--env-file", str(f), "check"])
        self.assertEqual(rc, 2)
        self.assertEqual(json.loads(out)["error"], "bad_input")
        self.assertNotIn("Traceback", err)

    def test_env_file_is_directory_exit_2(self):
        d = self.tmp / "dir.env"
        d.mkdir()
        rc, out, _ = self.run_main(["--env-file", str(d), "check"])
        self.assertEqual(rc, 2)

    def test_unreadable_cache_dir_does_not_crash(self):
        blocker = self.tmp / "file"
        blocker.write_text("x")
        env = {"EBAY_CLIENT_ID": "my-client-id", "EBAY_CLIENT_SECRET": SECRET,
               "EBAY_CACHE_DIR": str(blocker / "sub")}
        rc, out, err = self.run_main(["check"], router=Router(), environ=env)
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["ok"])

    def test_unexpected_exception_is_internal_error_exit_3(self):
        boom = RuntimeError("boom Authorization: Bearer %s secret=%s" % (TOKEN, SECRET))
        with mock.patch.object(ebay_api.EbayClient, "get_token", side_effect=boom):
            rc, out, err = self.run_main(["check"], router=Router())
        self.assertEqual(rc, 3)
        data = json.loads(out)
        self.assertEqual(data["error"], "internal_error")
        self.assertIn("RuntimeError", data["message"])
        for blob in (out, err):
            self.assertNotIn(SECRET, blob)
            self.assertNotIn(TOKEN, blob)
            self.assertNotIn("Authorization", blob)
        self.assertNotIn("Traceback", err)

    def test_internal_error_scrubs_live_token(self):
        def cmd(client, args):
            client.get_token()
            raise ValueError("bad thing with " + client._token)
        with mock.patch.dict(ebay_api.COMMANDS, {"check": cmd}):
            rc, out, err = self.run_main(["check"], router=Router(token=TOKEN))
        self.assertEqual(rc, 3)
        self.assertEqual(json.loads(out)["error"], "internal_error")
        self.assertNotIn(TOKEN, out + err)

    def test_write_private_json_replaces_loose_file_and_ignores_symlink(self):
        d = self.tmp / "c"
        d.mkdir()
        target = self.tmp / "victim.txt"
        target.write_text("keep")
        link = d / "f.json"
        link.symlink_to(target)
        ebay_api.write_private_json(d, "f.json", {"a": 1})
        self.assertEqual(target.read_text(), "keep")  # symlink not followed
        self.assertFalse(link.is_symlink())
        self.assertEqual(oct(os.stat(link).st_mode & 0o777), "0o600")
        # existing 0644 regular file ends up 0600 with new content
        loose = d / "g.json"
        loose.write_text("{}")
        os.chmod(loose, 0o644)
        ebay_api.write_private_json(d, "g.json", {"b": 2})
        self.assertEqual(oct(os.stat(loose).st_mode & 0o777), "0o600")
        self.assertEqual(json.loads(loose.read_text()), {"b": 2})
        self.assertEqual([p.name for p in d.iterdir() if p.name.endswith(".tmp")], [])

    def test_temp_file_created_0600_before_write(self):
        modes = []
        real_open = os.open

        def spy(path, flags, mode=0o777, *a, **k):
            modes.append((flags & os.O_EXCL, mode))
            return real_open(path, flags, mode, *a, **k)
        with mock.patch("os.open", spy):
            ebay_api.write_private_json(self.tmp / "c2", "x.json", {})
        self.assertEqual(modes, [(os.O_EXCL, 0o600)])

    def test_env_file_accepted_after_subcommand(self):
        f = self.tmp / "e.env"
        f.write_text("EBAY_CLIENT_ID=i\nEBAY_CLIENT_SECRET=s\nEBAY_ENV=sandbox\n"
                     "EBAY_CACHE_DIR=%s\n" % self.cache)
        for argv in (["--env-file", str(f), "check"], ["check", "--env-file", str(f)]):
            rc, out, _ = self.run_main(argv, router=Router(), environ={})
            self.assertEqual(rc, 0, out)
            self.assertEqual(json.loads(out)["env"], "sandbox")
        rc, out, _ = self.run_main(["search", "--q", "x", "--env-file", str(f)],
                                   router=Router([{"total": 0}]), environ={})
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
