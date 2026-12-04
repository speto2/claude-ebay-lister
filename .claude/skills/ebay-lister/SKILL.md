---
name: ebay-lister
description: Identify an item, price it from comparable sales, and draft a ready-to-paste eBay listing (title, item specifics, condition notes, description, shipping, Best Offer settings, fee and profit estimate). Use when the user wants to list, sell, price, or "figure out what this is worth" on eBay, asks for comps or sold prices, wants a listing title or description written, wants to choose auction vs Buy It Now, or says "mark X sold at $Y". The skill never posts to eBay or buys anything.
argument-hint: "[item description or photo folder]"
---

# eBay Lister

Turn "I have this thing" into a priced, honest, ready-to-paste eBay listing. All work runs from the project root: run every script from there, because they read `./.env`, `./seller.local.json` and `./listings/` relative to the current directory. Scripts print JSON; errors look like `{"error": "...", "message": "..."}` with exit code 2 (config or input problem) or 3 (upstream/network problem).

Scripts (run as `python3 .claude/skills/ebay-lister/scripts/<name>.py ...`):

| Script | Purpose |
|---|---|
| `ebay_api.py` | `check`, `search`, `categories`, `aspects`, `item` (eBay Browse/Taxonomy data; ACTIVE listings only; needs `.env` keys) |
| `comps.py` | `stats` on a `comps.json` file: trimmed stats, exclusions, confidence, price bands |
| `fees.py` | `net`, `table`, `categories`: fees, payout, profit for a price |
| `log.py` | `add`, `sold`, `update`, `search`, `list` on `listings/log.csv` |

Run any script with `-h` if unsure of a flag. Do not invent flags.

## Slug convention

`<slug>` means the listing folder name: `YYYY-MM-DD-<short-name>` (lowercase, hyphens), for example `2026-01-15-sony-wh1000xm4`. The folder is `listings/<slug>/`. Use this same value for `comps.py --file listings/<slug>/comps.json` and for `log.py --slug <slug>`.

## Guardrails (always)

- Never fabricate comps, specs, model numbers, dates, or condition claims. Every number in the listing needs a source: a comp row with a URL or a user-provided fact.
- Cite sources in `listing.md`. Flag low confidence plainly; do not smooth it over.
- Describe condition only from what the user said or what is visible in photos. Disclose every flaw you find.
- Never store eBay seller usernames, buyer names, or the user's address in drafts, `comps.json`, or the log. Keep only item facts, price, date, and URL.
- Never publish contact info, external links, or active content (scripts, iframes, forms) in a description.
- Never buy, bid on, or pay for anything, on eBay or any other site. Do not click or submit Buy It Now, Place bid, Make offer, Add to cart, Checkout, or Pay; do not accept or counter offers; do not purchase shipping labels, store subscriptions, or promoted listings.
- Do not post, revise, or end listings, and do not message anyone. The user reviews and posts the listing.
- If a step would spend money or commit the user to anything, stop and tell the user instead.
- Do not hardcode shipping rates or fee rates in your answers; look them up or use `fees.py`, and say when a figure is an estimate.

## Step 0: Setup check (once per session)

1. If `seller.local.json` does not exist, ask in one short batch, offering these defaults, then write it (it is gitignored). Use the same keys as `seller.example.json`:
   - `ship_from_zip` (ask; never guess), `country` (default `US`), `marketplace` (default `EBAY_US`)
   - `store_subscription`: one of `none`, `starter`, `basic`, `premium`, `anchor`, `enterprise` (default `none`)
   - `default_carrier` (default `usps`), `est_buyer_sales_tax_rate` (default `0.07`; it only feeds the fee estimate, because eBay charges its final value fee on item + shipping + sales tax)
   - `default_handling_days` (default `1`), `returns_policy` (default "30 days, buyer pays return shipping")
2. Run `ebay_api.py check`.
   - Success: API mode is on (active-listing search, category and item-specific lookup).
   - Exit 2 with `missing_credentials`: continue in **browser-only mode**. Tell the user once: active listings, sold comps, and categories come from a browser tool or from comps they paste; optional eBay developer keys are described in README.md ("eBay developer setup"). Do not nag about it again.
   - Exit 3: retry once, then continue in browser-only mode.
