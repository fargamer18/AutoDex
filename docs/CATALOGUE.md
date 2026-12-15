# Catalogue expansion plan: 5,000-6,000 cars

Status (2026-12-14): **catalogue import approved and built** (owner, 2026-12-14: 5,000-6,000 vehicles, browse-only).
Recognition stays at 24 classes. Import summary: `taxonomy/catalogue/import-report.json`. Measured scaling behaviour:
[reports/scalability.md](../reports/scalability.md) and the scale test (`server/tests/scale.rs`).

## How it works now

- `taxonomy/wikidata_import.py fetch` downloads every Wikidata "car model" item (Q3231690) and the items it refers to
  (makes, model families, countries, engines, plants) into `data/catalogue/wikidata/` (not in git), at 10 requests a minute,
  with no contact details sent. `build` (offline, deterministic) selects and writes `taxonomy/catalogue/`:
  `vehicles.csv` (id, make, model, generation, years, body, origin, wikidata, commons), `specs.csv` (length, width, height,
  wheelbase, mass, top speed, units produced, engine, assembly; each row links its item), `aliases.csv` (English aliases:
  market names), `related.csv` ("based on" links), `pilot_wikidata.csv` (Wikidata ids of the 24 recognised cars).
- Selection: items without an English label or a make are skipped; concept cars, prototypes, racing cars, trucks, buses and
  motorcycles are excluded by their Wikidata classes; a model family that has generation items is replaced by those
  generations; duplicates by (make, model, generation) keep the better-linked item; the 24 recognised cars are matched and
  not duplicated. Priority (sitelinks, then origin: GCC, India, Japan, Europe, America first; Korea, China and others
  weighted lower; sports, luxury and exotic classes boosted) decides what enters when more than 6,000 qualify.
- Nothing is invented: a value Wikidata lacks stays empty. Years come only from inception/start/end/production statements
  with at least year precision; contradictory years are dropped.
- The server loads it with the pilot files (`catalog.rs`, RFC 4180 CSV); `source` = `wikidata`. Lists page by
  `sort_key`, search uses `vehicle_terms`, per-make totals `catalogue_makes`. `recognisable` comes from the model's classes.
- The app labels catalogue-only vehicles "not recognisable yet", searches the whole catalogue or one make, and pages make
  lists 200 at a time.

## Two numbers, kept apart

| | Today | Target | Grows by |
|---|---|---|---|
| **Catalogue**: vehicles a user can browse, search, correct to and collect | 24 | 5,000-6,000 generation-level vehicles | data import (cheap, text only) |
| **Recognised classes**: vehicles the model can name from a photo | 24 | 500 next, more through retrieval | photos, training, evaluation (expensive) |

A catalogue-only vehicle can be reached through a correction approved by a moderator, and appears in the Pokédex and challenges,
but the model never proposes it. The app must show which vehicles are recognisable (`docs/API.md` change, see step 6).

## Source

Wikidata "car model" items with a Commons category (9,803 found on 2026-12-11; [DATASETS.md](DATASETS.md)), filtered to
generation level and to markets that matter for users (GCC first, then common global models). Wikidata data is CC0. Specs
continue to require a source per value (today from English Wikipedia revisions, CC BY-SA 4.0, linked in the app); a vehicle
without sourced specs simply shows none.

## Steps

| # | Step | Track | State |
|---|---|---|---|
| 1 | Measured: the layout holds at 10,000 synthetic vehicles; whole-catalogue reads were the problem and are avoided | Backend | done (reports/scalability.md) |
| 2 | Wikidata import tool: query, filter to generations, stable slug ids, quoted CSV in `taxonomy/catalogue/` (one file per kind, not per make) | AI & Systems | done |
| 3 | Recognisable = the loaded model's class list (no stored mapping; decision 30). A `model_classes` table returns only if one model must map many classes to one vehicle (retrieval) | Backend + AI | done (simpler form) |
| 4 | Catalogue load as an explicit command (`load-catalog`, chunked, unchanged rows not rewritten); checksum in `/v1/about` for client caching still open | Backend | partly done |
| 5 | `vehicles.retired_at`: retire instead of delete (garages refer to rows) | Backend | done (migration 3) |
| 6 | API: `recognisable` per vehicle and per make, keyset paging, `/v1/challenges` started sets or `?make=` | Backend + Android | done, contract change |
| 7 | App: per-make pages with "Show more", Pokédex search (all or one make), "not recognisable yet" labels, origin, aliases, Wikidata link | Android | done; mock-server synthetic test open |
| 8 | Aliases in search through `vehicle_terms` (no FTS5: unverified on Turso) | Backend | done |
| 9 | Normalised `makes` / `models` tables once renames or translations are needed (with a migration of challenge keys) | Backend | later |
| 10 | Read-only connection or cached catalogue answers if long reads block claims (audit item 8) | Backend | later |
| 11 | Rarity stays editorial and sparse (one tier per vehicle and region, `global` fallback) until real sighting counts exist | AI & Systems | rule |

## Recognition growth alongside

- 24 -> 500 classes: data collection (estimate about 6 GB of photos and 2-3 weeks of polite crawling at the current Wikimedia
  limit), training, and evaluation on the same rules as the pilot. Needs approval and disk (the owner's machine has under 10 GB free).
- Embedding proof of concept (2026-12-15, reports/embedding-recognition.md): retrieval over 102 cars measured; adding cars
  by references alone is not yet accurate enough to count them as recognisable.
- Beyond 500: an embedding retrieval head with a reference index ([ML-PIPELINE.md §5](ML-PIPELINE.md)), mapping many
  references to one vehicle through `model_classes`.

## Constraints

- Vehicle ids are stable slugs forever (they live in garages and label files); a rename changes display text only.
- The loader never deletes. Retire instead.
- No catalogue data from sources with non-commercial or unclear terms.
- Synthetic catalogues for tests are generated in temporary directories (`server/tests/scale.rs`), never added to `taxonomy/`.
