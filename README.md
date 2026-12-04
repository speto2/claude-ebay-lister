# market-lister

A project-scoped [Claude Code](https://code.claude.com/docs/en/skills) skill, `ebay-lister`, that helps an eBay seller:

1. identify an item from a description and photos,
2. price it from comparable sales (active and sold), with a stated confidence level,
3. estimate eBay fees, shipping, and profit,
4. choose a format (Buy It Now vs auction, Best Offer thresholds), and
5. draft a complete, honest listing you copy into eBay yourself.

It also keeps a small local sales log. It never posts to eBay or buys anything. A project hook (`.claude/hooks/purchase_guard.py`, registered in `.claude/settings.json`) enforces this for Claude in Chrome: it blocks checkout, cart, payment, bid and offer pages, and blocks clicks or typing outside read-only eBay pages.

This is an unofficial tool, not affiliated with or endorsed by eBay.

## Requirements

- [Claude Code](https://code.claude.com/docs/en/overview), run from this folder (the skill is project-scoped and only loads here).
- Python 3.9 or newer (standard library only, unless the scripts' own docs say otherwise).
- Optional: eBay developer keys, for active-listing search, category suggestions, and item specifics. Without them the skill works in browser-only mode.
- Optional: a browser automation tool such as Claude in Chrome, to read eBay's Sold filter and other sites. Without one, you paste comps and the skill does the analysis.
- Optional, for HEIC photos: libheif tools (`heif-convert`) or ImageMagick, so photos can be converted to JPEG for reading.

## Quick start

```bash
git clone https://github.com/speto2/claude-ebay-lister.git
cd claude-ebay-lister
claude
```

Then ask, for example: "I want to sell a pair of headphones on eBay. Photos are in the folder." On first run the skill asks a few questions and writes `seller.local.json` (ZIP code, store subscription, usual carrier, estimated buyer sales tax rate, handling days, returns policy). Each item gets a folder `listings/YYYY-MM-DD-<short-name>/` with a `photos/` subfolder, `comps.json`, and `listing.md`.

## eBay developer setup (optional)

The API gives the skill active-listing search, category suggestions, required item specifics, and single-item details. It cannot give sold prices (see Limitations).

1. Create a free account at [developer.ebay.com](https://developer.ebay.com/).
2. Open [Application Keys](https://developer.ebay.com/my/keys) and create a **Production** keyset (a Sandbox keyset is available for testing and has little real data).
3. eBay requires every new Production keyset to deal with the **Marketplace Account Deletion** requirement before it activates: either subscribe an endpoint to the notifications, or claim the exemption on the **Alerts and Notifications** page by turning on **Not persisting eBay data** and choosing an exemption reason. A subscribed endpoint must be public HTTPS and answer eBay's challenge request; see [eBay's page](https://developer.ebay.com/marketplace-account-deletion).
   - Choose the exemption only if it is true for you. Read eBay's wording and decide honestly. This tool does not store eBay account or user data, never stores seller usernames, and keeps comps only in local gitignored files; but it does save listing titles, prices, and URLs you collect in `comps.json`. If you are unsure whether that counts for your use, subscribe instead or ask eBay. This README is not legal advice, and eBay's process may change after December 2026, when this was checked.
4. Copy `.env.example` to `.env` and fill in `EBAY_CLIENT_ID` and `EBAY_CLIENT_SECRET` (the App ID and Cert ID of your keyset). Leave `EBAY_ENV=production` and `EBAY_MARKETPLACE=EBAY_US` unless you know otherwise.
5. Check it: `python3 .claude/skills/ebay-lister/scripts/ebay_api.py check`. If it reports `missing_credentials`, the skill continues in browser-only mode.

## Configuration and privacy

| File | Purpose | Git |
|---|---|---|
| `.env.example` | Template for API keys | tracked |
| `.env` | Your eBay API keys | ignored |
| `seller.example.json` | Template for seller defaults | tracked |
| `seller.local.json` | Your ZIP code, store tier, carrier, tax estimate, handling days, returns policy | ignored |
| `listings/` | Your drafts, photos, `comps.json`, `listing.md`, and `listings/log.csv` | ignored (only `listings/.gitkeep` is tracked) |
| `.cache/` | Cached API data | ignored |

Check `.gitignore` before publishing a fork, and never commit real keys, photos, or personal data. The skill is instructed not to store eBay seller usernames, buyer names, or your address in drafts or the log, but you are responsible for reviewing what you commit.

## Usage examples

- "Help me list this camera. Photos are in the folder."
- "What is this worth? It is a used 128GB phone, good condition."
- "Price it, but I paid $40 and want at least $20 profit."
- "Should this be an auction or Buy It Now? What Best Offer settings should I use?"
- "Here are the sold prices I copied from eBay: ..." (paste comps)
- "Mark the camera sold at $142."
- "Have I sold anything like this before?"

The skill reads `.claude/skills/ebay-lister/SKILL.md` and loads its reference files as needed. You review each draft and post it yourself.

## How the pieces fit

Scripts live in `.claude/skills/ebay-lister/scripts/` and print JSON (errors are `{"error", "message"}`; exit code 2 means a config or input problem, 3 means an upstream problem):

- `ebay_api.py`: `check`, `search`, `categories`, `aspects`, `item`
- `comps.py`: `stats --file listings/<slug>/comps.json`
- `fees.py`: `net`, `table`, `categories`
- `log.py`: `add`, `sold`, `update`, `search`, `list`

You can run them yourself; use `-h` for flags.

## Running tests

```bash
python3 -m unittest discover -s .claude/skills/ebay-lister/tests
```

Or, with pytest installed: `pytest -q .claude/skills/ebay-lister/tests`. The tests use mocked eBay responses and never read your `.env`.

## Limitations

- **No sold-price API for most developers.** eBay's Browse API returns active listings only. Its Finding API (`findCompletedItems`) was retired, and the Marketplace Insights API, which returns sold items, is reported to be limited to approved partners (verify). Sold comps therefore come from a browser tool on eBay's Sold filter (which needs you signed in to eBay, and can return sales older than 90 days, so the skill drops or down-weights old rows), from Terapeak / Product Research if you have Seller Hub access, or from data you paste.
- **API terms.** Some developers report that eBay's API License Agreement restricts using Browse API data for market research or average-price products. Read the agreement and decide whether your use is allowed (verify; not legal advice).
- **Best Offer bias.** eBay's public sold results show the original list price for accepted Best Offers, not the real price. The skill treats those as upper bounds; Terapeak reportedly shows the actual price (verify).
- **Fee rates change.** `fees.py` carries a fee table that can become stale and warns when it may be; eBay's [seller fees page](https://www.ebay.com/sellercenter/selling/start-selling-on-ebay/seller-fees) is the source of truth. eBay charges its final value fee on item price plus shipping plus sales tax, so fee estimates depend on your buyer tax estimate.
- **Shipping costs are estimates** looked up at run time, not stored rates. Shipping on active comps from the API is quoted to your `ship_from_zip`, as if you were the buyer.
- **Estimates, not guarantees.** Prices come from a limited number of comps; check the confidence level and warnings.
- **Browser access.** eBay search pages block plain web fetches (HTTP 403), so sold data needs a real browser session or pasted data.
- **eBay only for now.** The layout leaves room for other marketplaces later.
- **Not affiliated with eBay.** eBay, Terapeak, and other names belong to their owners.

## License

MIT. See [LICENSE](LICENSE).
