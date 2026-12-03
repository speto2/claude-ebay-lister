# Photos

## Reading photos

1. List the files in `listings/<slug>/photos/`. Read each image (JPEG and PNG can be read directly).
2. For each image, extract only what is legible: brand, model or part number, size, capacity, labels, markings, text on packaging, visible accessories, visible flaws.
3. Write down two lists: "read from photos" and "could not read or not visible". Ask the user about the second list; never fill gaps from guesses.
4. Photos can contain personal data (addresses on boxes, serial numbers, faces, license plates, shipping labels). Do not copy that into `listing.md` or the log, and remind the user to crop or cover it before posting.

## HEIC and other formats

HEIC/HEIF files (common from phones) cannot be read directly.

1. Check for converters: `command -v heif-convert magick`.
2. If `heif-convert` exists: `heif-convert in.heic out.jpg`. If `magick` exists: `magick in.heic out.jpg`. Write the JPEGs into `listings/<slug>/photos/converted/`, leaving originals untouched, then read those.
3. If neither exists, ask the user to install libheif tools (package often named `libheif-examples` or `libheif-tools`) or ImageMagick built with HEIC support, or to export JPEGs from their phone or photo app. Do not install system packages without asking.

## Suggest missing shots

Compare what exists against the category intake list (`references/intake-*.md`) and name the specific missing shots, most valuable first. Typical set: front, back, sides, label with model number, close-ups of each flaw, everything included, and a scale reference.

## Photo checklist for `listing.md`

Mark each item done, missing, or not applicable:

- Main photo: whole item, clear background, good light, item fills the frame
- All sides / angles
- Label, model plate, or tag
- Each flaw close up (and mentioned in Condition)
- Everything included in the sale
- Measurements shot (clothing, bags) or scale reference
- Working/powered-on shot (electronics)
- Personal information cropped or hidden (serial numbers, addresses, faces)

## eBay photo rules and specs (third-party sources; verify against eBay's picture policy before relying on them)

- At least one photo; reported minimum 500 px on the longest side, with about 1600 px recommended for zoom (verify).
- Reported up to 24 photos free on most listings and up to 12 MB per file (verify).
- No borders, added text, watermarks, or placeholder images. Stock photos are generally not acceptable for used items (verify).
- Plain background and natural light usually photograph best. Show real flaws; hidden flaws cause returns and disputes.
