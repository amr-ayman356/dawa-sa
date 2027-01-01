#!/usr/bin/env python3
"""Daily SFDA price refresh for دليل الدوا السعودي.

Order of work:
  1. Read every page of the SFDA drug list (plain HTTPS, paced).
  2. Check the source is really the list before trusting a single price:
     header names, rows per page, price parse rate, total row band, and the
     share of known product identities from the last published data.
  3. Compare against data/drugs.json.
  4. Re-read EVERY candidate price change on its own page, by product name,
     and keep only the ones the second read confirms.
  5. Refuse to write if the number of changes is implausibly large, which is
     what a stale or substituted source looks like.
  6. Only with --write: update data/drugs.json, write the change list, and
     write one dated snapshot. No change, no snapshot, no commit.

Why step 4 exists: on 1 January 2027 a different fetch route returned tables
that looked perfect, page after page, and carried 33 wrong prices. Nothing
about the shape of those pages gave it away. Only re-reading the product on
the live site did. Never write a price that has been read once.

Exit codes: 0 ok, 1 layout/source failure (nothing written), 2 source blocked.
"""
import json, os, re, sys, time, datetime, urllib.request, urllib.parse, collections

BASE = 'https://www.sfda.gov.sa/en/drugs-list'
SEARCH = 'https://www.sfda.gov.sa/en/drugs-list?TradeName='
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO, 'data', 'drugs.json')
SNAPDIR = os.path.join(REPO, 'data', 'snapshots')
SNAP_KEEP_DAYS = 30
HEADER = ['Scientific Name', 'Trade Name', 'Strength', 'Doesage Form', 'Price', 'Details']
UA = 'Mozilla/5.0 (compatible; dawa-sa-refresh/2.0)'
MAX_PAGES = 900
WAF_RE = re.compile(r'requested URL was rejected|Request Rejected|support ID', re.I)
BLOCKED = object()

# Guard rails
MIN_IDENTITY_OVERLAP = 0.90     # share of known products that must still appear
MAX_ROW_DRIFT = 0.15            # row count vs the published data
MAX_CHANGE_SHARE = float((os.environ.get('SFDA_MAX_CHANGE_SHARE') or '').strip() or '0.02')  # share of matched prices
MAX_CHANGES = int((os.environ.get('SFDA_MAX_CHANGES') or '').strip() or '200')            # rows, absolute


def fail(msg):
    print('SOURCE FAILURE: ' + msg, file=sys.stderr)
    print('Nothing was written.', file=sys.stderr)
    sys.exit(1)


def blocked(msg):
    print('SOURCE BLOCKED: ' + msg, file=sys.stderr)
    print('SFDA\'s firewall rejected the requests. Not a layout change; nothing written.', file=sys.stderr)
    sys.exit(2)


def parse_md(md):
    header, rows = None, []
    for line in md.split('\n'):
        t = line.strip()
        if not t.startswith('|'):
            continue
        cells = [c.strip() for c in t.strip('|').split('|')]
        if cells and all(re.fullmatch(r':?-{2,}:?', c or '-') for c in cells):
            continue
        if header is None and cells and cells[0] == 'Scientific Name':
            header = cells[:6]
            continue
        if len(cells) < 5:
            continue
        rows.append(cells[:6])
    return header, rows


def html_to_md_table(html):
    if WAF_RE.search(html[:3000]):
        return BLOCKED
    m = re.search(r'<table.*?</table>', html, re.S | re.I)
    if not m:
        return ''
    lines = []
    for tr in re.findall(r'<tr.*?</tr>', m.group(0), re.S | re.I):
        cells = []
        for td in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', tr, re.S | re.I):
            txt = re.sub(r'<[^>]+>', ' ', td)
            for a, b in [('&nbsp;', ' '), ('&amp;', '&'), ('&#039;', "'"), ('&quot;', '"'), ('&lt;', '<'), ('&gt;', '>')]:
                txt = txt.replace(a, b)
            cells.append(re.sub(r'\s+', ' ', txt).strip())
        if cells:
            lines.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(lines)


def get(url, tries=4):
    """Markdown for a URL, BLOCKED if the firewall kept rejecting it, else '' on failure.

    The block signal must survive to the caller: a rejected page is an empty page, and
    an empty page that reaches the sweep looks like a layout failure, which is the wrong
    alarm and skips the retry that would have fixed it.
    """
    saw_block = False
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'en'})
            with urllib.request.urlopen(req, timeout=45) as r:
                html = r.read().decode('utf-8', 'replace')
            md = html_to_md_table(html)
            if md is BLOCKED:
                saw_block = True
                print('firewall rejection (%s), backing off' % url, file=sys.stderr)
                time.sleep(20 * (attempt + 1))
                continue
            return md
        except Exception as e:
            print('fetch failed (%s): %s' % (url, e), file=sys.stderr)
            time.sleep(3 * (attempt + 1))
    return BLOCKED if saw_block else ''


