#!/usr/bin/env python3
"""Build data/drugs.json for دليل الدوا السعودي from an SFDA scrape.

Inputs (produced by build/scrape.md steps):
  /tmp/sfda/details.json  -> [ {id, r, t, s, st, su, f, rt, sz, szu, pt, ps, ls, pc, ds, sl,
                                stg, mf, mc, mcc, ag, a1, a2, as, ms, p}, ... ]
  /tmp/sfda/arn.json      -> [ [id, arabic_trade_name], ... ]

Output: data/drugs.json  {v, asOf, count, src, dict:{sci,mfr,cls,route}, forms, rows}
Row layout (same as the Egyptian app):
  [brandEn, spec, arName, sciIdx, mfrIdx, clsIdx, routeIdx, price, formKey, strength,
   packCount, pricePerUnit, unitWord]
"""
import json, re, sys, collections

DET = '/tmp/sfda/details.json'
ARN = '/tmp/sfda/arn.json'
OUT = '/tmp/dawa-sa/data/drugs.json'
AS_OF = sys.argv[1] if len(sys.argv) > 1 else '2026-12-06'
SRC = 'SFDA'

FORMS = [
    (r'EFFERVESCENT', 'eff'),
    (r'ORODISPERSIBLE|DISPERSIBLE|SOLUBLE', 'tablet'),
    (r'CHEWABLE', 'tablet'),
    (r'SUBUNGUAL|NAIL', 'solution'),
    (r'SUBLINGUAL', 'tablet'),
    (r'FILM[- ]COATED TABLET|F\.C\. TABLET|TABLET', 'tablet'),
    (r'CAPLET', 'caplet'),
    (r'CAPSULE', 'capsule'),
    (r'SUPPOSITOR', 'suppository'),
    (r'PESSAR|VAGINAL DELIVERY|VAGINAL RING|VAGINAL TABLET|VAGINAL CREAM', 'pessary'),
    (r'EYE DROP|OPHTHALMIC DROP|EYE OINT|OPHTHALMIC OINT', 'drops'),
    (r'EAR DROP|OTIC', 'drops'),
    (r'NASAL DROP', 'drops'),
    (r'DROP', 'drops'),
    (r'INJECTION|INFUSION|CONCENTRATE|VIAL|AMPOULE|SYRINGE|PREFILLED|PRE-FILLED', 'injection'),
    (r'ENEMA|RECTAL SOLUTION', 'solution'),
    (r'SACHET', 'sachet'),
    (r'GRANULE', 'powder'),
    (r'POWDER', 'powder'),
    (r'SYRUP', 'liquid'),
    (r'SUSPENSION', 'liquid'),
    (r'ORAL SOLUTION|ORAL LIQUID|ELIXIR|EMULSION FOR ORAL', 'liquid'),
    (r'MOUTH ?WASH|GARGLE|ORAL RINSE', 'mouthwash'),
    (r'SHAMPOO', 'shampoo'),
    (r'SOAP|CLEANSER|WASH', 'soap'),
    (r'LOTION|MILK', 'lotion'),
    (r'CREAM', 'cream'),
    (r'OINTMENT', 'ointment'),
    (r'GEL|JELLY', 'gel'),
    (r'PASTE', 'paste'),
    (r'FOAM', 'foam'),
    (r'SERUM', 'serum'),
    (r'PATCH|PLASTER', 'patch'),
    (r'SPRAY|AEROSOL|INHALER|INHALATION|NEBULI', 'spray'),
    (r'SOLUTION|SOLN|LIQUID|SUSP', 'solution'),
    (r'OIL', 'oil'),
    (r'EMULSION', 'emulsion'),
    (r'IMPLANT|DEVICE|CONDOM|DIAPHRAGM', 'other'),
]

