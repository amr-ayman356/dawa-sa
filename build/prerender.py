#!/usr/bin/env python3
"""Generate static, crawlable HTML for one Dawa app (Egypt or Saudi).

Reads ./data/drugs.json and ./index.html, writes:
  d/<slug>/index.html   one page per drug, price in the HTML
  sitemap.xml
  robots.txt            (adds the Sitemap: line)
  index.html            home text + JSON-LD + canonical, edited in place
Nothing about the app itself changes: app.js, app.css and data stay untouched.

Usage:
  python3 build/prerender.py --app eg --out .
  python3 build/prerender.py --app sa --out /tmp/preview/aeo-sa \
      --base https://amr-ayman356.github.io/dawa-preview/aeo-sa --copy-assets
"""
import argparse
import json
import os
import re
import shutil
import unicodedata

APPS = {
    "eg": {
        "site": "دليل الدوا",
        "h1": "دليل سريع لأدوية السوق المصري",
        "sub": "ابحث بالاسم التجاري أو بالمادة الفعالة، وشوف البدائل بنفس التركيب مرتبة بالسعر.",
        "country": "مصر",
        "cur": "ج.م",
        "cur_code": "EGP",
        "regulator": "هيئة الدواء المصرية",
        "reg_url": "https://eservices.edaegypt.gov.eg/EDASearch/SearchRegDrugs.aspx",
        "reg_link_text": "تحقق من صنف في موقع هيئة الدواء",
        "data_src": "بيانات مسجلة",
        "lang": "ar",
    },
    "sa": {
        "site": "دليل الدوا السعودي",
        "h1": "دليل سريع لأدوية السوق السعودي",
        "sub": "ابحث بالاسم التجاري أو المادة الفعالة أو الشركة، وشاهد البدائل بنفس الشكل والتركيز مرتبة بالسعر.",
        "country": "السعودية",
        "cur": "ر.س",
        "cur_code": "SAR",
        "regulator": "الهيئة العامة للغذاء والدواء",
        "reg_url": "https://www.sfda.gov.sa/ar/drugs-list",
        "reg_link_text": "قائمة الأدوية البشرية — الهيئة العامة للغذاء والدواء",
        "data_src": "قائمة الأدوية البشرية المسجلة",
        "lang": "ar",
    },
}

AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
             "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

ROUTE_AR = {
    "ORAL.SOLID": "فموي — صلب", "ORAL.LIQUID": "فموي — سائل", "TOPICAL": "استخدام خارجي",
    "INJECTION": "حقن", "EYE": "قطرة عين", "EAR": "قطرة أذن", "RECTAL": "شرجي",
    "VAGINAL": "مهبلي", "SPRAY": "بخاخ", "MOUTH": "فموي — غرغرة", "SOAP": "صابون",
    "EFF": "فموي — فوار", "UNKNOWN": "غير محدد",
}
UNIT_WORDS = {"قرص": "قرص", "كبسولة": "كبسولة", "كيس": "كيس", "لبوسة": "لبوسة",
              "أمبول": "أمبول", "لاصقة": "لاصقة", "مل": "مل", "جم": "جم"}

ALT_CAP = 8


def esc(s):
    return (str(s) if s is not None else "").replace("&", "&amp;").replace("<", "&lt;") \
        .replace(">", "&gt;").replace('"', "&quot;")


def money(n):
    if n is None:
        return "—"
    v = round(float(n) * 100) / 100
    return str(int(v)) if v == int(v) else f"{v:.2f}"


def per_unit(n):
    if not n:
        return ""
    return f"{n:.3f}" if n < 1 else f"{n:.2f}"


def has_unit_line(r):
    return r[11] > 0 and (r[10] > 1 or r[12] in ("مل", "جم"))


def asof_label(asof):
    m = re.match(r"^(\d{4})-(\d{2})", asof or "")
    if not m:
        return asof or ""
    mi = int(m[2]) - 1
    return f"{AR_MONTHS[mi]} {m[1]}" if 0 <= mi < 12 else asof