def collect(max_pages=MAX_PAGES):
    today = datetime.date.today().isoformat()
    rows, page, prev_sig, pages_done, header_seen = [], 1, None, 0, None
    while page <= max_pages:
        md = get(BASE + '?page=%d' % page)
        if md is BLOCKED:
            blocked('the firewall rejected page %d after %d pages' % (page, pages_done))
        if not md:
            fail('page %d came back empty after %d pages' % (page, pages_done))
        hdr, prows = parse_md(md)
        if hdr:
            header_seen = hdr
        sig = json.dumps(prows[:3], ensure_ascii=False)
        if sig == prev_sig:
            break                                  # the site clamps past the last page
        prev_sig = sig
        for c in prows:
            rows.append({'page': page, 'sci': c[0], 'trade': c[1], 'strength': c[2],
                         'form': c[3], 'price': c[4], 'fetched_on': today})
        pages_done += 1
        page += 1
        if pages_done % 50 == 0:
            print('pages %d, rows %d' % (pages_done, len(rows)), file=sys.stderr)
        time.sleep(0.4)
    if max_pages >= 100:            # a small --pages run is a smoke test, not a sweep
        validate_shape(header_seen, rows, pages_done)
    return rows, pages_done


def validate_shape(header, rows, pages_done):
    if header is None:
        fail('the table header was never found')
    if [h.lower() for h in header[:5]] != [h.lower() for h in HEADER[:5]]:
        fail('header is now %r, expected %r' % (header[:5], HEADER[:5]))
    if pages_done < 100:
        fail('only %d pages read; the list has been about 460' % pages_done)
    per = collections.Counter(r['page'] for r in rows)
    median = sorted(per.values())[len(per) // 2]
    if not (12 <= median <= 30):
        fail('a page now carries %d rows, expected about 20' % median)
    priced = sum(1 for r in rows if re.fullmatch(r'\d+(?:\.\d+)?', r['price'].replace(',', '.')))
    if priced < 0.95 * len(rows):
        fail('only %d of %d prices parse as numbers' % (priced, len(rows)))
    if not (6000 <= len(rows) <= 14000):
        fail('row count %d is outside the expected band' % len(rows))


def numkey(s):
    m = re.search(r'\d+(?:\.\d+)?', (s or '').replace(',', '.'))
    return '%g' % float(m.group(0)) if m else ''


def norm(s):
    s = re.sub(r'[^A-Z0-9]+', ' ', (s or '').upper().replace('*', ' '))
    return re.sub(r'\s+', ' ', s).strip()


def key(trade, form, strength):
    return norm(trade) + '|' + norm(form) + '|' + numkey(strength)


def money(s):
    try:
        return float((s or '').replace(',', '.').strip())
    except ValueError:
        return None


def verify_change(trade, strength, form, price):
    """Re-read one product on the live site and confirm the price. Returns True/False/None."""
    md = get(SEARCH + urllib.parse.quote(re.sub(r'\s+', ' ', trade).strip()[:60]))
    if not md or md is BLOCKED:
        return None
    _, rows = parse_md(md)
    want = (norm(form), numkey(strength))
    for c in rows:
        if norm(c[1]) != norm(trade):
            continue
        if (norm(c[3]), numkey(c[2])) != want:
            continue
        got = money(c[4])
        if got is None:
            continue
        return abs(got - price) < 0.005
    return None


def main():
    global MAX_CHANGES, MAX_CHANGE_SHARE
    write = '--write' in sys.argv
    max_pages = int(sys.argv[sys.argv.index('--pages') + 1]) if '--pages' in sys.argv else MAX_PAGES
    if '--max-changes' in sys.argv:
        MAX_CHANGES = int(sys.argv[sys.argv.index('--max-changes') + 1])
    if '--max-change-share' in sys.argv:
        MAX_CHANGE_SHARE = float(sys.argv[sys.argv.index('--max-change-share') + 1])

    rows, pages_done = collect(max_pages)
    if max_pages < 100:
        print(json.dumps({'pages': pages_done, 'rows': len(rows), 'sample': rows[:3]}, ensure_ascii=False, indent=1))
        return

    app = json.load(open(DATA))
    today = rows[0]['fetched_on']

    # --- source identity guard: the list must still contain the products we know
    known = set()
    for r in app['rows']:
        spec = r[1] or ''
        form = spec.split(' · ', 1)[1] if ' · ' in spec else ''
        known.add(key(r[0], form, r[9]))
    seen = set(key(r['trade'], r['form'], r['strength']) for r in rows)
    overlap = len(known & seen) / float(len(known) or 1)
    if overlap < MIN_IDENTITY_OVERLAP:
        fail('only %.1f%% of known products appear in this read; the source is not the list we know' % (100 * overlap))
    if abs(len(rows) - len(app['rows'])) > MAX_ROW_DRIFT * len(app['rows']):
        fail('row count %d against %d published is outside the allowed drift' % (len(rows), len(app['rows'])))

    # --- compare
    smap = collections.defaultdict(list)
    for r in rows:
        smap[key(r['trade'], r['form'], r['strength'])].append(r)
    amap = collections.defaultdict(list)
    for i, r in enumerate(app['rows']):
        spec = r[1] or ''
        form = spec.split(' · ', 1)[1] if ' · ' in spec else ''
        amap[key(r[0], form, r[9])].append(i)
    matched = [k for k in amap if k in smap and len(amap[k]) == 1 and len(smap[k]) == 1]
    candidates, same = [], 0
    for k in matched:
        i, s = amap[k][0], smap[k][0]
        old = float(app['rows'][i][7] or 0)
        new = money(s['price'])
        if new is None:
            continue
        if abs(old - new) < 0.005:
            same += 1
        else:
            candidates.append({'row': i, 'trade': app['rows'][i][0], 'spec': app['rows'][i][1],
                               'strength': app['rows'][i][9],
                               'form': (app['rows'][i][1] or '').split(' · ', 1)[-1],
                               'old': old, 'new': new, 'page': s['page']})

    if len(candidates) > MAX_CHANGES or (matched and len(candidates) / float(len(matched)) > MAX_CHANGE_SHARE):
        fail('%d of %d matched prices moved at once, above the guard (%d rows or %.1f%%).'
             % (len(candidates), len(matched), MAX_CHANGES, 100 * MAX_CHANGE_SHARE) + '\n'
             '  Two things can look like this: a source that is not the live list, or a genuine wide revision.\n'
             '  Review a sample of the candidate pages by hand. If they are real, re-run with the guard raised,\n'
             '  for example --max-changes 2000 --max-change-share 0.5, and commit the resulting change list.\n'
             '  Do not raise it without looking: the wrong source also looks exactly like this.')

    # --- second read of every candidate, on its own page
    confirmed, unconfirmed = [], []
    for c in candidates:
        ok = verify_change(c['trade'], c['strength'], c['form'], c['new'])
        if ok is True:
            confirmed.append(c)
        else:
            unconfirmed.append(dict(c, verify='not_found' if ok is None else 'price_differs'))
        time.sleep(0.4)

    summary = {'fetched_on': today, 'pages': pages_done, 'list_rows': len(rows),
               'app_rows': len(app['rows']), 'app_asOf': app.get('asOf'),
               'identity_overlap': round(overlap, 3),
               'matched': len(matched), 'price_same': same,
               'candidates': len(candidates), 'confirmed': len(confirmed),
               'rejected_by_second_read': len(unconfirmed),
               'app_only': len([k for k in amap if k not in smap]),
               'list_only': len([k for k in smap if k not in amap])}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if unconfirmed:
        print('REJECTED BY SECOND READ:', json.dumps(unconfirmed, ensure_ascii=False)[:2000], file=sys.stderr)

    if not write:
        print('dry run: nothing written')
        return
    if not confirmed:
        print('no confirmed price change; nothing written, no snapshot, no commit')
        return

    for c in confirmed:
        r = app['rows'][c['row']]
        r[7] = c['new']
        units = r[10]
        r[11] = round(c['new'] / units, 4) if units and units > 1 and c['new'] > 0 else 0
    app['asOf'] = today
    json.dump(app, open(DATA, 'w'), ensure_ascii=False, separators=(',', ':'))
    os.makedirs(os.path.join(REPO, 'docs'), exist_ok=True)
    json.dump({'asOf': today, 'summary': summary, 'changes': confirmed},
              open(os.path.join(REPO, 'docs', 'price_changes_%s.json' % today), 'w'),
              ensure_ascii=False, indent=1)

    # snapshot only when something actually changed, and only the last 30 days
    os.makedirs(SNAPDIR, exist_ok=True)
    json.dump(rows, open(os.path.join(SNAPDIR, 'sfda-%s.json' % today), 'w'), ensure_ascii=False)
    cutoff = (datetime.date.today() - datetime.timedelta(days=SNAP_KEEP_DAYS)).isoformat()
    for f in os.listdir(SNAPDIR):
        m = re.match(r'sfda-(\d{4}-\d{2}-\d{2})\.json$', f)
        if m and m.group(1) < cutoff:
            os.remove(os.path.join(SNAPDIR, f))
    print('wrote %d verified price changes, one snapshot, and the change list' % len(confirmed))


if __name__ == '__main__':
    main()
