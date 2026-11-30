# Source coverage by kind

Written 2026-07-09 after the kind-sources research push (three parallel
research passes: Reddit via arctic-shift plus live endpoint probes on
every candidate). Read this before adding or rejecting a source; the
skip list records WHY things are out, so nobody re-litigates them cold.
The operating contract for keeping sources healthy is
`docs/source-reliability.md`; the one-file recipe is
`docs/adding-a-source.md`.

## THE CURATION VERDICT (2026-07-10): reddit is research, never content

A live audit found the board's promise broken three ways: r/PKMNTCGDeals
bot announcements ("Rumored Target drop tonight", a literal
"[ Removed by moderator ]") pinned as quests, a Project Casting scam-alert
BLOG POST published as a casting call through the article fallback, and
scam-shaped posts ("TikToks $100-1600/month") among real r/slavelabour
tasks. Deep research (6 probes) plus a three-model debate (Codex, Sonnet,
Fable; blinded round) settled it:

- **Reddit is demoted to research-only, product-wide** (`research_only=True`
  on the registry entry; no sweep or refresh may run one). Two structural
  reasons beat per-lane gating: the arctic-shift mirror cannot see mod
  removals, and on marketplace subs mod removal IS the scam filter, so a
  removed scam would stay pinned for days; and gate regexes lose to an
  adaptive adversary (two gate patches shipped in two days; a new scam
  shape appeared anyway). Legal reinforces it: a monetized product
  republishing reddit content via an unauthorized mirror is the shape
  Reddit acted against with Pushshift (2024). Reddit's job here is what
  it was always best at: telling us WHERE to crawl.
  Re-entry bar: authorized Reddit API access with live post state, plus a
  validator that rejects removed/locked/deleted posts.
- **The flip lane is paused** (unanimous verdict). Drop freshness is
  minutes; the board restocks manually today, so even a verified retailer
  URL goes stale dishonestly fast, and "verified at scrape time" would be
  a false badge. Re-entry bar: the scheduler with minute-capable cadence,
  plus at least one sanctioned source (Best Buy Products API, TCGplayer
  API, or Pokemon Center poll-and-diff), plus a minutes-scale TTL.
- **The odd lane goes honestly empty** (r/slavelabour was its only
  supply). Same state as deliver: a lane with no live sources renders
  empty rather than filling with rows we can't stand behind.
  r/DoneDirtCheap inherits the reddit verdict; finding crawlable
  odd-jobs sources with real counterparties is an open research task.
- **Every row must terminate at a place you can act** (the projectcasting
  fallback that turned articles into rows is deleted). The per-row
  actionability contract (specific ask, way to act, real counterparty,
  real date) is the next trust build; rejects will land in the run log
  as rows_invalid.

**Carve-out (2026-10-08).** The owner, based in Los Angeles, approved two
subreddits as board content: r/LAjobs (odd, casting posts route to
perform) and r/castingcalls (perform). Cards show "Reddit" as the source.
The allowlist is `BOARD_SUBREDDITS` in `_reddit.py`; every subreddit
scraper derives `research_only` from it, and a test pins the set to these
two. Because the mirror can't see live mod state, both scrapers drop
posts whose body snapshotted as [removed] or [deleted], and both gate on
the post's own words (hiring statement or casting ask), house rules
(adult work, decal and account-rental scams), and explicit unpaid
wording. Every other sub stays research-only.

Principle, from the debate synthesis: scarcity is less damaging than
false actionability. Debate record:
`~/.claude-octopus/debates/.../001-board-curation/synthesis.md`.

## Live sources per kind (2026-07-11, post-supply-push)

