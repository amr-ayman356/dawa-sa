#!/usr/bin/env python3
"""Daily SFDA price refresh for دليل الدوا السعودي.

What it does, in order:
  1. Reads every page of the SFDA drug list and keeps the raw rows with the fetch date.
  2. Validates the layout. If the page changed shape it exits 1 with a loud message and
     touches nothing. A silent layout change is how a price list becomes fiction.
  3. Compares with data/drugs.json: matched, price differs, only in one.
  4. Only with --write does it update data/drugs.json, and it writes the change list
     next to it so the update can be checked afterwards.

Transport: TinyFish TinyFetch when TINYFISH_API_KEY is set (free tier: 1,000 URLs/day,
150/min), otherwise a plain HTTPS GET. Both return the same table; the TinyFish path is
what the trial proved.

Usage:
  python3 build/sfda_refresh.py                 # dry run: fetch, validate, compare, print
  python3 build/sfda_refresh.py --write         # update data/drugs.json + change list
  python3 build/sfda_refresh.py --pages 20      # small sample run for a smoke test
"""
import json, os, re, sys, time, datetime, urllib.request, collections

BASE = 'https://www.sfda.gov.sa/en/drugs-list'
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO, 'data', 'drugs.json')
SNAPDIR = os.path.join(REPO, 'data', 'snapshots')
TINY_KEY = os.environ.get('TINYFISH_API_KEY', '').strip()
HEADER = ['Scientific Name', 'Trade Name', 'Strength', 'Doesage Form', 'Price', 'Details']
UA = 'Mozilla/5.0 (compatible; dawa-sa-refresh/1.0)'
MAX_PAGES = 900
WAF_RE = re.compile(r'requested URL was rejected|Request Rejected|support ID', re.I)
BLOCKED = object()


def fail(msg):
    print('LAYOUT FAILURE: ' + msg, file=sys.stderr)
    print('Nothing was written. The SFDA list no longer looks the way the parser expects.', file=sys.stderr)
    sys.exit(1)


def blocked(msg):
    print('SOURCE BLOCKED: ' + msg, file=sys.stderr)
    print('SFDA\'s firewall rejected the requests. This is not a layout change and nothing was written.', file=sys.stderr)
    print('Wait and run again later; a burst of requests is what triggers it.', file=sys.stderr)
    sys.exit(2)


def parse_md(md):
    """Return (header_cells, rows) from one page of markdown."""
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


def fetch_tinyfish(pages):
    out = {}
    for p in pages:
        url = BASE + '?page=%d' % p
        body = json.dumps({'urls': [url], 'format': 'markdown', 'ttl': 0}).encode()
        req = urllib.request.Request('https://api.fetch.tinyfish.ai', data=body, method='POST',
                                     headers={'X-API-Key': TINY_KEY, 'Content-Type': 'application/json'})
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    j = json.loads(r.read().decode())
                res = (j.get('results') or [{}])[0]
                if res.get('text'):
                    out[p] = res['text']
                    break
                errs = [e.get('error') for e in (j.get('errors') or [])]
                print('page %d: %s' % (p, ','.join(errs) or 'no text'), file=sys.stderr)
                break
            except Exception as e:            # 429 and friends
                if attempt == 2:
                    print('page %d failed: %s' % (p, e), file=sys.stderr)
                time.sleep(3 * (attempt + 1))
        time.sleep(0.05)
    return out


def fetch_direct(pages):
    out = {}
    for p in pages:
        url = BASE + '?page=%d' % p
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={'User-Agent': UA})
                with urllib.request.urlopen(req, timeout=45) as r:
                    html = r.read().decode('utf-8', 'replace')
                md = html_to_md_table(html)
                if md is BLOCKED:
                    print('page %d: firewall rejection, backing off' % p, file=sys.stderr)
                    time.sleep(45 * (attempt + 1))
                    continue
                out[p] = md
                break
            except Exception as e:
                if attempt == 2:
                    print('page %d failed: %s' % (p, e), file=sys.stderr)
                time.sleep(2 * (attempt + 1))
        time.sleep(0.4)
    return out