3. If any `fees.py` output has a warning that the fee table is unverified or stale, tell the user and show the warning with the profit numbers. Do not hide it.
4. Browser tool: use a browser automation tool such as Claude in Chrome, if available; otherwise ask the user to paste comps. Never try plain web fetch on ebay.com search pages (HTTP 403).

## Step 1: Item intake

1. Ask what the item is (one question). If the user gave a photo folder or description in `$ARGUMENTS`, start from that.
2. Load the matching reference, then ask its questions in small batches (3 to 5 at a time), skipping anything already known or visible in photos:
   - Phones, computers, audio, cameras, consoles, appliances, tools with power: `references/intake-electronics.md`
   - Clothing, shoes, bags, accessories, jewelry: `references/intake-clothing.md`
   - Cards, coins, vinyl, books, toys, games, art, antiques, sports memorabilia: `references/intake-collectibles.md`
   - Anything else: `references/intake-general.md`
3. Create `listings/<slug>/` and `listings/<slug>/photos/`. Tell the user to put photos in `photos/`.
4. Photos: load `references/photos.md`. Read the images in `photos/` to extract brand, model, serial or part numbers, labels, sizes, and visible flaws; list what you extracted and what you could not read. Suggest missing shots. HEIC files cannot be read directly: check `command -v heif-convert magick`, convert to JPEG into the listing folder if a tool exists, otherwise ask the user to install libheif tools or ImageMagick, or to export JPEGs.
5. Category and item specifics:
   - API mode: `ebay_api.py categories --q "<item words>"`, confirm the leaf category with the user if two are plausible, then `ebay_api.py aspects --category-id <id>`. Required specifics first. Fill what you can from photos and user answers; ask only for required ones still missing.
   - Browser-only mode: have the user (or the browser tool) check the category and required specifics in eBay's listing form, or find a similar active listing and read its Item specifics.
6. Save what you learned to `listings/<slug>/intake.md` (item facts, specifics, flaws, what is unknown) so later steps and later sessions can reuse it.

## Step 2: Comps

Load `references/pricing-method.md` and `references/price-sources.md`.

1. Active listings (the asking market): `ebay_api.py search --q "<query>" --zip <ship_from_zip>`, adding `--condition`, `--gtin`, `--category-id` when known. Always pass `--zip` with `ship_from_zip` from `seller.local.json`: without it, `shipping` and `total_price` are null for calculated-shipping listings and only free shipping shows. The ZIP sets the buyer location, so shipping is quoted to a buyer near the seller; treat it as a rough figure. Page with `--limit` and `--offset` if `total` is large. Browser-only mode: use the browser tool on eBay search.
2. Sold listings (what buyers actually paid): this is the most important evidence and the API does not provide it.
   - Browser tool on eBay's search with the Sold and Completed filters (URL parameters `LH_Sold=1&LH_Complete=1`). The user must be signed in to eBay in that browser: signed out, the page redirects to `signin.ebay.com`. If it does, ask the user to sign in; never type their password.
   - Read each card's sold date: results are not limited to 90 days, so drop or down-weight older rows. On cards with two amounts (`$203.99$239.99`) the first is the sold price. Skip price-range cards. `references/pricing-method.md` has the card details.
   - Terapeak / Product Research, if the user has turned Seller Hub on: gives eBay's own sell-through and average sold price, filtered by category and condition through the URL. Rows are per listing (average price times quantity), not per sale. See `references/pricing-method.md` for the URL and how to record rows.
   - Otherwise ask the user to paste sold results or screenshots.
3. Other sources per category (Swappa, StockX, Discogs, PriceCharting, TCGplayer, Mercari, retail/MSRP): use web search or the browser, following `references/price-sources.md`. Note whether each number is an asking price or a sold price.
4. While collecting, record for each comp: price, shipping (`0` for free, `null` if unknown), condition, date, URL, and flags `best_offer_accepted` (sold listing shows a struck-through price with "Best Offer accepted": the real price is lower and unknown), `is_lot` (multi-item, bundle), and parts or damaged listings (condition `for_parts`). Do not copy seller usernames.
5. Write `listings/<slug>/comps.json` in the contract format:
   `{"item": "...", "comps": [{"source": "ebay_sold|ebay_active|terapeak|mercari|facebook|swappa|stockx|discogs|pricecharting|tcgplayer|retail|other", "status": "sold|active", "price": 0, "shipping": 0, "condition": "...", "date": "YYYY-MM-DD", "best_offer_accepted": false, "is_lot": false, "title": "...", "url": "...", "note": "..."}]}`