FORM_AR = {
    'tablet': 'أقراص', 'caplet': 'أقراص', 'capsule': 'كبسولات', 'eff': 'أقراص فوارة',
    'liquid': 'شراب ومعلقات', 'drops': 'نقط', 'injection': 'حقن', 'suppository': 'لبوس',
    'cream': 'كريم', 'ointment': 'مرهم', 'gel': 'جل', 'spray': 'بخاخ', 'sachet': 'أكياس',
    'solution': 'محلول', 'lotion': 'لوشن', 'shampoo': 'شامبو', 'soap': 'صابون',
    'patch': 'لاصقة', 'powder': 'بودرة', 'mouthwash': 'غرغرة', 'nebulizer': 'بخاخ رذاذ',
    'pessary': 'لبوس مهبلي', 'foam': 'رغوة', 'serum': 'سيروم', 'oil': 'زيت',
    'paste': 'معجون', 'emulsion': 'مستحلب', 'other': 'أشكال أخرى',
}
COUNT_UNIT = {
    'tablet': 'قرص', 'caplet': 'قرص', 'capsule': 'كبسولة', 'sachet': 'كيس',
    'suppository': 'لبوسة', 'pessary': 'لبوسة', 'patch': 'لاصقة',
}
VOLUME_FORMS = {'liquid', 'drops', 'solution', 'spray', 'nebulizer', 'mouthwash', 'injection', 'serum', 'emulsion', 'oil'}
WEIGHT_FORMS = {'cream', 'ointment', 'gel', 'lotion', 'shampoo', 'soap', 'foam', 'paste'}

ROUTE_AR = [
    (r'ORAL|BUCCAL|SUBLINGUAL', 'فموي'),
    (r'PARENTERAL|INTRAVEN|INTRAMUSCULAR|SUBCUTANEOUS|INTRATHECAL|INTRA-ARTICULAR', 'حقن'),
    (r'OCULAR|OPHTHALMIC|EYE', 'قطرة عين'),
    (r'OTIC|EAR', 'قطرة أذن'),
    (r'NASAL|INTRANASAL', 'أنف'),
    (r'INHAL|RESPIRATORY|PULMONARY', 'استنشاق'),
    (r'RECTAL', 'شرجي'),
    (r'VAGINAL', 'مهبلي'),
    (r'CUTANEOUS|TOPICAL|TRANSDERMAL|DERMAL|SKIN', 'استخدام خارجي'),
    (r'URETHRAL|BLADDER|INTRAVESICAL', 'مسالك'),
]

# ATC level-1 groups (Arabic). The family section groups drugs by these.
ATC1 = {
    'A': 'الجهاز الهضمي والأيض',
    'B': 'الدم وأعضاء تكوين الدم',
    'C': 'القلب والأوعية الدموية',
    'D': 'الأمراض الجلدية',
    'G': 'الجهاز البولي والتناسلي',
    'H': 'الهرمونات ومضادات الهرمونات',
    'J': 'مضادات الميكروبات',
    'L': 'الأورام ومثبطات المناعة',
    'M': 'الجهاز العضلي الهيكلي',
    'N': 'الجهاز العصبي',
    'P': 'مضادات الطفيليات',
    'R': 'الجهاز التنفسي',
    'S': 'الحواس',
    'V': 'متفرقات',
}

AR_DIGITS = str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789')


def form_key(f):
    up = (f or '').upper()
    for rx, key in FORMS:
        if re.search(rx, up):
            return key
    return 'other'


def route_key(rt):
    up = (rt or '').upper()
    for rx, label in ROUTE_AR:
        if re.search(rx, up):
            return label
    return ''


def num(s):
    if s is None:
        return 0.0
    s = str(s).strip().replace(',', '.')
    m = re.match(r'^(\d+(?:\.\d+)?)', s)
    return float(m.group(1)) if m else 0.0


