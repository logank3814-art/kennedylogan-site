#!/usr/bin/env python3
"""Refresh listings.json for kennedylogan.com from meyerlucas.com.

Runs on GitHub Actions every 3 hours. Uses only the Python standard library.
- Reads the "Current Listings" cards on the Meyer Lucas home page.
- Keeps Florida listings only (drops overseas ones).
- Featured = Kennedy's own listings (FEATURED below, plus any found on her
  RateMyAgent profile), removed automatically once sold or gone.
- Never writes an empty page: if fewer than 5 listings are found, it stops.
"""
import html, json, re, sys, urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

SITE = "https://www.meyerlucas.com/"
DETAIL = "https://meyerlucas.com/properties/"
SOLD_FILE = "sold.json"  # Kennedy's own closed sales (her listings that sell are added automatically)
RMA = "https://www.ratemyagent.com/real-estate-agent/kennedy-logan-b1tero/sales"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"}

# Kennedy's own listings, by Meyer Lucas listing ID (end of the listing link).
# Extra details shown on her featured cards. Add new IDs here any time.
FEATURED = {
    "B26080659": {"tag": "Downtown West Palm Beach condo",
                  "desc": "Walkable downtown living in the Courtyards in CityPlace, steps from shops, dining and the Brightline station."},
    "B26072865": {"tag": "Jupiter Farms acreage", "specs": ["5.66 acres", "Pond", "Zoned AR"],
                  "desc": "Fully fenced, mostly cleared land with a pond just under an acre, ready for a custom estate or horses."},
}

def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", "replace")

def clean(t):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))).strip()

def first(pat, s):
    m = re.search(pat, s, re.S)
    return clean(m.group(1)) if m else ""

def money(p):
    try: return int(re.sub(r"[^\d]", "", p) or 0)
    except ValueError: return 0

def tidy_addr(a):
    # "720 S Sapodilla Avenue 204, West Palm Beach, FL 33401" -> ("720 S Sapodilla Avenue #204", "West Palm Beach, FL 33401")
    parts = [x.strip() for x in a.split(",")]
    street, city = parts[0], ", ".join(parts[-2:]) if len(parts) >= 3 else ", ".join(parts[1:])
    street = re.sub(r"\b(?:Unit|Apt|Ste|Suite)\s+", "#", street, flags=re.I)
    m = re.match(r"^(.*\b(?:Avenue|Ave|Street|St|Drive|Dr|Road|Rd|Boulevard|Blvd|Lane|Ln|Court|Ct|Circle|Cir|Way|Place|Pl|Terrace|Ter|Trail|Highway|Hwy|A1A|Trace)\b)\s+([A-Za-z]?\d+[A-Za-z]?)$", street, re.I)
    if m: street = f"{m.group(1)} #{m.group(2)}"
    if "#" in street:  # drop a unit number repeated inside the street name
        unit = street.split("#")[-1].strip()
        street = re.sub(rf"\s{re.escape(unit)}\s", " ", street.split("#")[0] + " ").strip() + f" #{unit}"
    words = []
    for w in street.split():
        if re.fullmatch(r"\d+(ST|ND|RD|TH)", w, re.I): w = w[:-2] + w[-2:].lower()
        elif w.isupper() and len(w) > 2 and not any(c.isdigit() for c in w) and w not in ("A1A",): w = w.capitalize()
        words.append(w)
    return " ".join(words), city

def detail_status(slug):
    """Status, sold date and price from a Meyer Lucas listing page."""
    try:
        p = get(DETAIL + slug)
    except Exception:
        return None, None, None
    val = lambda title: first(rf'copy__title">\s*{title}\s*</div>\s*<div class="[^"]*copy__value">(.*?)</div>', p)
    price = first(r'class="[^"]*price[^"]*"[^>]*>\s*(\$[\d,]+)', p)
    return val("Property Status"), val("Date Sold"), price

def parse_cards(page):
    cards = {}
    for b in re.split(r'<li class="properties-slider-card splide__slide', page)[1:]:
        b = b.split('<li class="properties-slider-card splide__slide')[0][:8000]
        link = first(r'href="(/properties/[^"]+)"', b)
        if not link or link in cards: continue
        cards[link] = {
            "slug": link.split("/properties/", 1)[1],
            "photo": first(r'<img src="([^"]+)"', b),
            "status_raw": first(r'card__tag[^>]*>(.*?)</span>', b),
            "price": first(r'card__price">(.*?)</p>', b),
            "address": first(r'card__address">(.*?)</p>', b),
            "features": [clean(x) for x in re.findall(r'card__feature[^>]*>(.*?)</li>', b)],
        }
    return list(cards.values())

def details(feats, addr):
    beds = baths = sqft = ""
    for f in feats:
        fl = f.lower()
        if "bed" in fl: beds = re.sub(r"[^\d.]", "", f)
        elif "bath" in fl: baths = re.sub(r"[^\d.]", "", f)
        elif "sq" in fl: sqft = re.sub(r"[^\d,]", "", f)
    bits = [f"{beds} bd" if beds else "", f"{baths} ba" if baths else "", f"{sqft} sq ft" if sqft else ""]
    bits = [x for x in bits if x]
    if bits: return " · ".join(bits), beds, baths, sqft
    return ("Commercial" if re.search(r"highway|hwy|dixie|commercial", addr, re.I) and "Kanner" not in addr else "Land"), beds, baths, sqft