def html_to_md_table(html):
    """Turn the server-rendered table into the same pipe format the parser reads."""
    body = html
    if WAF_RE.search(body[:3000]):
        return BLOCKED
    m = re.search(r'<table.*?</table>', body, re.S | re.I)
    if not m:
        return ''
    lines = []
    for tr in re.findall(r'<tr.*?</tr>', m.group(0), re.S | re.I):
        cells = []
        for td in re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', tr, re.S | re.I):
            txt = re.sub(r'<[^>]+>', ' ', td)
            txt = (txt.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&#039;', "'")
                      .replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>'))
            cells.append(re.sub(r'\s+', ' ', txt).strip())
        if cells:
            lines.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(lines)


def collect(max_pages=MAX_PAGES):
    today = datetime.date.today().isoformat()
    fetch = fetch_tinyfish if TINY_KEY else fetch_direct
    rows, page, prev_sig, pages_done = [], 1, None, 0
    header_seen = None
    while page <= max_pages:
        batch = list(range(page, min(page + 25, max_pages + 1)))
        got = fetch(batch)
        if not got:
            blocked('nothing came back for pages %d-%d' % (batch[0], batch[-1]))
        for p in batch:
            md = got.get(p)
            if not md:
                fail('page %d came back empty' % p)
            hdr, prows = parse_md(md)
            if hdr:
                header_seen = hdr
            sig = json.dumps(prows[:3], ensure_ascii=False)
            if sig == prev_sig:                    # the site clamps past the last page
                page = max_pages + 1
                break
            prev_sig = sig
            for c in prows:
                rows.append({'page': p, 'sci': c[0], 'trade': c[1], 'strength': c[2],
                             'form': c[3], 'price': c[4], 'fetched_on': today})
            pages_done += 1
            page = p + 1
        print('pages %d, rows %d' % (pages_done, len(rows)), file=sys.stderr)
    validate(header_seen, rows, pages_done)
    return rows, pages_done


def validate(header, rows, pages_done):
    if header is None:
        fail('the table header was never found')
    if [h.lower() for h in header[:5]] != [h.lower() for h in HEADER[:5]]:
        fail('header is now %r, expected %r' % (header[:5], HEADER[:5]))
    if pages_done < 100:
        fail('only %d pages read, the list used to be about 465' % pages_done)
    per = collections.Counter(r['page'] for r in rows)
    median = sorted(per.values())[len(per) // 2]
    if not (12 <= median <= 30):
        fail('a page now carries %d rows, expected about 21' % median)
    priced = sum(1 for r in rows if re.fullmatch(r'\d+(?:\.\d+)?', r['price'].replace(',', '.')))
    if priced < 0.95 * len(rows):
        fail('only %d of %d prices parse as numbers' % (priced, len(rows)))
    if not (6000 <= len(rows) <= 14000):
        fail('row count %d is outside the expected band for the SFDA list' % len(rows))


def numkey(s):
    m = re.search(r'\d+(?:\.\d+)?', (s or '').replace(',', '.'))
    return '%g' % float(m.group(0)) if m else ''


def norm(s):
    s = re.sub(r'[^A-Z0-9]+', ' ', (s or '').upper().replace('*', ' '))
    return re.sub(r'\s+', ' ', s).strip()


def key(trade, form, strength):
    return norm(trade) + '|' + norm(form) + '|' + numkey(strength)


def compare(rows):
    app = json.load(open(DATA))
    smap = collections.defaultdict(list)
    for r in rows:
        smap[key(r['trade'], r['form'], r['strength'])].append(r)
    amap = collections.defaultdict(list)
    for i, r in enumerate(app['rows']):
        spec = r[1] or ''
        form = spec.split(' · ', 1)[1] if ' · ' in spec else ''
        amap[key(r[0], form, r[9])].append(i)
    matched = [k for k in amap if k in smap and len(amap[k]) == 1 and len(smap[k]) == 1]
    diffs, same = [], 0
    for k in matched:
        i, s = amap[k][0], smap[k][0]
        old = float(app['rows'][i][7] or 0)
        new = float(s['price'].replace(',', '.') or 0)
        if abs(old - new) < 0.005:
            same += 1
        else:
            diffs.append({'i': i, 'trade': app['rows'][i][0], 'spec': app['rows'][i][1],
                          'old': old, 'new': new, 'delta': round(new - old, 2)})
    return app, amap, smap, matched, same, diffs


def main():
    write = '--write' in sys.argv
    max_pages = MAX_PAGES
    if '--pages' in sys.argv:
        max_pages = int(sys.argv[sys.argv.index('--pages') + 1])
    rows, pages_done = collect(max_pages)
    if max_pages < 100:
        print(json.dumps({'pages': pages_done, 'rows': len(rows), 'sample': rows[:3]}, ensure_ascii=False, indent=1))
        return
    app, amap, smap, matched, same, diffs = compare(rows)
    a_only = [k for k in amap if k not in smap]
    s_only = [k for k in smap if k not in amap]
    summary = {'fetched_on': rows[0]['fetched_on'], 'pages': pages_done, 'sfda_rows': len(rows),
               'app_rows': len(app['rows']), 'app_asOf': app.get('asOf'),
               'matched': len(matched), 'price_same': same, 'price_differs': len(diffs),
               'app_only': len(a_only), 'sfda_only': len(s_only)}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    os.makedirs(SNAPDIR, exist_ok=True)
    stamp = rows[0]['fetched_on']
    json.dump(rows, open(os.path.join(SNAPDIR, 'sfda-%s.json' % stamp), 'w'), ensure_ascii=False)
    if not write:
        print('dry run: nothing written except the snapshot')
        return
    for d in diffs:
        r = app['rows'][d['i']]
        r[7] = d['new']
        units = r[10]
        r[11] = round(d['new'] / units, 4) if units and units > 1 and d['new'] > 0 else 0
    app['asOf'] = stamp
    app['count'] = len(app['rows'])
    json.dump(app, open(DATA, 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump({'asOf': stamp, 'summary': summary, 'changes': diffs},
              open(os.path.join(REPO, 'docs', 'price_changes_%s.json' % stamp), 'w'),
              ensure_ascii=False, indent=1)
    print('wrote data/drugs.json: %d prices updated' % len(diffs))


if __name__ == '__main__':
    main()