| kind | sources | pay shape |
|---|---|---|
| skill | 20 career scrapers (incl. **EdJoin**, **CSU Careers**, 2026-10-08) + JobSpy boards | stated ranges |
| think | FocusGroups.org, **User Interviews** | per-session, stated |
| perform | AuditionsFree, Casting Networks, Project Casting, Standing Room Only, r/castingcalls (2026-10-08 carve-out), Central Casting LA link card | stated when posted |
| audience | 1iota, On Camera Audiences | never; seats are free tickets, not paid gigs |
| odd | r/LAjobs (2026-10-08 carve-out), Qwick LA link card | stated when posted |
| parttime | **Indeed part-time** (JobSpy, 2026-10-08), **Their site** (watched careers pages, 2026-10-08) | hourly, only when the posting states an amount |
| flip | none, paused by curation verdict (was r/PKMNTCGDeals) | n/a |
| deliver | none, by verdict (see below) | n/a |
| lookafter | **Sittercity** (429 postmortem fixed), **Care.com**, **UrbanSitter** | poster-set hourly ranges only |
| house | **Doctor of Credit**, **BankRewards.io** | exact stated bonuses |
| body | **ClinicalTrials.gov**, **Study Scavenger**, **Trialmed (PPD clinics)**, **Fortrea**, **ICON** | stated, up-to maps to a ceiling |
| speak | **CallingAllPapers**, **PaperCall** (B2B pilot, docs/b2b-pilot.md) | never; stated travel assistance rides in the perk note |
| pitch | **SBIR.gov**, **California Grants Portal**, **Accelerator majors (YC/Techstars/500)** (B2B pilot) | amounts only as stated; up-to = ceiling |
| party | none, by design (make your own) | n/a |

Bold = added in the kind-sources push. Every source is one decorated
file under `src/job_finder/tools/scrapers/`, lane-validated at import,
and judged per run by `GET /api/v1/scrapers/health`. r/forhire,
r/slavelabour, and r/PKMNTCGDeals stay in the tree as research tooling
(`research_only=True`); r/LAjobs and r/castingcalls are the carve-out.

## Verdicts that shaped the lineup