def icon(addr, d):
    if d in ("Land",): return "land"
    if d == "Commercial": return "shop"
    return "condo" if "#" in addr else "house"

def main():
    page = get(SITE)
    raw = parse_cards(page)
    listings = []
    for c in raw:
        if not re.search(r",\s*FL\s+\d{5}", c["address"]): continue  # Florida only
        st = c["status_raw"].lower()
        if "sold" in st or "closed" in st or "leased" in st: continue
        kind = "lease" if ("lease" in st or "/mo" in c["price"].lower()) else "sale"
        status = "Under contract" if "contract" in st else "Pending" if "pending" in st else ""
        street, city = tidy_addr(c["address"])
        d, beds, baths, sqft = details(c["features"], street)
        price = c["price"]
        if kind == "lease" and "/mo" not in price.lower(): price = price + "/mo"
        lid = c["slug"].rsplit("-", 1)[-1].upper()
        listings.append({"id": lid, "kind": kind, "addr": street, "city": city, "price": price,
                         "details": d, "icon": icon(street, d), "status": status,
                         "slug": c["slug"], "photo": c["photo"], "beds": beds, "baths": baths, "sqft": sqft})
    if len(listings) < 5:
        print(f"Only {len(listings)} listings found; not updating.", file=sys.stderr)
        return 1

    # Kennedy's listings: the FEATURED list plus anything active on her RateMyAgent profile.
    mine = set(FEATURED)
    try:
        rma = get(RMA)
        for block in re.split(r"(?i)\bFor Sale\b|\bUnder Contract\b|\bPending\b", rma)[1:]:
            m = re.search(r"(\d+)/(\d+[^,<]*?),", block[:400]) or re.search(r"(\d+ [^,<]+),", block[:400])
            if not m: continue
            text = m.group(0).lower()
            for l in listings:
                num = l["addr"].split()[0]
                unit = l["addr"].split("#")[-1] if "#" in l["addr"] else ""
                if num in text and (not unit or unit.lower() in text):
                    mine.add(l["id"])
    except Exception as e:
        print(f"RateMyAgent check skipped: {e}", file=sys.stderr)

    featured, sale, lease = [], [], []
    for l in listings:
        if l["id"] in mine:
            extra = FEATURED.get(l["id"], {})
            specs = extra.get("specs") or [x for x in [f"{l['beds']} beds" if l["beds"] else "", f"{l['baths']} baths" if l["baths"] else "", f"{l['sqft']} sq ft" if l["sqft"] else ""] if x]
            featured.append({"tag": extra.get("tag", l["city"]), "price": l["price"], "addr": l["addr"], "city": l["city"],
                             "specs": specs, "desc": extra.get("desc", ""), "status": l["status"], "slug": l["slug"], "photo": l["photo"]})
            continue
        row = {k: l[k] for k in ("addr", "city", "price", "details", "icon", "status", "slug", "photo")}
        (lease if l["kind"] == "lease" else sale).append(row)
    order = list(FEATURED)
    featured.sort(key=lambda f: order.index(f["slug"].rsplit("-", 1)[-1].upper()) if f["slug"].rsplit("-", 1)[-1].upper() in order else len(order))
    sale.sort(key=lambda r: money(r["price"]), reverse=True)
    lease.sort(key=lambda r: money(r["price"]), reverse=True)

    et = datetime.now(ZoneInfo("America/New_York"))
    try:
        old = json.load(open("listings.json"))
    except Exception:
        old = {}

    # When one of Kennedy's featured listings leaves the site and its page says Sold, add it to her sold list.
    try:
        sold = json.load(open(SOLD_FILE))
    except Exception:
        sold = []
    before = json.dumps(sold, sort_keys=True)
    active = {l["slug"] for l in listings}
    known = {x.get("slug") for x in sold if x.get("slug")}
    for f in old.get("featured", []):
        if f["slug"] in active or f["slug"] in known:
            continue
        st, ds, pr = detail_status(f["slug"])
        if st and "sold" in st.lower():
            try:
                closed = datetime.strptime(ds, "%B %d, %Y").strftime("%Y-%m-%d")
            except Exception:
                closed = et.strftime("%Y-%m-%d")
            sold.append({"addr": f["addr"], "city": f["city"], "price": pr or f["price"], "closed": closed,
                         "side": "Represented the seller", "photo": f["photo"], "slug": f["slug"]})
            print(f"Moved to Recently Sold: {f['addr']}")
    sold.sort(key=lambda x: x.get("closed", ""), reverse=True)
    if json.dumps(sold, sort_keys=True) != before:
        json.dump(sold, open(SOLD_FILE, "w"), ensure_ascii=False, indent=1)

    data = {"updated": et.strftime("%B %-d, %Y at %-I:%M %p ET"), "featured": featured, "sale": sale, "lease": lease}
    if {k: old.get(k) for k in ("featured", "sale", "lease")} == {k: data[k] for k in ("featured", "sale", "lease")}:
        print("No changes.")
        return 0
    json.dump(data, open("listings.json", "w"), ensure_ascii=False, indent=1)
    print(f"Updated: {len(featured)} featured, {len(sale)} for sale, {len(lease)} for lease.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
