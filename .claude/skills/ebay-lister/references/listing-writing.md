# Writing the listing

The output is `listings/<slug>/listing.md`, which the user copies into eBay's listing form. Nothing is posted by this skill.

## Title (80 characters maximum)

eBay allows up to 80 characters in a title (eBay developer documentation). Spaces and punctuation count.

- Put the most searched words first: Brand + Model/Product + key identifiers (size, capacity, color, edition, part number) + condition words only when they help buyers (for example "New", "Sealed", "For Parts").
- Use words buyers type. Take wording from the best-matching sold listings and the item's own label, not from marketing guesses.
- Use the characters available, but never pad with irrelevant or speculative terms. Do not add brand names the item is not (that is keyword spam, which eBay prohibits).
- No ALL CAPS shouting, no symbol spam (!!!, ***), no contact info or URLs, no subjective filler ("L@@K", "wow", "rare" unless truly so).
- Count the characters of the final title and report the count (for example "74/80").

Example shape: `Brand Model 128GB Unlocked Black Smartphone Good Condition Works Fully`

## Category and item specifics

- Category: leaf category from `ebay_api.py categories` (or the listing form in browser-only mode).
- Item specifics: a table of Name | Value, required ones first (`ebay_api.py aspects --category-id N` gives names, required flag, and allowed values). Use allowed values exactly as eBay spells them. Fill what the photos and user confirm; write "Does not apply" only where eBay offers it; never invent values. Leave unknown optional specifics out and list them under open questions.

## Condition

- Pick the eBay condition value the category allows (for example New, Open box, Certified/Seller refurbished, Used, For parts or not working). Code names vary by category; if unsure, list the closest and ask the user to confirm in the form.
- Write a condition description (short, factual): what works, cosmetic state, every flaw, what is missing. Mirror the photos. "Light scratches on the back" is better than "good condition".
- If something was not tested, say "not tested", never "works".

## Description

- Plain text or simple HTML. No scripts, iframes, forms, plug-ins, or other active content: eBay does not permit active content and blocks or removes it from listings. No external links and no contact information (eBay's links and contact-information policies; verify current wording). No promotion of off-eBay sales.
- Mobile-friendly: short paragraphs, bullet lists, no fixed-width layouts, no large embedded images (images go in the photo uploader).
- Structure: one-line summary; what is included; condition and flaws; key specs; measurements (clothing); what is not included; shipping and return note. Keep claims verifiable.
- Match tone to the user; do not overhype. Do not state authenticity, rarity, or provenance without evidence.
- Do not include the seller's name, address, serial numbers, or IMEIs.

## Shipping and returns

- Handling time from `default_handling_days`, carrier and service from `references/shipping.md`, who pays shipping, package weight and dimensions.
- Returns from `returns_policy` in `seller.local.json`, or the user's choice. Offering returns can raise buyer confidence; the user decides.

## Price and format

State list price, format (fixed or auction), Best Offer setting with auto-accept and auto-decline amounts, and the markdown schedule, all from `references/format-strategy.md`.

## Template for `listing.md`

````markdown
# <slug>

## Title
<title> (<n>/80)

## Category
<category path> (id <id or "to confirm in listing form">)

## Item specifics
| Name | Value | Source (photo / user / eBay allowed value) |
|---|---|---|

Open questions: <specifics or facts still unknown, or "none">

## Condition
eBay condition: <value>
Condition description: <text>

## Price & format
- Format: <Buy It Now | Auction (duration, start price)>
- List price: $<price> (band: <quick|recommended|patient>, confidence: <high|medium|low>)
- Best Offer: <off | on: auto-accept $<x>, auto-decline $<y>>
- Markdown schedule: <days and prices, or "none">

## Description
<plain text or simple HTML, ready to paste>

## Shipping & returns
- Handling: <days> business days
- Shipping: <free | buyer pays $<x> via <carrier/service>>, package <weight>, <LxWxH> in
- Returns: <policy>

## Pricing evidence
Sold comps used: <n> | Active comps seen: <n> | Excluded: <n lots>, <n parts>, <n condition mismatch>, <n outliers>, <n invalid> | Accepted Best Offers (upper bound only): <n>
Sell-through: <value and how it was measured> | Confidence: <level> | Warnings: <list or none>

| Source | Status | Price | Shipping | Condition | Date | URL |
|---|---|---|---|---|---|---|

## Photos checklist
- [ ] ... (from references/photos.md)

## Fees & profit
Fee data as of: <date from fees.py output or "unverified">
| List price | Fees | Shipping cost | Payout | Profit | Margin |
|---|---|---|---|---|---|
Notes/warnings: <fees.py warnings, shipping estimate source and date>
````

## Final check before showing the user

- Title is 80 characters or fewer.
- Every fact in the description traces to the user or the photos.
- No usernames, links, contact info, scripts, serial numbers, or addresses.
- Price, fees, and comps numbers match the script output exactly.
- Open questions and low-confidence warnings are visible, not buried.
