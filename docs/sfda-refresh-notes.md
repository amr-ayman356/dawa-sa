# SFDA price refresh: the four ways this fails silently

Notes for whoever picks this up next. Written 1 January 2027, after building and
running the first full refresh against دليل الدوا السعودي (amr-ayman356/dawa-sa).

The code will be replaced. These failure modes will not.

---

## What exists today

- `build/sfda_refresh.py` reads all 460 pages of the SFDA drug list, validates the
  layout, compares against `data/drugs.json`, and with `--write` updates prices and
  writes `docs/price_changes_YYYY-MM-DD.json`. Exit 1 = layout change (nothing
  written). Exit 2 = the source blocked us (nothing written).
- The daily workflow is **not in the repo yet.** It is written but held until the two
  requirements at the end of this file are met, so nothing runs on a schedule today.
- Verified baseline, 1 January 2027, from a plain-HTTPS sweep of 459 pages read
  15:00-15:06 EET and then re-read page by page: 9,188 rows in the app, 9,177 rows read
  from the list, 7,386 matched on trade name + form + strength (7,360 identical, 26
  differing), 729 ambiguous keys, 104 app rows with no row in the list, 123 list rows
  with no app row. 25 prices were real moves (22 up, 3 down), and each one was
  confirmed by re-reading the SFDA page it came from. ROLITAC 5 mg reads 2350.808 in
  the app against 2350.80 on the list: a rounding artefact of the December build, not
  a price change, left alone.

## 1. The WAF blocks bursts

SFDA's firewall answers a burst of requests with "The requested URL was rejected.
Please consult with your administrator. Your support ID is: ..." and a fresh ID each
time. It is an HTML page with a 200 status, so a naive parser sees a page with no
table and can mistake it for a layout change. It blocked TinyFetch after about 50
pages and our own machine after 53 pages, and the block outlasted five minutes.

Why it is silent: the block returns success status codes. Only the body says no.
What to do: `sfda_refresh.py` detects the rejection text and exits 2 (SOURCE
BLOCKED), which the workflow retries. Pace the requests; do not parallelise hard.
If a future implementation stops distinguishing this from a layout change, the daily
job will either alarm every day or, worse, "succeed" with a partial snapshot.

## 2. The list's membership drifts

The list is not a fixed set. On 1 January, ORENCIA 250MG and every ABATACEPT entry
were on page 1 at 14:45 and were nowhere in the 460 pages at 15:02. Two sweeps
fifteen minutes apart disagreed on about fifty rows. The ordering within a sweep is
stable, so this is the list itself changing, not shuffling.

Why it is silent: a diff that deletes rows missing from the list would quietly
remove real drugs, and the app would look fine.
What to do: compare by identity (trade name + form + strength), only ever update a
price on a confirmed match, and never delete a row because it vanished. Report the
residue as a count, not as a change.

## 3. Browser routes cannot reach Saudi government domains

The cloud browser could not open `www.sfda.gov.sa` or `developer.sfda.gov.sa` on
either config tried (route failure, then a TLS timeout at the provider's proxy), and
`example.com` failed on the same lease, so it is the exit route, not the sites. Our
own machine reached `www.sfda.gov.sa` (until the WAF) but fails the TLS handshake to
`developer.sfda.gov.sa`. Only the research fetch path reaches the developer portal,
and it cannot submit a form.

Why it is silent: a route failure looks like a site outage, and someone will keep
retrying instead of changing approach.
What to do: do not plan browser work against Saudi government domains. Pull the
list over plain HTTPS from a runner that can reach it, which GitHub Actions can.

## 4. The official API needs him, not us

SFDA publishes a Registered Drug Service (developer.sfda.gov.sa): open data, JSON,
bearer token, product list and search by barcode, registration number or keyword.
That is the durable answer, because it removes the scrape, the WAF and the drift.

What it gives that the scrape does not: a stable, documented enumeration of
registered products with their fields, instead of 460 HTML pages whose membership
changes under you, and no firewall to negotiate.

What he would need to do: register on the developer portal with his own identity.
That is a Saudi government portal, so it may ask for a company, an ID or a national
number, and it may need manual approval. It was not attempted from here, and no form
was filled. Cost: nothing.

Why it is silent: without the API the scrape keeps working, just worse, so nobody
notices the standing risk until the day it breaks.

## 5. A sweep can look complete and be wrong

The first full sweep on 1 January reported 35 price moves and a drugs.json was built
from them. Re-reading the live list for those same 35 rows showed the old price still
in place on 25, a third value on one, and no match at all for 7. Two agreed. The same
script run over a plain-HTTPS sweep of the same pages reproduced the live site on every
row sampled, so the comparison was sound and the fetching was not: that sweep had 9,119
rows against 9,177 from a clean sweep, and its residue counts were 49 and 48 against
104 and 123.

Why it is silent: a bad fetch still returns a table, so the layout check passes and the
comparison reads as confident. Nothing in the output says "these prices are not what
the site says".

What to do: never trust a sweep on its own numbers. Re-read the page for every row you
are about to change and write only the ones that match on the second read. That is why
the 1 January data file carries 25 changes rather than 35.

## One open question, deliberately not acted on

These are in the SFDA list and not in the app, and none was added: HYDROLYTE ORAL
REHYDRATION SOLUTION, WATER FOR INJECTION (two entries), WATER FOR IRRIGATION,
STERILE WATER FOR IRRIGATION, COMPOUND SODIUM LACTATE INFUSION, BALANCED
ELECTROLYTES pH 7.4 solution for infusion, CERNEVIT, CATALIN OPH. SOLUTION, MIXAVIT
TAB. Most look like deliberate exclusions (irrigation water, diluents, vitamins).
Adding them silently would change the app's contents without anyone deciding.

---

## Requirements before the workflow lands

1. **Do not commit on days when no price moved, and do not grow the public repo by a
   snapshot every day.** Today the script writes `data/snapshots/sfda-YYYY-MM-DD.json`
   on every run and the commit step stages `data/snapshots` unconditionally, so the job
   commits every day even when nothing changed, contradicts its own "commits only when
   prices moved" note, and triggers a Pages rebuild daily. Each snapshot is about 1.5 MB,
   so the public repo grows roughly 0.5 GB a year for no reader's benefit. Stage the
   snapshot only when at least one price actually changed, or keep snapshots out of the
   repo entirely with a retention rule somewhere else.

2. **A failure must not open a new issue every day.** The failure step creates a fresh
   issue on every failed run, so a week of failures is seven identical issues and the
   real one gets lost. Before creating, look for an open issue with the same title and
   comment on it instead; open a new one only when none is open.
