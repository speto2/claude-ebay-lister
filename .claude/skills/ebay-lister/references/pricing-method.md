# Pricing method

Goal: a defensible price from evidence, with honest confidence. The statistics are done by `comps.py stats`; this file explains what goes in and how to read what comes out.

## Evidence hierarchy

1. Sold prices of the exact item in the same condition, recent, on eBay (what buyers actually paid).
2. Sold prices on other marketplaces for the exact item (see `references/price-sources.md`).
3. Active (asking) prices, used for competition and ceiling, not for what it is worth.
4. Retail or MSRP, a reference only (`source: retail`).

Asking prices overstate value: many sit unsold. Never price off active listings alone unless the user is told that is all there is, and confidence is marked low.

## Getting sold data

- **eBay search, Sold filter.** Open an eBay search in a browser tool and add `LH_Sold=1&LH_Complete=1` to the URL (use both). Example: `https://www.ebay.com/sch/i.html?_nkw=<keywords>&LH_Sold=1&LH_Complete=1&_ipg=120` (`_ipg=120` shows 120 results per page). Plain web fetch of ebay.com search pages is blocked with HTTP 403, so use a browser tool or ask the user to paste results.
  - **Sign-in required (verified 2026-12-03).** Signed out, a Sold search redirects to `signin.ebay.com`; active searches still work signed out. If the page lands on sign-in, stop and ask the user to sign in to eBay in that browser. Never type the user's password. If they cannot or will not sign in, ask them to paste sold results.
  - **Reading result cards (page layout as of 2026-12-03).** Each result is an `li.s-card`. Skip sponsored placeholder cards whose link is `/itm/123456`. A card shows "Sold <Mon D, YYYY>", title, condition, price, "+$X delivery" or free delivery, "Best offer accepted" (price struck through), and "N bids" for auctions. Cards also show the seller's username and feedback: never copy them.
  - **Two-price cards.** Some cards show two amounts side by side, such as `$203.99$239.99`: the first is the sold price, the second the original price. Reading the card text naively glues them into one number. Take the first amount and note it.
  - **Price ranges.** Multi-variation listings show a range (`$135.00 to $152.00`). Skip them; the variant that sold is unknown.
  - **Older sales.** Results are mostly from the last 90 days but not limited to them: in one test, 3 of 120 rows were 3 to 7 months old. Read each card's sold date, record it, and drop or down-weight rows older than 90 days.
- **Condition filter.** `LH_ItemCondition=<code>` filters by condition. Codes come from eBay's developer reference: 1000 New, 1500 New other / open box, 2000 manufacturer refurbished, 2500 seller refurbished, 2750 Like New, 3000 Used, 7000 For parts or not working. Display names and allowed codes vary by category. Combining codes with a pipe (`LH_ItemCondition=1000|3000`) is reported to work (verify). Alternatively, set the condition in eBay's left-hand filters and copy the resulting URL.
- **Terapeak (Product Research).** Free inside Seller Hub. The user must be signed in and have turned Seller Hub on; otherwise `/sh/research` redirects to a "Start using Seller Hub" page (verified 2026-12-03). Turning Seller Hub on is an account change: ask the user to do it.
  - **URL (verified 2026-12-03):** `https://www.ebay.com/sh/research?marketplace=EBAY-US&keywords=<keywords>&dayRange=90&tabName=SOLD&categoryId=<id>&conditionId=<code>&limit=50`. `categoryId` and `conditionId` (same codes as `LH_ItemCondition`) set the filters. Without a category, accessories pull the averages down sharply (Switch OLED test: $88.31 average across all categories, $187.84 in Video Game Consoles with Used).
  - **Summary bar:** average sold price, sold price range, average shipping, free-shipping share, sell-through, total sellers. Prefer this sell-through over the `comps.py` figure, and say which one you show.
  - **Rows are per listing, not per sale.** Columns: Listing, Avg sold price (with format), Avg shipping, Total sold, Item sales, Bids, Date last sold. A multi-quantity listing appears once with its average price and unit count. Record it as one comp with the average price, put the quantity and "Terapeak average" in `note`, and use the last-sold date. Keyword matching is loose (a non-OLED Switch was the top row), so check each title.
  - **Not supported:** searching by item number returns no results, and an exact-title search did not find a sold listing either.
  - **Still unverified:** that Terapeak shows the real price when a Best Offer was accepted, and that it reaches 3 years back. Until checked, keep treating Best Offer rows as upper bounds.
  - Use the browser tool only if the user has the session open and permits it; otherwise ask them to read off or paste the figures.