def month_bounds(asof):
    """(first day, last day) of the month the prices belong to."""
    m = re.match(r"^(\d{4})-(\d{2})", asof or "")
    if not m:
        return "", ""
    import calendar
    y, mo = int(m[1]), int(m[2])
    return f"{y:04d}-{mo:02d}-01", f"{y:04d}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}"


def slugify(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:70].strip("-")


def build_slugs(rows):
    slugs, seen = [], {}
    for r in rows:
        base = slugify(f"{r[0]} {r[1]}") or "drug"
        n = seen.get(base, 0) + 1
        seen[base] = n
        slugs.append(base if n == 1 else f"{base}-{n}")
    return slugs


def group_by_sci(rows):
    g = {}
    for i, r in enumerate(rows):
        g.setdefault(r[3], []).append(i)
    return g


def use_unit_price(items, rows):
    with_ppu = sum(1 for i in items if rows[i][11] > 0)
    return with_ppu >= max(2, -(-len(items) * 7 // 10))


def alternatives(idx, rows, groups, slugs):
    """Same active ingredient, same form + strength, cheapest unit price first."""
    r = rows[idx]
    sci = r[3]
    if sci is None or sci < 0:
        return [], 0
    peers = groups.get(sci, [])
    same = [i for i in peers if i != idx and rows[i][8] == r[8] and (rows[i][9] or "") == (r[9] or "")]
    by_unit = use_unit_price(same, rows) if same else False
    same.sort(key=lambda i: (rows[i][11] or float("inf")) if by_unit else rows[i][7])
    best = (rows[same[0]][11] or float("inf")) if (same and by_unit) else (rows[same[0]][7] if same else None)
    out = []
    for pos, i in enumerate(same[:ALT_CAP]):
        rr = rows[i]
        p = (rr[11] or None) if by_unit else rr[7]
        diff = 0
        if by_unit and best and p and p > best:
            diff = round((p / best - 1) * 100)
        out.append((slugs[i], rr, pos == 0, diff))
    return out, max(0, len(peers) - 1 - len(same))


def drug_jsonld(idx, r, slug, base, app, rows, forms, dct, asof):
    name_ar = r[2] or r[0]
    url = f"{base}/d/{slug}/"
    sci = dct["sci"][r[3]] if 0 <= r[3] < len(dct["sci"]) else ""
    mfr = dct["mfr"][r[4]] if 0 <= r[4] < len(dct["mfr"]) else ""
    form = forms.get(r[8], "")
    strength = r[9] or ""
    dosage = " ".join(x for x in [strength, form] if x).strip()
    graph = [
        {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": app["site"], "item": f"{base}/"},
                {"@type": "ListItem", "position": 2, "name": name_ar, "item": url},
            ],
        },
        {
            "@type": "Drug",
            "name": r[0],
            "alternateName": name_ar,
            "url": url,
            "offers": {
                "@type": "Offer",
                "price": f"{float(r[7]):.2f}",
                "priceCurrency": app["cur_code"],
                "availability": "https://schema.org/InStock",
                "url": url,
                "validFrom": month_bounds(asof)[0],
                "priceValidUntil": month_bounds(asof)[1],
            },
        },
    ]
    drug = graph[1]
    if sci:
        drug["activeIngredient"] = sci
    if mfr:
        drug["manufacturer"] = {"@type": "Organization", "name": mfr}
    if dosage:
        drug["dosageForm"] = dosage
    return json.dumps({"@context": "https://schema.org", "@graph": graph},
                      ensure_ascii=False, separators=(",", ":"))


PAGE = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{url}">
<meta name="robots" content="{robots}">
<meta name="theme-color" content="#0b6b57">
<link rel="icon" href="{rel}icons/icon-192.png">
<link rel="stylesheet" href="{rel}assets/app.css">
<link rel="stylesheet" href="{rel}assets/static.css">
<script type="application/ld+json">{ld}</script>
</head>
<body class="seo">
<header class="hdr"><div class="wrap hdr-in"><div class="hdr-top">
<a class="brand" href="{rel}" aria-label="{site}"><span class="mark" aria-hidden="true"></span><span class="brand-t">{site}</span></a>
<span class="hdr-note">أسعار وبدائل الأدوية</span>
</div></div></header>
<main class="wrap">
<nav class="crumbs" aria-label="مسار التصفح"><a href="{rel}">{site}</a> <span aria-hidden="true">›</span> <span>{name_en}</span></nav>
<div class="dp-top">
<h1 class="dp-name">{name_ar}</h1>
<div class="dp-en ltr">{name_en}</div>
{spec}
</div>
<div class="price-card">
<div><div class="pl-k">السعر المرجعي</div><div class="pl-v num">{price} <i>{cur}</i></div>
<div class="pl-d">آخر تحديث للأسعار: {asof_label}</div></div>
{unit}
</div>
<div class="facts">{facts}</div>
<div class="note"><b>تنبيه:</b> هذه معلومات مرجعية فقط وليست توصية طبية. السعر المرجعي من بيانات {asof_label} وقد يكون تغيّر. السعر الرسمي تحدده {regulator}، والمرجع النهائي هو السعر المطبوع على العلبة. <a class="eda-link" href="{reg_url}" target="_blank" rel="noopener noreferrer">{reg_link_text}</a></div>
{alts}
<p class="app-cta"><a href="{rel}#/d/{idx}">افتح هذا الدواء في التطبيق</a> — بحث وبدائل تفاعلية، ويعمل بدون إنترنت بعد أول فتح.</p>
</main>
<footer class="wrap ft">
<p class="ft-line">بيانات مرجعية للاستخدام المهني. الأسعار الرسمية المرجعية وقد تتغير — تحقق من السعر قبل الصرف.</p>
<p class="ft-line">الأسعار من {data_src} آخر تحديث {asof_label}.</p>
</footer>
</body>
</html>
"""


def render_drug(idx, r, slug, base, app, rows, forms, dct, groups, slugs, asof, robots="index,follow"):
    rel = "../../"
    url = f"{base}/d/{slug}/"
    name_en = r[0] or ""
    name_ar = r[2] or r[0] or ""
    sci = dct["sci"][r[3]] if 0 <= r[3] < len(dct["sci"]) else ""
    mfr = dct["mfr"][r[4]] if 0 <= r[4] < len(dct["mfr"]) else ""
    cls = dct["cls"][r[5]] if 0 <= r[5] < len(dct["cls"]) else ""
    route = ROUTE_AR.get(dct["route"][r[6]] if 0 <= r[6] < len(dct["route"]) else "", "")
    form = forms.get(r[8], "")
    alts, other_forms = alternatives(idx, rows, groups, slugs)

    if name_ar.strip() == name_en.strip() or not name_ar.strip():
        title = f"{name_en} — السعر والبدائل | {app['site']}"
    else:
        title = f"{name_ar} ({name_en}) — السعر والبدائل | {app['site']}"
    desc = (f"{name_en} {r[1]}".strip() + f": السعر المرجعي {money(r[7])} {app['cur']} "
            f"من بيانات {asof_label(asof)}.")
    if sci:
        desc += f" المادة الفعالة: {sci[:70]}."
    desc += f" {len(alts)} بديل بنفس المادة الفعالة."

    facts = []
    if sci:
        facts.append(f'<dl class="fact"><dt>المادة الفعالة</dt><dd><span class="ltr">{esc(sci)}</span></dd></dl>')
    if mfr:
        facts.append(f'<dl class="fact"><dt>الشركة</dt><dd><span class="ltr">{esc(mfr)}</span></dd></dl>')
    formline = esc(form) + (f' · <span class="ltr">{esc(r[9])}</span>' if r[9] else "")
    if form:
        facts.append(f'<dl class="fact"><dt>الشكل والتركيز</dt><dd>{formline}</dd></dl>')
    if r[10]:
        unit_word = UNIT_WORDS.get(r[12], "")
        facts.append(f'<dl class="fact"><dt>العبوة</dt><dd><span class="num">{esc(money(r[10]))}</span> {esc(unit_word)}</dd></dl>')
    if route:
        facts.append(f'<dl class="fact"><dt>طريقة الاستخدام</dt><dd>{esc(route)}</dd></dl>')
    if cls:
        facts.append(f'<dl class="fact"><dt>التصنيف</dt><dd><span class="ltr">{esc(cls)}</span></dd></dl>')

    unit = ""
    if has_unit_line(r):
        unit = (f'<div class="pl-side"><div class="u num">{per_unit(r[11])} {app["cur"]}</div>'
                f'<div class="uk">سعر {esc(r[12])}</div></div>')

    if alts:
        items = []
        for aslug, rr, is_best, diff in alts:
            badge = '<span class="badge">الأرخص</span>' if is_best else ""
            up = (f'<small>{per_unit(rr[11])} / {esc(rr[12])}</small>' if has_unit_line(rr) else "")
            df = f'<small class="diff" dir="ltr">+{diff}%</small>' if diff else ""
            spec_html = (' · <span class="ltr">' + esc(rr[1]) + "</span>") if rr[1] else ""
            items.append(
                f'<a class="alt" href="../{aslug}/"><div><div class="an">{esc(rr[2] or rr[0])}{badge}</div>'
                f'<div class="ab">{esc(rr[0])}{spec_html}</div></div>'
                f'<div class="ap"><b class="num">{money(rr[7])}</b>{up}{df}</div></a>')
        more = ""
        if other_forms:
            more = (f'<p class="note quiet">و{other_forms} دواء آخر بنفس المادة الفعالة بأشكال أو تركيزات مختلفة، '
                    f'موجودة في التطبيق ومش بدائل مباشرة.</p>')
        alts_html = (f'<section><h2 class="sec-t">البدائل بنفس المادة الفعالة · {len(alts)} دواء</h2>'
                     f'<p class="lead-note">مقارنة سعر بس: الأرخص والفرق بيتحسبوا جوّه نفس الشكل والتركيز بالظبط.</p>'
                     f'<div class="card list">{"".join(items)}</div>{more}</section>')
    else:
        alts_html = ('<section><h2 class="sec-t">البدائل بنفس المادة الفعالة</h2>'
                     '<p class="note quiet">لا تتوفر بدائل مسجلة بنفس المادة الفعالة لهذا الدواء في القاعدة.</p></section>')

    return PAGE.format(
        title=esc(title), desc=esc(desc), url=url, rel=rel, site=app["site"], ld=drug_jsonld(
            idx, r, slug, base, app, rows, forms, dct, asof),
        name_ar=esc(name_ar), name_en=esc(name_en),
        spec=f'<div class="dp-spec ltr">{esc(r[1])}</div>' if r[1] else "",
        robots=robots, price=money(r[7]), cur=app["cur"], asof_label=esc(asof_label(asof)), unit=unit,
        facts="".join(facts), regulator=app["regulator"], reg_url=app["reg_url"],
        reg_link_text=app["reg_link_text"], alts=alts_html, idx=idx,
        data_src=app["data_src"])


HOME_BLOCK = """<div class="hero"><h1>{h1}</h1><p>{sub}</p></div>
<div class="fact-strip"><div><span>أدوية</span><b class="num">{count}</b></div><div><span>آخر تحديث للأسعار</span><b>{asof}</b></div><div><span>إعلانات</span><b>لا يوجد</b></div></div>
<div class="sec-t">إزاي تستخدمه</div>
<div class="card pad"><ol class="how"><li>اكتب اسم الدواء أو المادة الفعالة، بالعربي أو الإنجليزي.</li><li>افتح صفحة الدواء: السعر المرجعي، وأقرب البدائل بنفس الشكل والتركيز مرتبة بسعر الوحدة.</li><li>ثبّت التطبيق على الشاشة الرئيسية، ويفتح بعد كده بدون إنترنت.</li></ol></div>
<div class="note"><b>تنبيه:</b> الأسعار المرجعية الرسمية وقد تتغير، والبيانات للاستخدام المهني كمرجع فقط. لا تُستخدم كتوصية علاجية — القرار النهائي للطبيب أو الصيدلي.</div>
"""

HOME_BLOCK_SA = """<div class="hero"><h1>{h1}</h1><p>{sub}</p></div>
<div class="fact-strip"><div><span>أدوية</span><b class="num">{count}</b></div><div><span>آخر تحديث للأسعار</span><b>{asof}</b></div><div><span>إعلانات</span><b>لا يوجد</b></div></div>
<div class="sec-t">كيف تستخدمه</div>
<div class="card pad"><ol class="how"><li>اكتب اسم الدواء أو المادة الفعالة أو الشركة، بالعربي أو الإنجليزي.</li><li>افتح صفحة الدواء: السعر المرجعي، والبدائل بنفس المادة الفعالة والشكل والتركيز مرتبة بسعر الوحدة.</li><li>ثبّت التطبيق على الشاشة الرئيسية، ويعمل بعدها بدون إنترنت.</li></ol></div>
<div class="note"><b>المصدر:</b> قائمة الأدوية البشرية المسجلة في الهيئة العامة للغذاء والدواء، والأسعار كما وردت فيها بتاريخ {asof}. <a class="eda-link" href="{reg_url}" target="_blank" rel="noopener noreferrer">{reg_link_text}</a><br><b>تنبيه:</b> الأسعار المرجعية الرسمية وقد تتغير، والبيانات للاستخدام المهني كمرجع فقط. لا تُستخدم كتوصية علاجية — القرار النهائي للطبيب أو الصيدلي.</div>
"""


def home_jsonld(app, base, count, asof):
    return json.dumps({
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebSite",
                "name": app["site"],
                "url": f"{base}/",
                "inLanguage": "ar",
                "potentialAction": {
                    "@type": "SearchAction",
                    "target": {
                        "@type": "EntryPoint",
                        "urlTemplate": f"{base}/#/s/{{search_term_string}}",
                    },
                    "query-input": "required name=search_term_string",
                },
            },
            {
                "@type": "Organization",
                "name": app["site"],
                "url": f"{base}/",
                "logo": f"{base}/icons/icon-192.png",
            },
        ],
    }, ensure_ascii=False, separators=(",", ":"))


START = "<!-- prerender:home:start -->"
END = "<!-- prerender:home:end -->"


def update_home(path, block, ld, base, noindex=False):
    with open(path, encoding="utf-8") as f:
        html = f.read()
    # static home block inside #view, replaced on load by app.js
    if START in html:
        html = re.sub(re.escape(START) + r".*?" + re.escape(END), START + block + END, html, flags=re.S)
    else:
        html = html.replace('<main id="view" class="wrap" aria-live="polite"></main>',
                            '<main id="view" class="wrap" aria-live="polite">' + START + block + END + '</main>')
    if noindex:
        if 'name="robots"' in html:
            html = re.sub(r'<meta name="robots" content="[^"]*">', '<meta name="robots" content="noindex,nofollow">', html)
        else:
            html = html.replace("<head>", '<head>\n<meta name="robots" content="noindex,nofollow">', 1)
    # canonical
    canon = f'<link rel="canonical" href="{base}/">'
    if 'rel="canonical"' in html:
        html = re.sub(r'<link rel="canonical" href="[^"]*">', canon, html)
    else:
        html = html.replace("</title>", "</title>\n" + canon, 1)
    # json-ld
    ld_tag = f'<script type="application/ld+json">{ld}</script>'
    if 'application/ld+json' in html:
        html = re.sub(r'<script type="application/ld\+json">.*?</script>', ld_tag, html, flags=re.S)
    else:
        html = html.replace("</head>", ld_tag + "\n</head>", 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    return len(html)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", required=True, choices=["eg", "sa"])
    ap.add_argument("--out", default=".")
    ap.add_argument("--base", default=None)
    ap.add_argument("--copy-assets", action="store_true")
    ap.add_argument("--src", default=".")
    ap.add_argument("--noindex", action="store_true", help="mark generated pages noindex (preview builds)")
    args = ap.parse_args()

    app = APPS[args.app]
    base = args.base or ("https://amr-ayman356.github.io/dawa" if args.app == "eg"
                         else "https://amr-ayman356.github.io/dawa-sa")
    out = os.path.abspath(args.out)

    with open(os.path.join(args.src, "data", "drugs.json"), encoding="utf-8") as f:
        data = json.load(f)
    rows, forms, dct, asof = data["rows"], data["forms"], data["dict"], data["asOf"]

    slugs = build_slugs(rows)
    groups = group_by_sci(rows)

    ddir = os.path.join(out, "d")
    os.makedirs(ddir, exist_ok=True)
    urls = [f"{base}/"]
    for i, r in enumerate(rows):
        page = render_drug(i, r, slugs[i], base, app, rows, forms, dct, groups, slugs, asof,
                           "noindex,nofollow" if args.noindex else "index,follow")
        pdir = os.path.join(ddir, slugs[i])
        os.makedirs(pdir, exist_ok=True)
        with open(os.path.join(pdir, "index.html"), "w", encoding="utf-8") as f:
            f.write(page)
        urls.append(f"{base}/d/{slugs[i]}/")

    landing = "https://amr-ayman356.github.io/dawa-landing/dawa" if args.app == "eg" \
        else "https://amr-ayman356.github.io/dawa-landing/dawa-sa"
    urls.append(f"{landing}/")

    with open(os.path.join(out, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for u in urls:
            f.write(f"<url><loc>{u}</loc></url>\n")
        f.write("</urlset>\n")

    with open(os.path.join(out, "robots.txt"), "w", encoding="utf-8") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\n")

    if args.copy_assets:
        os.makedirs(os.path.join(out, "assets"), exist_ok=True)
        os.makedirs(os.path.join(out, "icons"), exist_ok=True)
        for name in ("app.css", "app.js", "static.css"):
            shutil.copy2(os.path.join(args.src, "assets", name), os.path.join(out, "assets", name))
        for name in os.listdir(os.path.join(args.src, "icons")):
            shutil.copy2(os.path.join(args.src, "icons", name), os.path.join(out, "icons", name))
        shutil.copy2(os.path.join(args.src, "index.html"), os.path.join(out, "index.html"))
        # the app itself, so the preview copy is usable, not just crawlable
        for name in ("manifest.webmanifest", "sw.js"):
            srcf = os.path.join(args.src, name)
            if os.path.exists(srcf):
                shutil.copy2(srcf, os.path.join(out, name))
        os.makedirs(os.path.join(out, "data"), exist_ok=True)
        shutil.copy2(os.path.join(args.src, "data", "drugs.json"), os.path.join(out, "data", "drugs.json"))

    if not os.path.exists(os.path.join(out, "index.html")):
        shutil.copy2(os.path.join(args.src, "index.html"), os.path.join(out, "index.html"))
        # the app itself, so the preview copy is usable, not just crawlable
        for name in ("manifest.webmanifest", "sw.js"):
            srcf = os.path.join(args.src, name)
            if os.path.exists(srcf):
                shutil.copy2(srcf, os.path.join(out, name))
        os.makedirs(os.path.join(out, "data"), exist_ok=True)
        shutil.copy2(os.path.join(args.src, "data", "drugs.json"), os.path.join(out, "data", "drugs.json"))
    block = (HOME_BLOCK if args.app == "eg" else HOME_BLOCK_SA).format(
        h1=app["h1"], sub=app["sub"], count=f"{len(rows):,}",
        asof=asof_label(asof), reg_url=app["reg_url"], reg_link_text=app["reg_link_text"])
    size = update_home(os.path.join(out, "index.html"), block,
                       home_jsonld(app, base, len(rows), asof), base, args.noindex)

    print(json.dumps({
        "app": args.app, "base": base, "out": out, "drugs": len(rows),
        "pages": len(urls), "sitemap_urls": len(urls), "home_bytes": size,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
