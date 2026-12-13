# Catalogue expansion plan: 5,000-6,000 cars

Status: **plan.** The catalogue and the recognised classes are both 24 today. Lifting either needs the owner's approval; no
crawl or import has started. Measured scaling behaviour: [reports/scalability.md](../reports/scalability.md).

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
| 2 | Wikidata import tool: query, filter to generations, stable slug ids, per-make files `taxonomy/vehicles/<make>.csv`, quoted CSV or TSV | AI & Systems | planned |
| 3 | `model_classes(model_version, class_index, vehicle_id)`: the model's classes become a mapping, `labels.json` generated from it | Backend + AI | planned |
| 4 | Catalogue load as an explicit command with a checksum returned by `/v1/about`, so clients cache per-make pages; needed for serverless too | Backend | planned |
| 5 | `vehicles.retired_at`: retire instead of delete (garages refer to rows) | Backend | planned |
| 6 | API: `recognisable` flag per vehicle; page `/v1/challenges` by make; stop clients using the whole `/v1/pokedex` past about 1,000 rows | Backend + Android | planned, contract change |
| 7 | App: per-make Pokédex pages past 200 vehicles (exists), search-box correction picker (exists); test both against a synthetic 6,000-row catalogue on the mock server | Android | partly done |
| 8 | Aliases for search (market names, badge twins); FTS5 if the bundled SQLite has it (to check) | Backend | planned |
| 9 | Normalised `makes` / `models` tables once renames or translations are needed (with a migration of challenge keys) | Backend | later |
| 10 | Read-only connection or cached catalogue answers if long reads block claims (audit item 8) | Backend | later |
| 11 | Rarity stays editorial and sparse (one tier per vehicle and region, `global` fallback) until real sighting counts exist | AI & Systems | rule |

## Recognition growth alongside

- 24 -> 500 classes: data collection (estimate about 6 GB of photos and 2-3 weeks of polite crawling at the current Wikimedia
  limit), training, and evaluation on the same rules as the pilot. Needs approval and disk (the owner's machine has under 10 GB free).
- Beyond 500: an embedding retrieval head with a reference index ([ML-PIPELINE.md §5](ML-PIPELINE.md)), mapping many
  references to one vehicle through `model_classes`.

## Constraints

- Vehicle ids are stable slugs forever (they live in garages and label files); a rename changes display text only.
- The loader never deletes. Retire instead.
- No catalogue data from sources with non-commercial or unclear terms.
- Synthetic catalogues for tests are generated in temporary directories (`server/tests/scale.rs`), never added to `taxonomy/`.