6. Run `comps.py stats --file listings/<slug>/comps.json` (optional `--condition C`, `--trim 0.1`, `--include-best-offer`). Read `excluded`, `upper_bound`, `retail_reference`, `sell_through`, `confidence`, `bands`, and `warnings`.
7. If there are only a few sold comps (under 3 is "low" confidence), or confidence is low for any reason: say so, widen the search (similar model, fewer filters), or ask the user for more evidence before pricing firmly.

## Step 3: Price

1. Present the three bands from `comps.py` (quick, recommended, patient) with the `.99`-rounded values, the confidence level, the sold count, and sell-through. Show what was excluded and why in one line.
2. Shipping cost: load `references/shipping.md`. Estimate weight and packed dimensions with the user, then look up current carrier or eBay label rates from the seller's `ship_from_zip` for a representative buyer distance. State that it is an estimate. Never use remembered rates.
3. Run `fees.py table --prices <quick>,<recommended>,<patient> --shipping-cost <est> ...` (add `--item-cost` if the user knows what they paid, `--shipping-charged` if the buyer pays shipping, `--category <key>` from `fees.py categories`). Show payout and profit per price. For one price use `fees.py net`.
4. `log.py search --q "<key words>"`: if the seller sold something similar before, show those results as personal evidence.
5. Ask the user which price band they want. Do not pick for them when confidence is low.

## Step 4: Format

Load `references/format-strategy.md`. Recommend Buy It Now vs auction, whether to allow Best Offer, auto-accept and auto-decline thresholds (tied to the recommended price and a profit floor computed with `fees.py net`), and a markdown schedule if unsold. These are heuristics; label them as such and let the user decide.

## Step 5: Listing

Load `references/listing-writing.md` and follow its rules and template.

1. Write `listings/<slug>/listing.md` using the template there. Required sections: Title, Category, Item specifics, Condition, Price & format, Description, Shipping & returns, Pricing evidence (comps table with sources and URLs, excluded counts), Photos checklist, Fees & profit.
2. Check before showing: title is 80 characters or fewer (count it), no ALL CAPS shouting, no unverifiable claims, every flaw disclosed, no links, contact info, or scripts, and the numbers match `comps.py` and `fees.py` output.
3. Show the draft and ask the user to review. Apply their edits to the file.
4. When the user is happy: `log.py add --slug <slug> --title "<title>" --category "<category>" --condition "<condition>" --format fixed|auction --list-price <price> [--shipping-charged <amt>] [--notes "..."]`. Tell the user the listing is ready to paste into eBay's listing form and that they post it themselves.

## Step 6: After the sale (or changes)

- "Mark <item> sold at $X": find the slug (`log.py search --q "<words>"` or `log.py list --status listed`), confirm if ambiguous, then `log.py sold --slug <slug> --price <X> [--date YYYY-MM-DD]`. If it returns `already_sold`, confirm with the user before correcting it with `--force`.
- Price drops or ended unsold: `log.py update --slug <slug> [--list-price P] [--status listed|ended] [--notes "..."]`.
- Offer to re-run Step 3 if the item sat unsold, using the markdown schedule in `listing.md`.

## Reference map (load only when needed)

| File | Load when |
|---|---|
| `references/intake-electronics.md`, `intake-clothing.md`, `intake-collectibles.md`, `intake-general.md` | Step 1, the one matching the item |
| `references/photos.md` | Step 1 photo review and any "what photos do I need" question |
| `references/pricing-method.md` | Step 2 and 3: sold vs active, outliers, Best Offer bias, confidence |
| `references/price-sources.md` | Step 2: outside sources per category and when they mislead |
| `references/shipping.md` | Step 3 shipping estimate |
| `references/format-strategy.md` | Step 4 |
| `references/listing-writing.md` | Step 5, including the `listing.md` template |

## Error handling quick reference

- `missing_credentials` (exit 2) from `ebay_api.py`: browser-only mode, see Step 0.
- Other exit 2: fix the input or config named in `message`, then retry.
- Exit 3 (upstream): retry once; if it fails again, fall back to the browser or ask the user to paste data.
- Empty or tiny `total` from `search`: loosen the query (drop color, storage, or year) and say you did.
- Plain web fetch on eBay search pages returns HTTP 403: use a browser tool or user-pasted data instead.
