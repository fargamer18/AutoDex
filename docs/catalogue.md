# A catalogue for 10,000+ vehicles

Status: investigation, plus the API and app changes that do not depend on more data. The dataset stays at 24 vehicles. All
numbers below come from a synthetic catalogue that `server/tests/scale.rs` generates in a temporary directory and deletes.

## What there is now

- `taxonomy/vehicles.csv`: one row per collectable unit, at generation level (`toyota-land-cruiser-j70`). Make, model and
  generation are text columns. `specs.csv`, `variants.csv` and `rarity.csv` hang off the vehicle id.
- The loader runs at start, inserts or updates rows and never deletes. The CSV has no quoting, so a value cannot hold a comma.
- The model's class list (`labels.json`) holds vehicle ids. Every class must exist in the catalogue, but not every vehicle
  needs a class: correction targets can be catalogue-only.
- Challenge sets come from the catalogue (a make, or a make and model with at least two members). They are not stored.

## Measured at 10,000 vehicles

Synthetic data: 120 makes, 15 models each, 10,000 generations, rarity for every vehicle plus a GCC tier for a third of
them, and 3,001 users with 50,600 claimed photos. These are debug Rust builds with SQLite optimised, on this PC: an upper bound.

| Operation | Time | Size |
|---|---|---|
| Catalogue load at start | 202 ms | |
| `GET /v1/pokedex` (everything) | 169 ms | 1.7 MB |
| `GET /v1/pokedex/makes` | 7.8 ms | 4 KB |
| `GET /v1/pokedex?make=…` | 5.0 ms | 13 KB |
| `GET /v1/vehicles?q=…` (word-prefix search) | 5.0 ms | 3 KB |
| `GET /v1/challenges` (every set) | 35 ms | 199 KB |
| Claim, with duplicate check and set update | 1.8 ms | |

Conclusion: the database layout holds at 10,000 rows. The problems were access patterns that read the whole catalogue: the
full list, the picker built from it, and challenge evaluation per claim. The first two are now avoided and the third is fixed.

## Structure to adopt as the catalogue grows

1. **The vehicle row stays the unit of collection.** It is one generation, with a stable slug id that is never reused or
   renamed. A rename changes the display text, not the id, because ids live in users' garages and in model label files.
2. **Normalise makes and models** once renames or translations are needed: `makes(id, name)`, `models(id, make_id, name)`,
   with `vehicles.model_id`. Speed does not need it: text columns with the `vehicles_make (make, model)` index answer a make
   in 5 ms. Challenge keys would then use ids instead of names, so a rename does not reset progress. That needs a migration
   of `user_achievements` keys.
3. **Decouple model classes from the catalogue:** `model_classes(model_version, class_index, vehicle_id)`. The catalogue can
   then be far larger than any model, several models can coexist during a rollout, and a retrieval head (ROADMAP 7) can map
   many embeddings to one vehicle. `labels.json` would be generated from this table.
4. **Aliases for search:** `aliases(vehicle_id, text)` for market names and badge twins (Patrol and Safari, Land Cruiser
   and LX). The current search matches word starts in "make model generation". Past about 100,000 rows, or for typo
   tolerance, use SQLite FTS5 if the bundled build includes it (to check).
5. **Retire instead of delete:** `vehicles.retired_at`. The loader never deletes, which is right because garages refer to
   rows, but a removed row should leave pickers and the Pokédex count.
6. **Rarity stays sparse.** One tier per vehicle and region, falling back to `global`: 50,000 rows at most for five regions.
7. **Source files:** proper CSV parsing (quoted fields) or TSV before specs with commas arrive. Keep one file per make
   (`taxonomy/vehicles/<make>.csv`) so reviews and merges stay readable. Write a catalogue checksum at load and return it in
   `/v1/about`, so clients can cache per-make pages and refetch only after a change.
8. **API:** `/v1/pokedex/makes`, `/v1/pokedex?make=` and `/v1/vehicles?q=` exist now. Keep the full `/v1/pokedex` for small
   catalogues and stop clients using it past about 1,000 rows. Page `/v1/challenges` by make, or return only sets in progress.
9. **App:** the Pokédex is grouped by make with progress per make. Up to 200 vehicles (`FLAT_DEX`) it is one list, which
   keeps the emulator suite's selectors. Past that, each make opens on its own page. The correction picker is a search box,
   because a list of the whole catalogue stops working long before 10,000 entries.

## Not done

- No catalogue data was added. The scale test generates its rows and deletes them.
- Steps 2 to 7 are designs, not code. They are worth doing when the catalogue first grows past the pilot, not before.
