# Outside price sources

Use these to cross-check eBay sold prices or when eBay has few comps. For each number you record, note whether it is an asking price or a sold price (`status` in `comps.json`) and which source it came from. Behavior of third-party sites changes; claims marked "verify" came from third-party descriptions, so confirm on the site.

General rule: sold or transaction prices count as evidence; asking prices only show the ceiling and the competition. Fees and buyer protections differ by site, so a price on one site is not what you would net on eBay.

| Category | Source | Useful for | When it misleads |
|---|---|---|---|
| Phones, some tablets and laptops | Swappa (swappa.com) | Model-by-model used prices and price history; a buyer pool that cares about condition and carrier status | Its prices reportedly run higher than eBay for some models and lower for others (verify per model). Listings need Swappa's own rules (device checks). Not eBay's buyer pool. |
| Sneakers, streetwear | StockX, GOAT | Last sale and size-level market data | Prices include their own fees and authentication model; eBay results for used pairs or sizes with few sales can differ a lot. Size and condition (new vs worn) must match. |
| Vinyl records | Discogs | Release-specific sales history and price statistics by condition | The marketplace list shows asking prices; use the sales history, not the lowest listing. Pressing or catalog number must match exactly. |
| Video games and some consoles | PriceCharting | Aggregated loose, complete in box, and new prices | Aggregate figures reportedly draw on sales data from several sources including eBay (verify). Loose vs complete vs new must match; recent spikes may lag. |
| Trading cards (Magic, Pokemon, Yu-Gi-Oh and others) | TCGplayer | Market price for ungraded cards | A marketplace aggregate price; graded cards and special print runs sell differently on eBay. Condition (near mint vs played) and edition must match. |
| General used goods | Mercari | Sold tab shows prices that items sold for (reported; verify) | Reported limits: loose keyword matching, no sign of whether an offer was used, old sold items may disappear (verify). |
| General used goods, local | Facebook Marketplace | Rough sense of local asking prices | No sold prices are visible, so these are asking prices only. Local pickup avoids shipping and fees, so prices skew lower or differ from eBay. |
| New and open-box items | Retail / MSRP (manufacturer site, major retailers) | A ceiling for used pricing and context for open-box | Used items rarely sell near retail; discontinued items may sell above it. Record as `source: retail` (counted as `retail_reference`). |
| Anything | eBay sold (browser) and Terapeak | The primary evidence | Best Offer accepted rows show the list price, not the sale price; see `references/pricing-method.md`. |

## How to gather

- Use web search or the browser tool. Search the exact model or catalog number plus the site name.
- Record each row in `comps.json` with `source`, `status`, price, shipping if known, condition, date, and URL.
- If a site requires login, ask the user to look up the figure or paste it. Do not guess values.
- Respect each site's terms of service. This skill does not scrape sites in bulk; it reads individual pages a user could open, or user-pasted data.

## Weighting

- Same item, same condition, sold on eBay in the last 90 days: highest weight.
- Same item sold on another marketplace: medium weight; note platform differences.
- Asking prices anywhere: use for ceiling and competition only.
- Retail: reference only.
