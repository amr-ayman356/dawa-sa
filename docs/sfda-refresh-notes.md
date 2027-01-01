# SFDA price refresh: how this fails silently

Notes for whoever picks this up next. Written 1 January 2027, after building,
breaking and rebuilding the first refresh of دليل الدوا السعودي
(amr-ayman356/dawa-sa).

The code will be replaced. These failure modes will not.

---

## What exists today

- `build/sfda_refresh.py` reads all ~460 pages of the SFDA drug list over plain
  HTTPS, checks the source, compares against `data/drugs.json`, re-reads every
  candidate price change on the live site, and only then writes. Exit 1 = source
  failure (nothing written). Exit 2 = the firewall blocked us (nothing written).
- `.github/workflows/sfda-refresh.yml` runs it daily at 03:17 UTC, commits only
  when a confirmed price moved, retries once after 20 minutes on exit 2, and
  comments on an existing open issue instead of opening a new one every day.
- The blast-radius guard (2% of matched prices, or 200 rows) is a default, not a
  wall: raise it for one run with `--max-changes` / `--max-change-share`, or from
  the Actions tab's run inputs. Raise it only after reviewing a sample by hand,
  because a genuine ministry-wide re-pricing and a bad source look identical.
- Verified baseline from the first published refresh (1 January 2027), from a
  complete read of all 460 pages: 9,197 list rows against 9,188 published; 7,406
  matched on trade name + form + strength; 7,380 identical; 26 differ, of which 25
  are real moves and one is a rounding artefact; 84 published rows absent from the
  list and 123 list rows absent from the app, all left untouched; 729 ambiguous keys
  excluded from price updates.

## 1. A fetch route can return a table that is not the live page

This is the one that actually bit, and it is the reason the guard in the script
exists. On 1 January, a research fetch route returned page after page of
well-formed tables, 20 rows each, correct header, correct column order, no block
page, no retry, no short page, and 33 of 35 prices that were not the prices the
live site showed at the same minute. The same route served the same wrong value on
two sweeps fifteen minutes apart, so it was systematic, not a flake.

Why it is silent: nothing about the shape of the page is wrong. Row counts, headers
and column order all pass. Only a second, independent read of the same product
catches it.

What to do: the script now re-reads every candidate change on the live site by
product name (`?TradeName=`) and keeps a change only if that second read agrees. It
also refuses the whole run when more than 2% of matched prices moved, or more than
200 rows did. Never write a price that has been read once.

A footnote on that first sweep, because it is the same lesson in a smaller form: its
own page cache was missing one page out of 460. Nothing failed, nothing warned, and
the 20 products on that page were counted as absent from the list - 104 absent rows
instead of the true 84 - until the page was re-read. A missing page and a stale page
look identical in the summary. Treat a jump in the residue counts as a symptom, not
as a fact about the world.

## 2. The firewall blocks bursts

SFDA answers a burst with "The requested URL was rejected. Please consult with your
administrator. Your support ID is: ..." and a fresh ID each time. It is an HTML page
with a 200 status, so a naive parser sees a page with no table and can mistake it
for a layout change. It stopped TinyFetch after about 50 pages and a direct pull
after 53, and the block outlasted five minutes.

Why it is silent: the block returns success status codes. Only the body says no.
What to do: detect the rejection text, exit 2, back off, retry once much later. Do
not parallelise hard. Pace plain HTTPS at about one request every half second.

## 3. The list's membership drifts

The list is not a fixed set. On 1 January, ORENCIA 250MG and every ABATACEPT entry
were on page 1 at 14:45 and were nowhere in the 460 pages at 15:02. Two sweeps
fifteen minutes apart disagreed on about fifty rows. Ordering within a sweep is
stable, so this is the list itself changing.

Why it is silent: a diff that deletes rows missing from the list would quietly
remove real drugs, and the app would look fine.
What to do: compare by identity (trade name + form + strength), only ever update a
price on a confirmed match, and never delete a row for being absent. Report the
residue as a count, not as a change.

## 4. Browser routes cannot reach Saudi government domains

The cloud browser could not open `www.sfda.gov.sa` or `developer.sfda.gov.sa` on
either config tried (route failure, then a TLS timeout at the provider's proxy), and
`example.com` failed on the same lease, so it is the exit route, not the sites. Our
own machine reached `www.sfda.gov.sa` but fails the TLS handshake to
`developer.sfda.gov.sa`. Only the research fetch path reaches the developer portal,
and it cannot submit a form.

Why it is silent: a route failure looks like a site outage, and someone will keep
retrying instead of changing approach.
What to do: do not plan browser work against Saudi government domains. The GitHub
runner reaches the list fine: 469 pages in four minutes, no rejection.

## 5. The official API needs him, not us

SFDA publishes a Registered Drug Service (developer.sfda.gov.sa): open data, JSON,
bearer token, product list and search by barcode, registration number or keyword.
That is the durable answer, because it removes the scrape, the firewall and the
drift.

What it gives that the scrape does not: a stable, documented enumeration of
registered products instead of 460 HTML pages whose membership changes under you.
What he would need to do: register on the developer portal with his own identity.
It is a Saudi government portal, so it may ask for a company, an ID or a national
number, and it may need manual approval. It was not attempted from here and no form
was filled. Cost: nothing.

Why it is silent: without the API the scrape keeps working, just worse, so nobody
notices the standing risk until the day it breaks.

## Transport decision

Plain HTTPS from the GitHub runner is the transport for the daily read. The TinyFish
branch has been deleted from the script, not left dormant behind an environment
variable: a route we have seen serve a page that is not the live page should not be
one variable away from running. TinyFish is out of that path: SFDA's firewall rejects a 460-page burst from it after about 50
pages, and no transport's reputation is worth trusting over a second read of the
data. TinyFish stays useful for small one-off reads and spot checks, where its live
fetch and clean extraction are good.

## One open question, deliberately not acted on

These are in the SFDA list and not in the app, and none was added: HYDROLYTE ORAL
REHYDRATION SOLUTION, WATER FOR INJECTION (two entries), WATER FOR IRRIGATION,
STERILE WATER FOR IRRIGATION, COMPOUND SODIUM LACTATE INFUSION, BALANCED
ELECTROLYTES pH 7.4 solution for infusion, CERNEVIT, CATALIN OPH. SOLUTION, MIXAVIT
TAB. Most look like deliberate exclusions (irrigation water, diluents, vitamins).
Adding them silently would change the app's contents without anyone deciding.