- **Cosign Jobs** feeds Find Work through publicly indexed posting links.
  Questboard checks a bounded number of employers' own job boards for exact
  titles and uses those postings for locations, dates, pay, and application
  links when available. Index-only results link to Cosign and carry an
  unknown verification status. This gives partial coverage without a Cosign
  account. [Job board](https://cosign.co/jobs) · [Developer guide](https://cosign.co/docs)

- **User Interviews** serves its public browse page from an open JSON
  API with compensation on every listing. The best-liked paid-research
  platform on r/beermoney. The find of the research pass.
- **Doctor of Credit is canonical for house**: r/churning treats it as
  the source of record, and its "Offer at a glance" block publishes the
  hard-pull and ChexSystems facts that ARE our catch line. BankRewards
  rides along for clean structured fields; it is a solo community tool
  that may vanish, and the health endpoint will say so if it does.
- **Clinical trials moved from think to body.** The communities have
  self-sorted: r/plassing and phase-1 forums talk confinement economics
  and hematocrit; r/focusgroups talks screeners and gift cards. Selling
  an opinion and renting a body are different quests. The alembic data
  revision refiled existing rows.
- **Deliver has no listings, only programs.** DoorDash, Instacart,
  Spark, Flex, Roadie, and GoShare are signup funnels behind interactive
  forms; no per-listing feed exists anywhere. If the lane should light
  up, the honest move is hand-curated evergreen program posters with
  saturation and waitlist caveats, which is a product decision, not a
  scraper.
- **Plasma is the same shape**: no chain publishes a structured pay
  schedule (the real rates are weight-tiered, per-center, app-only), so
  plasma belongs as evergreen program posters or not at all.
- **Flip cards mostly carry no pay on purpose.** Deal sources state a
  price (what you pay), never a profit. Rendering "not stated" on a
  drop lead is the truth of flipping, not a data gap.

## Part-time shifts near home (2026-10-08)

Owner ask: barista, boba, restaurant, retail, and event shifts near his
place (Koreatown LA). The `parttime` kind gets its own tile beside
Small jobs. Supply is `indeed-parttime`: the career path's JobSpy
wrapper, Indeed only, `job_type=parttime`, 10 miles around the saved
place, eight fixed terms (barista, cafe, boba, server, host, retail
associate, cashier, event staff). Indeed drops the part-time filter
whenever `hours_old` is sent, so the source sends none and keeps the
last 30 days by `date_posted` itself (owner call, 2026-10-08: cafe posts stay open for weeks). It drops full-time-only rows,
titles that say full-time or name a salaried role (manager, supervisor,
sous chef), and yearly pay. No saved place means no fetch.

Live probe from a residential IP, "barista" near "Koreatown, Los
Angeles, CA": 50 of 50 rows part-time (33 part-time, 17 part or full),
32 with stated hourly pay. The whole eight-term sweep took 6s and kept
100 rows (the per-source cap).

Office & data (owner ask 2026-10-08: part-time work that can lead to a
career, "mainly office work or data"): five more terms after the cafe
ones (receptionist, office assistant, data entry, bookkeeper, research
assistant) and an `office` facet on the lane. Bare "clerk" and
"coordinator" are out of the facet: live near LA, 11 of 15 clerk titles
were grocery clerks, and descriptions name "the Site Coordinator" on
cashier and after-school posts. "Assistant to the Director" no longer
trips the salaried-title drop.

Declined in the same pass, each fetched live 2026-10-08:

- **Culinary Agents**: listings are in plain HTML and robots.txt allows
  `/search/jobs`, but the agreement
  (https://culinaryagents.com/agreement) says "You will not use any
  robot, spider, scraper, or other automated means to access the
  Platform for any purpose without our express written permission."
- **Poached**: listings render by JS, `/api/v1/jobs` is 401, robots.txt
  disallows ClaudeBot and GPTBot site-wide, and the terms
  (https://poachedjobs.com/terms-of-use) ban "any robot or spider, to
  gather, catalog, or in any way duplicate" the service. Its open
  `/api/v1/feeds/indeed` XML is an employer feed built for Indeed, not a
  licence to us.
- **Snagajob**: Cloudflare 403 to plain clients, robots.txt disallows
  `/api/` and `/job-search/`, and the terms
  (https://legal.snagajob.com/#terms-of-use) ban spiders, robots,
  scrapers, and crawlers, exempting only public search engines.

## Places I'd work at: watched careers pages (2026-10-08)

Owner ask: "why didnt this show up? https://elorea.com/pages/barista-la".
ELOREA posts its Koreatown barista and scent advisor shifts only on its
own Shopify page, never on Indeed. Settings > Companies now has "Places
I'd work at": paste a careers page, Questboard reads it once to show what
it holds, then `watched-pages` (card label "Their site") reads every
watched page each quest refresh and keeps in-person rows near the saved
place (LA when none) that state part-time or hourly pay. Storage is the
local `watched_pages` table. robots.txt is checked per host before any
fetch, one request per host per second.

How a page is read lives in `scrapers/_careers_page.py`, one rule per
real site, each pinned in `tests/test_careers_page.py`: hand-off to the
existing Greenhouse, Lever, Ashby, or Workable fetcher when the page is
or links a board; schema.org JobPosting JSON-LD; the Smoothie job app
cards (ELOREA, MUJI US). Lever rows now carry Lever's stated
`salaryRange` and commitment.

Starter suggestions (one click to add, never auto-added) live in
`scrapers/data/watched_pages_starter.json`: ELOREA (Smoothie), Blue
Bottle Coffee (Lever `bluebottlecoffee`), MUJI US (Smoothie, no
California roles on 2026-10-08). Live read 2026-10-08 near Koreatown:
ELOREA 6 listed, 2 kept (Barista (LA) $22-25/hr, Scent Advisor LA
$20-25/hr); Blue Bottle 78 listed, 3 kept (two baristas $20/hr, shift
supervisor $21.25/hr); MUJI US 24 listed, 0 kept.

Hosted-board adapters (added 2026-10-08, for the San Gabriel Valley and
North Orange County search): `scrapers/_hosted_boards.py` reads four
boards through their own APIs, robots.txt checked per host through
`_polite_fetch` and paced one request per host per second. Only openings
near the saved place get a detail request (at most 25 per board). The
keep rule is the same as every watched page: part-time or hourly pay,
which keeps entry-level full-time hourly roles (sales associate, barista,
shift lead) and drops salaried and manager roles. Starter suggestions,
live read 2026-10-08:

- **Uniqlo**: Workday `fastretailing` / `retail_us_Uniqlo`, CXS search
  paged with no search text (336 listed, 17 pages). LA 17 nearby, 17 kept
  (Culver City seasonal associate $18.50/hr); San Gabriel Valley 2 kept
  (Santa Anita, Arcadia: seasonal part-time associate $18.50/hr, loss
  prevention agent $28/hr); North Orange County 2 kept (Brea Mall
  part-time associates $17.50/hr).
- **Bluestone Lane**: Paylocity board page (`window.pageData.Jobs`, 88
  listed), pay from each detail page's JobPosting JSON-LD. LA 6 kept
  (Santa Monica and LA baristas $19-26/hr); North Orange County 2 kept
  (Old Towne Orange: cook $18/hr, service professional $20-25/hr).
- **Alfred**: Rippling, api.rippling.com/platform/api/ats/v1/board/alfred/jobs
  (10 listed), job type and pay from each detail. LA 3 kept (Beverly &
  Martel PT shift lead $19.42/hr, Canon Drive PT barista $18.67/hr,
  payroll specialist $27-32/hr). No SGV or OC cafes.
- **Verve Coffee**: ADP Workforce Now public job-requisitions for cid
  6915c399-128d-4976-932a-0870c48dc09d (27 listed, pay type and range in
  the list). LA 8 kept (Barista - West 3rd $18.40-19.65/hr). No SGV or
  OC cafes. ADP's robots.txt redirects to a login page, which states no
  rules.

The Bluestone Lane and Uniqlo LA counts above read Beverly Hills, Culver
City, and Santa Monica as LA through `job_finder.place_areas` (branch
feat/sgv-oc-places); `place_reachable` uses that table when it is
present, so the SGV and North OC areas work once it merges.

Still needs an adapter:

- **Mitsuwa**: own WordPress, recruit.mitsuwa.com/explore-jobs.
- **99 Ranch**: Betterteam, behind Cloudflare.

Declined: **H Mart** (UKG Pro, HMA1000HMGBC) and **Daiso** (UKG Pro,
DAI1003DAIS): recruiting.ultipro.com's robots.txt opens with
`Disallow: /` for every agent and also disallows `*/JobBoardView`, the
path of the `LoadSearchResults` search API (checked 2026-10-08).
**Tokyo Central** (saashr robots.txt `Disallow: /`), **Olive Young**
(Cloudflare), **Rōk Coffee & Tea** (no careers page).

## Public employers for Find Work (2026-10-08)

Owner ask: entry IT and analyst roles in the San Gabriel Valley and North
Orange County. Public employers post many of these with clear pay, and
Indeed/LinkedIn miss a lot of them. Every candidate was fetched live and
its robots.txt and terms read before anything was built.

**Built** (career kind, `category="public"`, shared rules in
`_public_sector.py`, each rule pinned in `tests/test_public_sector_rules.py`):

- **EdJoin** (`edjoin.py`). The statewide school job board run by the San
  Joaquin County Office of Education. robots.txt is `Allow: /`, the site
  has no terms page banning automation (only /Home/Privacy), and the
  search page itself reads the JSON endpoint we call
  (`/Home/LoadJobs`). Covers Pasadena USD, El Monte City SD, Azusa,
  Walnut Valley, Rowland, Hacienda La Puente, Bonita, Brea Olinda,
  Fullerton SD, Anaheim, Placentia-Yorba Linda, LACOE, OCDE, and some
  community college districts (Rancho Santiago). Pay comes from the
  structured pay box (Pay Range or Single Rate plus a stated period);
  "Dependent" rows keep the stated text in the description. Postings
  open only to current employees are dropped.
- **CSU Careers** (`csu_careers.py`). All 23 Cal State campuses on one
  PageUp board; the RSS feed at
  `careers.pageuppeople.com/873/cw/en-us/rss` is the whole board (2,568
  items, ~38MB, ~17s) with full posting text. robots.txt only disallows
  test/staging paths. Campus labels map to employer and city in
  `data/csu_campuses.json` (Cal State LA, Cal Poly Pomona, Cal State
  Fullerton...). Pay is parsed only after a pay label, preferring the
  anticipated hiring range over the classification band; 866 of 2,279
  non-student rows got pay in the live check, and the rest are mostly
  lecturer rank tables that state several ranges at once (left blank on
  purpose). Student-assistant jobs are dropped.

Both skip the fetch when no saved place is in California. Live dry run,
roles IT Support Specialist / Data Analyst / Business Analyst, places
Arcadia + Fullerton: EdJoin 8 rows (8 with pay, 1.3s), CSU Careers 61
rows (33 with pay, 17s), before the pipeline's place filter.

**Declined, with evidence:**

- **NEOGOV / GovernmentJobs.com** (LA County, OC, Pasadena, Arcadia,
  Alhambra, Monterey Park, El Monte, West Covina, Fullerton, Anaheim,
  Brea). This would cover the most target employers, and the tech is
  trivial: `SearchEngine/JobsFeed?agency=lacounty` returns RSS with
  min/max salary on every item. But robots.txt is `User-agent: *
  Disallow: /` (only named search engines and IndeedJobBot allowed), and
  the terms (https://www.governmentjobs.com/home/termsofuse, section 6)
  ban any "page-scrape, robot, spider" and say the restrictions cover
  career pages at governmentjobs.com/careers "regardless of whether such
  content is public", prohibit "data harvesting", and limit use to
  "personal, non-commercial use". The Craigslist shape. Re-entry bar:
  written permission or a partnership with NEOGOV.
- **PeopleAdmin** (Mt. SAC at hrjobs.mtsac.edu, NOCCCD for Fullerton
  College): an open Atom feed exists (`/postings/search.atom`), but
  robots.txt is `User-Agent: * Disallow: /` with allows only for named
  social and search bots. Same re-entry bar.
- **Hospitals and labs, deferred as a research task:** City of Hope
  careers 403s plain clients; Kaiser's robots.txt disallows
  `/search-jobs/`; Caltech runs Taleo; JPL runs Phenom; Methodist
  Arcadia's careers link redirects to Keck Medicine; Providence (St. Jude
  Fullerton) answers with a bot challenge. Each is a different ATS, so
  none is one-file cheap.

**Queued (allowed, not built yet):**

- **CalCareers** (State of California). robots.txt has every line
  commented out and CalHR's conditions of use
  (https://www.calhr.ca.gov/conditions-of-use) call site information
  public domain. But search is ASP.NET WebForms postbacks with no JSON or
  RSS, so it needs viewstate replay. The next public-sector build.
- **LA County DHR's own RSS** (listed at
  https://hr.lacounty.gov/2015/10/09/hr-rss-feed/, e.g.
  `m.hr.lacounty.gov/rss/technical`). Published by the county for
  subscription, but it holds only the 20 newest per category with no pay
  and links into governmentjobs.com. Low value; a ride-along at best.

## Startup identity and YC boards (2026-10-12)

Brian: "I don't have a lot of startup companies." The "Startups & founding"
chip showed 204 companies while ~90% of Find Work rows were "Unknown":
nothing fills headcount, funding stage was set on ~3% of rows, and the
search-only save path (Run search) never saved funding at all.
YC Work at a Startup only shows a ~26-job teaser without a login.

- **YC directory snapshot.** `scripts/build_startup_boards.py` reads the
  public YC company directory (https://yc-oss.github.io/api/companies/all.json,
  an unofficial daily export of YC's own Algolia index; facts only) and
  probes each active company's Ashby, Greenhouse and Lever boards. A board is
  kept only when its own postings name the company (board name == website
  name) or its website domain (any other board name). Output:
  `src/job_finder/config/startup_boards.json`, bundled in the sidecar.
- **Tagging.** `src/job_finder/startup_boards.py` looks a posting's board up
  in that snapshot and `fill_funding_from_text` stamps "YC W19 (early)" as
  funding_stage, which `classify_company` reads as Early Startup or Growth
  Stage. `models/startup_board_repair.py` applies it to stored rows; its
  version is the snapshot date, so a rebuilt snapshot re-runs it once.
- **Supply.** 429 YC boards (187 in no catalog before) rotate on their own
  lane, 120 per ATS per pull (`startup_rotation_slugs`), so the ~330 Ashby
  ones come round every ~3 pulls (all 429 fetch in ~8s). Seed files stop reading at the bulk
  marker by design (450-700 boards per pull blew the deadline), so boards
  appended below it are dead. Oct 12 crypto-audit boards (Circle, OP Labs,
  Bybit, Superstate...) and Stripe went into the curated sections.
- Rebuild the snapshot every month or two (about 15 minutes).

## Declined, with reasons (do not re-add without new facts)

- **Craigslist gigs**: technically trivial (an open JSON search API
  exists and probes clean, with verbatim stated pay, ~70 posts/day per
  metro), but Craigslist is famously litigious about scraping (3taps).
  Wrong risk for a hosted product. Revisit only with a real legal read.
- **Respondent.io**: listings behind a signup wall, and community
  reputation is poor.
- **focusgroup.com (Sago)**: panel signup only; the community reports
  collapsed pay and months-late payments since the Sago merger. Fails
  the honesty bar even if it were scrapable.
- **TaskRabbit / Nextdoor / Rover**: no public listing surfaces at all
  (app-gated or login-walled). Confirmed by probe, not assumption.
- **BrickSeek**: useful tiers are paid, endpoints 404, community trusts
  its data less than its marketing.
- **HustlerMoneyBlog**: scrapable but affiliate-respun; DoC covers the
  same ground with honesty fields.
- **CenterWatch**: derived from ClinicalTrials.gov; adds nothing over
  the v2 API we already use.
- **Email-only recruitment listings** (the FocusQuota pattern flooding
  r/paidstudies): never ingest a listing whose only apply path is a
  bare email address; the community reports non-payment.
- **Prolific**: never scraped, never probed, standing rule.

## The 2026-07-11 supply push (three live-probe research passes)

**Sittercity 429 postmortem: it was us.** The shared headers' `Accept:
application/json` made every city URL 301 onto the generic
`/babysitting-jobs` path (which 406s), and that per-path burst tripped
their rate limiter. Never a bot wall. Fix: ask for HTML, treat a
generic-redirect landing as a failed city.

**Built:** Care.com (jobs sitemap the site publishes deliberately,
JSON-LD JobPosting, poster-set hourly, crawl-delay respected),
UrbanSitter (`__NEXT_DATA__` city pages, poster-set rates or no pay,
3s crawl delay), Trialmed = the PPD clinic network (open WP REST,
US-clinic + enrolling-now gates, data-driven country map), Fortrea
(server-rendered study table, exact stated stipends), ICON
(studies-cards, up-to ceilings, no source dates by the DoC precedent).

**Declined with evidence:**
- **FindFocusGroups (was queued: FLIPPED).** Listings 41 days stale,
  city pages empty, and a live SQL-injection test listing sat
  unmoderated for 15 days. The Project Casting failure shape.
- **Airtasker.** Public browse and an open JSON API exist, but
  robots.txt disallows /tasks and /api. The Craigslist shape: trivial
  tech, the site says no. Revisit only with a legal read or partnership.
- **Think-lane facilities as a class** (Schlesinger=Sago, L&E,
  Fieldwork, WatchLAB, Plaza dead): the industry moved to
  panel-signup + screeners; public session calendars no longer exist.
- **User-testing platforms as a class** (PlaytestCloud, BetaTesting,
  Userlytics, TestingTime): email-invite panels, no public gig lists.
- **Velocity Clinical** (lead form, no rows), **ResearchMatch**
  (register-and-be-contacted), **CenterWatch** (CT.gov-derived,
  standing decline), **Nextdoor** (login-walled, verified),
  TaskRabbit-adjacent apps (Dolly→TaskRabbit, Gigwalk/Field
  Agent/Observa in-app only), gig-shift boards (Wonolo, Instawork,
  Jobble: marketing pages or ad arbitrage, no listings).

**Product decisions, not scraping problems:**
- **House sits** (TrustedHousesitters, MindMyHouse, Nomador): pay is a
  free stay AND applying needs a paid sitter membership. Only honest as
  a labeled "unpaid stay, membership required" poster. MindMyHouse has
  a public RSS if that call ever lands.
- **UW-Madison local student jobs**: a real, rare find (named
  household posters, lump-sum tasks, same-day dates, public board) but
  single-metro. Deferred as the pilot of a "campus community boards"
  pattern; most campuses are login-walled (JobX class verified).

**Watch items:** donedirtcheap.app (the r/DoneDirtCheap mods' own
off-reddit platform; waitlist-only today, purpose-built odd-lane supply
if it launches). The odd lane's honest state is empty: US-wide one-off
task supply with real counterparties lives inside login walls today.

## The 2026-07-12 B2B pilot pass (two live-probe researchers)

**Built (speak):** CallingAllPapers (one GET = the whole open-CFP set,
~295 rows incl. the Sessionize supply that has no public surface of its
own; api robots disallow is search-engine de-indexing, the project's own
homepage offers the API publicly) + PaperCall (~224 direct, permissive
robots, and the only structured stated-perk signal in the lane: "CFP
offers travel assistance"). Queued ride-alongs: confs.tech
conference-data and developers.events all-cfps.json (both MIT
open-JSON, heavy CAP overlap; add when dedupe-by-submission-URL is
worth the volume).

**Built (pitch):** SBIR.gov open topics via server-rendered HTML (the
official JSON API is down for maintenance and is the documented upgrade
path), California Grants Portal (official CKAN dataset on data.ca.gov,
updated daily, Business-eligible rows only; the pilot of a state-portal
pattern, most states run login-walled eCivis/Fluxx instead), and the
accelerator majors as one curated scraper (YC data-page JSON, Techstars
__NEXT_DATA__ programs with ISO deadlines, 500 Global via
strict-grammar-or-skip prose).

**Deferred:** Grants.gov search2 API (works, no auth, 448
small-business-eligible rows, but NIH-shaped institutional skew would
make the lane read "not for me" to a studio; needs a relevance-filter
design first). SAM.gov opportunities API (needs a free API key: a
config decision).

**Declined with evidence:** Sessionize direct (no public open-CFP
directory; /discover 404; supply arrives via CAP; sessionize.com stays
a valid link target), WikiCFP (academic paper/journal CFPs, a
Project-Casting-shaped curation trap, declined on fit), podcast
guesting as a class (MatchMaker.fm Cloudflare-walled, PodcastGuests is
a directory OF guests with guest-wanted listings behind email signup;
the marketplaces monetize the match), F6S (bot wall), OpenGrants (AI
search SPA, no listing rows), Hello Alice (2 listings, deadlines only
in FAQ prose; watch), iFundWomen (403 + membership), **paid design
awards as a class** (Awwwards $65/entry: pay-to-enter with a
non-trivial fee is this lane's scam shape even from a legit operator),
pitch-competition aggregators (blog listicles, article rows), VC4A (no
deadlines on the list surface + curation tells).

## Probed and queued (good, just not built yet)

Most of the 2026-07-09 queue resolved in the 2026-07-11 supply push:
FindFocusGroups flipped to declined, Fortrea and Care.com are built,
the house-sit pair became a product decision, and the reddit entries
died with the reddit-is-research verdict. Still genuinely queued:
Slickdeals search RSS (flip; strict title grammar, watch for
shopping-feed drift; only relevant once the flip lane re-enters),
UW-Madison local student jobs (odd; the campus-boards pilot, see the
supply-push verdicts), donedirtcheap.app (odd; watch for launch).

## The 2026-07-22 career-source audit (live probes on every broken source)

Trigger: yesterday's run log showed arbeitnow finishing "exception",
weworkremotely and workatastartup at zero_rows, and greenhouse/ashby both
returning exactly 100 rows (a cap smell). Every claim below was verified by
running the scraper in isolation against the live site.

**Fixed, with regression tests:**

- **arbeitnow (exception, 0 rows): our bug.** `_parse_salary`'s number
  pattern `[\d,]+` also matched a bare comma, so `float('')` raised
  ValueError on the first matched job whose description contained commas,
  which is any ordinary prose. The regex now requires a leading digit, and
  arbeitnow no longer loose-parses the whole description for pay (prose
  numbers like "5 years" were becoming fake salaries). The shared
  `finalize_scraper_jobs` recovers real ranges conservatively. Live rerun: 20
  rows. Tests: `tests/test_arbeitnow_scraper.py`.
- **weworkremotely (zero_rows): WWR reorganized its RSS surface.** The
  management slug gained an "and" (`remote-management-and-finance-jobs`),
  the all-jobs feed moved out of `/categories/` to `/remote-jobs.rss`, and
  programming split into full-stack, back-end, and front-end feeds. Retired
  slugs 301 with an empty body and no Location header, which
  `raise_for_status()` does not catch, so the run silently parsed zero
  bytes. The category map now targets the live feeds (probe-verified). Live
  rerun: 236 raw rows. Tests: `tests/test_weworkremotely_scraper.py`.
- **workatastartup (zero_rows): re-enabled.** The live data-page job objects
  carry no `url`/`job_url` keys, only `id` plus a login-gated
  `account.ycombinator.com/authenticate` applyUrl, so every row failed the
  row contract as missing_url. Rows now build their URL from `id`
  (`workatastartup.com/jobs/<id>`, verified 200 unauthenticated). Caveat
  that stays true: the unauthenticated /jobs page is a ~26-job teaser list;
  full YC coverage needs a logged-in session. Tests in
  `tests/test_yc_workatastartup.py`.

**Cap sweep (same two-role probe, cap lifted to measure true supply):**

- greenhouse: 912 matches uncapped vs the 100 the live run returned, and
  ashby 203 vs 100. Both scrapers rank by relevance before honoring the
  caller's `max_results`, so the truncation lived in the caller: the
  pipeline's per-source cap. That floor was raised to 500 in c82a27a
  (2026-07-21); after a server restart ashby is fully covered and
  greenhouse keeps the 500 strongest of 912. No scraper-side cap to fix.
- lever's no-param API call returns whole boards (gopuff: 834 postings), so
  no hidden first-page cap. greenhouse/ashby/workable board APIs are also
  full-board per call.
- Real per-scraper ceilings that remain, all judged acceptable today:
  workday fetches at most 20 postings per query (a Workday CXS limit) with
  no offset loop, 6 role queries per employer; raising it means more N+1
  detail fetches against the 60s scraper timeout, so it stays. builtin is
  politeness-capped at 4 pages x 25 per role (3 roles). cryptojobslist
  stops at 100 (4 pages x 25) and getro at 100 per network; both are
  opt-in crypto boards running far under their ceilings. themuse stops at
  ~420, himalayas at ~1050 scanned, arbeitnow at 20 pages. None were
  binding in yesterday's run.
- Legitimately small, not broken: themuse 2, remotive 2, remoteok 6,
  himalayas 5 rows reflect those boards' actual data-role volume, verified
  by inspecting the live feeds.

**Career boards NOT covered today (senior-data-engineering lens):**

- Deliberately disabled JobSpy boards: Glassdoor (400), ZipRecruiter
  (Cloudflare 403), Google Jobs (CAPTCHA). Revisit only via a
  browser-automation path (playwright-stealth class), which is a product
  decision, not a scraper tweak.
- **SmartRecruiters** (never added): open per-company postings API, the
  same pattern as our greenhouse scraper; the clearest cheap ATS win.
- **Recruitee, Teamtailor, Personio, BambooHR** (never added): all expose
  open per-company JSON or XML feeds; EU/SMB skew; same seed-list pattern.
- **ai-jobs.net** (never added): data/ML-specific board, server-rendered
  with RSS; high fit for the data lane, small volume.
- **Dice** (never added): tech-staple board, server-rendered search, no
  open API; medium effort, high contract-role noise.
- **Wellfound/AngelList** (blocked): login-walled GraphQL behind
  Cloudflare; YC WaaS plus the ATS seed lists cover much of the same
  startup cohort.
- **Otta / Welcome to the Jungle** (never added): curated tech listings in
  Next.js data; medium effort, medium volume.
- **USAJOBS** (never added): official free-key API; only relevant if
  federal data roles are in scope.
- **Monster, CareerBuilder, SimplyHired** (skip): bot-walled or
  Indeed-duplicative; low marginal value over JobSpy's Indeed + LinkedIn.
- **iCIMS, Taleo, SuccessFactors, Jobvite** (research task): per-tenant
  endpoints exist but are inconsistent across tenants; the big-enterprise
  ATS class is the largest genuinely uncovered surface after Workday.

## Ingest guardrails (apply to every future source)

- Pay renders only as the source states it; "up to $X" maps to a
  ceiling, never a floor; a price is never a payout.
- Platform-manipulation tasks (karma, upvotes, reviews) and gift-card
  payment tasks fail house rules even when real.
- Subreddit sources ride the shared `_reddit.py` helpers and gate on
  the sub's own moderation signals (flairs), not keyword guessing.
- A source that throttles or breaks shows up in
  `GET /api/v1/scrapers/health`; that is the first place to look when a
  kind runs thin.

## VC fund boards and the funding stage (2026-11-30)

- `getro_startups` now searches six fund collections beside Community
  (8870) and Techstars (89): Thrive 2105, General Catalyst 222, Khosla
  257, Insight 246, Upfront 184 and Bonfire 790 (the last two LA-heavy).
  None of their jobs appear in Community. Live check: Thrive, General
  Catalyst and Khosla each returned 22 to 24 data-engineering titles in
  the first 40 results.
- Fund boards stop at two pages per query (about 70 extra requests per
  refresh instead of about 150). Community and Techstars keep four.
- Getro reports a stage per organization. A named round (seed,
  series_a, series_c_plus) becomes `funding_stage` ("Seed", "Series A",
  "Series C+"); undisclosed, other and blank state nothing.
- That round is company evidence. When a VC or startup source states it,
  the company catalog keeps the latest round, and the company's other
  listings (its own Ashby or Greenhouse board) borrow it when they state
  none themselves. A round the row states always wins, and curated
  known-list companies (Anduril, Stripe) never borrow one.
