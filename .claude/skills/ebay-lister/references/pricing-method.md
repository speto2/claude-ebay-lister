# Pricing method

Goal: a defensible price from evidence, with honest confidence. The statistics are done by `comps.py stats`; this file explains what goes in and how to read what comes out.

## Evidence hierarchy

1. Sold prices of the exact item in the same condition, recent, on eBay (what buyers actually paid).
2. Sold prices on other marketplaces for the exact item (see `references/price-sources.md`).
3. Active (asking) prices, used for competition and ceiling, not for what it is worth.
4. Retail or MSRP, a reference only (`source: retail`).

Asking prices overstate value: many sit unsold. Never price off active listings alone unless the user is told that is all there is, and confidence is marked low.

## Getting sold data

- **eBay search, Sold filter.** Open an eBay search in a browser tool and add `LH_Sold=1&LH_Complete=1` to the URL (use both; sold results cover about the last 90 days). Example: `https://www.ebay.com/sch/i.html?_nkw=<keywords>&LH_Sold=1&LH_Complete=1`. Plain web fetch of ebay.com search pages is blocked with HTTP 403, so use a browser tool or ask the user to paste results.
- **Condition filter.** `LH_ItemCondition=<code>` filters by condition. Codes come from eBay's developer reference: 1000 New, 1500 New other / open box, 2000 manufacturer refurbished, 2500 seller refurbished, 2750 Like New, 3000 Used, 7000 For parts or not working. Display names and allowed codes vary by category. Combining codes with a pipe (`LH_ItemCondition=1000|3000`) is reported to work (verify). Alternatively, set the condition in eBay's left-hand filters and copy the resulting URL.
- **Terapeak (Product Research).** Available inside Seller Hub for sellers with Seller Hub access (reported: at least one active listing, or a sale in the last 90 days; verify). Navigate Seller Hub > Research > Product Research, or try `https://www.ebay.com/sh/research` (a `tabName=SOLD` parameter is reported to open the Sold tab; verify). It reportedly covers up to 3 years, shows the actual price paid even when a Best Offer was accepted, and shows sell-through only for ranges of 90 days or less (verify). Requires the user to be logged in; use the browser tool only if the user has it open and permits it, otherwise ask them to read off or paste the figures.
- **Pasted comps.** Accept text, CSV, or screenshots. Extract the rows yourself and say how many you captured.

Aim for 10 or more recent sold comps when available; fewer than 3 is low confidence.

## Best Offer accepted

eBay sold results show the original list price with a struck-through marker when a Best Offer was accepted; the real sale price is lower and hidden. Treat such rows as upper bounds: set `best_offer_accepted: true` so `comps.py` moves them to `upper_bound` and leaves them out of the main stats (use `--include-best-offer` only to see the effect). Terapeak is the best way to see the real accepted price.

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