- **Pasted comps.** Accept text, CSV, or screenshots. Extract the rows yourself and say how many you captured.

Aim for 10 or more recent sold comps when available; fewer than 3 is low confidence.

## Best Offer accepted

eBay sold results show the original list price with a struck-through marker when a Best Offer was accepted; the real sale price is lower and hidden. Treat such rows as upper bounds: set `best_offer_accepted: true` so `comps.py` moves them to `upper_bound` and leaves them out of the main stats (use `--include-best-offer` only to see the effect). Terapeak is reported to show the real accepted price (not yet verified; see Terapeak above).

## Cleaning the comps

Mark or drop, in `comps.json`:

- **Lots and bundles** (`is_lot: true`): different quantity, different price.
- **For parts / not working** (`condition` = for_parts): separate market.
- **Condition mismatch**: compare like with like; use `--condition` in `comps.py`.
- **Variant mismatch** (capacity, size, edition, carrier lock): do not include. This is the most common error.
- **Outliers**: `comps.py` trims by `--trim`; still read `excluded` to see why something was cut. A "too low" outlier might be a damaged item; a "too high" one might be a different variant.
- **Different shipping**: compare on buyer total (price + shipping). `shipping: 0` is free shipping, `null` is unknown (flag unknown).

## Reading the output

- `sold` stats: median, trimmed mean and spread of sold buyer totals. The recommended band uses the median, which one odd sale can't drag. The trimmed mean (top and bottom `--trim` fraction dropped, default 10%) is shown for reference; with fewer than 10 comps it trims nothing and equals the plain mean.
- `active` stats: ceiling and competition. A large gap between active and sold means sellers are overpricing; price near sold.
- `sell_through`: a rough figure computed by `comps.py` as eBay sold comps divided by eBay sold plus eBay active comps you gathered (at the time of writing; it is not eBay's official number, and it depends on how many of each you collected; Terapeak's own sell-through is the official one). State how it was derived when you show it. Low sell-through suggests a slow item; favor the quick band or lower expectations.
- `confidence`: high / medium / low, driven mainly by the number of sold comps (at the time of writing: 10 or more is high, 3 to 9 medium, fewer than 3 low), so it says nothing about whether the comps are the right ones; you still check variant and condition. Repeat it plainly to the user. Low means "estimate, verify before posting".
- `bands`: quick (sells fast), recommended (balanced), patient (maximize, wait). Values are rounded to `.99`. With 3+ sold comps they are sold Q1 / median / Q3. With fewer than 3 sold but 3+ active, they fall back to active Q1 / median / Q3 and a warning says so: asking prices run high, so tell the user and treat it as low confidence. With fewer than that, `bands` is null.
- `warnings`: always show these.
- `retail_reference`: do not price above new retail for a used item unless the item is rare.

## Using the bands

- Price on **buyer total** (item + shipping) when comparing with comps. Decide whether to charge shipping or fold it into the price; free shipping tends to help search ranking and conversion but you absorb the cost (heuristic, verify for the category).
- eBay's final value fee applies to item price plus shipping plus sales tax, so fees rise with all three. `fees.py` handles this with `--tax-rate`.
- Compute net with `fees.py` before choosing; a "recommended" price can still lose money after fees and shipping.
- If `item-cost` is known and no band gives a profit, tell the user honestly.

## Personal history

`log.py search --q "<words>"` shows the seller's earlier similar sales and asking prices. Mention them as supporting evidence, not as comps in `comps.json` unless they have URLs and dates you can verify.
