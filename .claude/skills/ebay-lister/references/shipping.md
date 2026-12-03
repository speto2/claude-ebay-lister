# Shipping

Never hardcode or recall carrier rates. Rates, surcharges, and eBay label discounts change. Look up current figures for this seller and label them as estimates.

## 1. Gather package facts

- Weight in pounds and ounces, weighed with the packaging if possible.
- Packed dimensions (length x width x height, inches). Girth and dimensional weight can make a light but bulky box expensive.
- Fragile? Liquid? Battery or magnet? Value (insurance, signature)? Some items have carrier restrictions; check the carrier's rules if unsure.
- Packaging materials the user has (box, poly mailer, bubble wrap). Include packaging cost in the profit estimate if material is bought.

If the user cannot measure now, estimate from the item category and say the estimate is rough; ask them to confirm before posting.

## 2. Look up rates

- Origin: `ship_from_zip` from `seller.local.json`. Use a few destination ZIPs across zones (near, mid-country, far coast) to bracket the range; pick a representative middle zone for the estimate.
- Sources, in order of preference:
  1. eBay's own shipping calculator or label prices shown in the listing form or Seller Hub (rates shown there are what the user will pay).
  2. The carrier's online rate calculator (for the seller's `default_carrier`, for example USPS, UPS, FedEx).
  3. If neither is reachable, ask the user to read the price off the listing form or label page.
- Record: service name, price, delivery estimate, source, and date looked up.

## 3. Choose how to charge

- **Free shipping**: the item price absorbs the cost. Many buyers prefer it (heuristic). Fees apply to what the buyer pays, so fold the cost in and recompute with `fees.py` rather than just adding it.
- **Buyer pays flat or calculated shipping**: buyer total = price + shipping; compare against comps on buyer total.
- **Local pickup only**: allowed by eBay as an option for large items; do not put contact details in the listing.
- Heavy or oversized items: freight or local pickup may be the only reasonable option; flag it before pricing.

Feed the numbers to `fees.py`: `--shipping-cost` is what the seller pays the carrier, `--shipping-charged` is what the buyer pays the seller.

## 4. Handling time and tracking

- Use `default_handling_days` from `seller.local.json` unless the user says otherwise; handling time should be one the seller can reliably meet.
- Prefer services with tracking, especially above low-value items. Insurance or signature for high-value items is the user's decision; state the cost.

## 5. International

By default sell to the domestic marketplace only. If the user wants international shipping, tell them the costs, customs forms, and the extra international fee in `fees.py` (`--international`), and let them decide.