def pack_units(form, sz, szu, ps):
    """Return (units_in_pack, unit_word)."""
    szu_l = (szu or '').lower()
    ps_n = num(ps)
    sz_n = num(sz)
    if form in COUNT_UNIT:
        units = ps_n if ps_n > 1 else 1
        if units == 1 and sz_n > 1 and szu_l in ('tablet', 'tablets', 'capsule', 'capsules', 'piece', 'pieces', 'unit', 'units', 'sachet', 'sachets'):
            units = sz_n
        return units, COUNT_UNIT[form]
    if form in VOLUME_FORMS:
        if sz_n > 0 and (szu_l in ('ml', 'cc', 'milliliter', 'millilitre', 'milliliters') or szu_l == ''):
            units = sz_n * (ps_n if ps_n > 1 else 1)
            return units, 'مل'
        return (ps_n if ps_n > 1 else 1), 'وحدة'
    if form in WEIGHT_FORMS:
        if sz_n > 0 and szu_l in ('g', 'gm', 'gram', 'grams', 'mg'):
            if szu_l == 'mg':
                sz_n = sz_n / 1000.0
            units = sz_n * (ps_n if ps_n > 1 else 1)
            return units, 'جم'
        return (ps_n if ps_n > 1 else 1), 'وحدة'
    return (ps_n if ps_n > 1 else 1), 'وحدة'


def clean_brand(t):
    t = re.sub(r'\s+', ' ', (t or '').strip())
    t = t.replace('*', '').strip()
    return t


def clean_ar(s):
    s = re.sub(r'\s+', ' ', (s or '').strip()).translate(AR_DIGITS)
    return s


def main():
    det = json.load(open(DET))
    arn = dict((k, v) for k, v in json.load(open(ARN)))
    # index -> name lists, same shape as the Egyptian app's dict
    dicts = {'sci': [], 'mfr': [], 'cls': [], 'route': []}
    idx = {'sci': {}, 'mfr': {}, 'cls': {}, 'route': {}}

    def di(kind, val):
        val = (val or '').strip()
        if not val:
            return -1
        if val not in idx[kind]:
            idx[kind][val] = len(dicts[kind])
            dicts[kind].append(val)
        return idx[kind][val]

    rows = []
    form_seen = collections.Counter()
    unmapped_forms = collections.Counter()
    missing_price = 0
    for d in det:
        if not d or d.get('err') or not d.get('t'):
            continue
        form = form_key(d.get('f'))
        if form == 'other':
            unmapped_forms[d.get('f', '')] += 1
        form_seen[form] += 1
        price = num(d.get('p'))
        if price <= 0:
            missing_price += 1
        units, unit_word = pack_units(form, d.get('sz'), d.get('szu'), d.get('ps'))
        ppu = round(price / units, 4) if units > 1 and price > 0 else 0
        strength = ' '.join(x for x in [d.get('st', '').strip(), d.get('su', '').strip()] if x)
        atc = (d.get('a1') or '').strip().upper()
        cls = ATC1.get(atc[:1], '') if atc else ''
        brand = clean_brand(d.get('t'))
        ar = clean_ar(arn.get(d.get('id'), ''))
        if not ar or not re.search(r'[\u0600-\u06FF]', ar):
            ar = brand
        spec = ' · '.join(x for x in [strength, d.get('f', '')] if x)
        rows.append([
            brand, spec, ar,
            di('sci', d.get('s', '')),
            di('mfr', d.get('mc', '')),
            di('cls', cls),
            di('route', route_key(d.get('rt'))),
            price, form, strength,
            units, ppu, unit_word
        ])

    rows.sort(key=lambda r: (r[3], r[0].lower()))
    out = {
        'v': 1,
        'asOf': AS_OF,
        'count': len(rows),
        'src': SRC,
        'dict': dicts,
        'forms': FORM_AR,
        'rows': rows,
    }
    json.dump(out, open(OUT, 'w'), ensure_ascii=False, separators=(',', ':'))
    print('rows', len(rows))
    print('forms', form_seen.most_common())
    print('unmapped forms', unmapped_forms.most_common(15))
    print('missing price', missing_price)
    print('size KB', round(len(open(OUT, 'rb').read()) / 1024))


if __name__ == '__main__':
    main()
