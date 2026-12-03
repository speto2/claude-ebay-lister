# Format strategy

Everything here is a heuristic unless marked as an eBay rule. Offer the recommendation with one-line reasoning and let the user decide.

## Buy It Now vs auction

| Situation | Lean toward |
|---|---|
| Clear sold range, plenty of comps, common item | Buy It Now at the recommended price (Good 'Til Cancelled; fixed-price listings renew until sold or ended, verify per category) |
| Rare, in demand, hard to price, few comps | Auction with a low-to-moderate start and 7 days, ending on a day when buyers are active |
| Need to move fast, accept a lower price | Quick band, Buy It Now with Best Offer, or a short auction with a realistic start |
| Low-demand item | Auction rarely creates price discovery with few bidders; use fixed price and let it run |
| Heavy or expensive to ship | Fixed price so the buyer sees the total up front |

eBay auction facts (verify current rules in the listing form): durations of 1, 3, 5, 7, or 10 days are offered; a 1-day auction may require a minimum seller feedback score; a Buy It Now price on an auction is generally required to be well above the starting price (reported as at least 30 percent on ebay.com; verify); reserve prices carry an extra, non-refundable fee. Ask the listing form for the current terms.

Auction start price: a start at or below the quick band invites bidding but risks a sale below your floor. Never start an auction below the profit floor unless the user accepts a possible loss. The floor is computed with `fees.py net` (profit at or above the user's minimum, which can be zero for clearance).

## Best Offer

Best Offer lets buyers send offers. eBay rules (from its developer documentation, verify in the listing form): the auto-accept amount must be below the Buy It Now price, the auto-decline (minimum offer) must be at or below the auto-accept amount, and auto-decline is not available in every category.

Heuristic thresholds, tied to the recommended price R and a profit floor F (the lowest price at which `fees.py net` still shows the profit the user wants, or break-even if they do not care):

- Allow offers when the item is common, sells at a range, or you are willing to negotiate. Skip it for highly liquid items priced at the market floor, or when the margin is thin.
- Auto-accept: about 90 percent of the list price, but never below F. Common seller advice is 85 to 90 percent (third-party, not an eBay rule).
- Auto-decline: about 70 percent of the list price, but never below F. Common advice is 65 to 70 percent (third-party).
- List price: set the list price a little above R (about 5 to 10 percent) if offers are allowed, so that accepting a typical offer still lands near R. Check with `fees.py net --price <accept price>`.
- Counter-offers: the counter must be lower than the Buy It Now price and higher than the buyer's offer (eBay rule, verify). Offers expire after 24 hours (verify).

Accepted Best Offers show publicly as the original list price with a strike-through, so your own log should record the real price (`log.py sold --price`).

## Markdown schedule if unsold

Offer a schedule, adjustable by the user. Example (heuristic):

- Day 0: list at the recommended price or a bit above if Best Offer is on.
- Day 14 with low watchers or no offers: re-check comps; consider a drop of about 5 to 10 percent, never below F.
- Day 30: move toward the quick band or relist with improved title and photos.
- Day 45 and beyond: quick band, an auction, or accept a clearance price and end the listing.

Always check whether title, photos, category, or item specifics are the problem before dropping the price. Record each change with `log.py update --slug <slug> --list-price <new> --notes "..."`.

## Promoted listings

eBay offers optional promoted-listing ad rates that add to fees (`fees.py net --promoted-rate`). Do not recommend them by default. If the user wants them, show profit with and without, and explain that the fee is charged only on sales attributed to the ad (verify current terms on eBay).
