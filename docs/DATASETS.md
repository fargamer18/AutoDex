# Datasets

Checked 2026-12-11. This is an engineering reading of the licences, not legal advice.

| Dataset | Size | Labels | Terms found | Use |
|---|---|---|---|---|
| **Wikimedia Commons + Wikidata** | 9,803 Wikidata "car model" items have a Commons category | Generation level, community labelled | Per file: CC0, PD, CC BY, CC BY-SA kept; metadata CC0 | **Primary** |
| VMMRdb | 291,752 images, 9,170 classes, 1950-2016 | Make, model, year | Repository is MIT, but the photos were gathered from third parties, so MIT may not cover them | Not used; needs a decision |
| CompCars | not checked | Make, model, year | Non-commercial research only; agreement signed by full-time staff (students excluded) | Not usable |
| Stanford Cars | 16,000+ images, 196 classes | Make, model, year | Secondary sources say non-commercial research; original link reported 404 in 2023 | Not usable |
| DVM-CAR | 1.45 M images, 899 models, UK market | Model, year, colour | CC BY-NC | Not usable |

AutoDex is free but accepts donations and may be distributed widely, so non-commercial sets are avoided entirely rather than
relying on donations counting as non-commercial.

Sources: [VMMRdb](https://github.com/faezetta/VMMRdb), [CompCars](https://mmlab.ie.cuhk.edu.hk/datasets/comp_cars/),
[Stanford Cars link report](https://github.com/pytorch/vision/issues/7545), [DVM-CAR paper](https://arxiv.org/abs/2109.00881).

## Why Commons

- Categories already separate generations: Patrol Y60/Y61/Y62/Y63, Land Cruiser J40 to J300, Camry XV10 to XV80.
- It covers classics, current models and GCC staples.
- Every file has an author and a licence, which `collect.db` keeps and `ATTRIBUTION.csv` lists.

Weaknesses: many photos come from shows and museums rather than streets, a few prolific photographers dominate, class sizes
vary widely, and trim labels are inconsistent. CC BY-SA and model weights is an unsettled legal question.

## Pipeline

1. `collect_commons.py` keeps JPEGs of at least 300 px with an allow-listed licence and drops interiors, engines, racing,
   models, wrecks and similar by title and category. GPS coordinates are discarded.
2. Downloads rotate over uploaders, so no one photographer fills a class.
3. `prepare.py` drops photos filed under two classes and photos where a COCO detector finds no dominant vehicle.
4. Leakage control. Photos are joined into groups and a group goes whole to train, validation or test. Two photos are joined by:
   the same photographer (author or uploader, over all days and classes), a British-format plate in the title within a class, a
   dHash distance of at most 6 with embedding cosine of at least 0.8, or an embedding cosine of at least 0.93. `prepare.json`
   records the result, including how close the nearest training photo comes to each test photo.
5. Not covered: one car photographed by two strangers whose pictures look different. Titles rarely hold plates, so this cannot
   be ruled out, only made unlikely.

## Collector behaviour

State is in `data/<set>/collect.db`, committed after every API page and every file. `collect_commons.py status` tells running,
stalled, stopped and complete apart by a kernel file lock and a heartbeat file. Waits and retries are bounded, and a
`Retry-After` is honoured in full or ends the run.

Wikimedia rules, read 2026-12-12: [User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy),
[rate limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits), [robot policy](https://wikitech.wikimedia.org/wiki/Robot_policy).

| Rule | State |
|---|---|
| Descriptive name, not a library default | Met: `CarPhotoDatasetBot/0.3` |
| Contact details in the User-Agent | **Not met.** Waiting for a public project page. Then set `COLLECTOR_CONTACT` to its URL |
| 10 API requests a minute for clients without contact details | Met since 2026-12-12 (6.5 s apart). Earlier runs made up to 20 a minute and were throttled |
| One API connection, at most two media connections, under 25 Mbps | Met: one connection, about one thumbnail a second |
| Standard thumbnail sizes | Met: 500 px |
| Honour `Retry-After` | Met. The first collector capped the wait at 120 s |

## Unsupported cars

Three sets with no model in common, enforced by `ml/tests/test_taxonomy.py`:

| Set | Use | Models |
|---|---|---|
| `other-*` in `pilot_other.csv` | Trained as one extra "not recognised" output | 61 |
| `val-*` in `pilot_unknown.csv` | Chooses the acceptance threshold | 6 |
| `test-*` in `pilot_unknown.csv` | Final measurement only | 9 |

The test set includes look-alikes on purpose: Lexus LX (a Land Cruiser J200 twin), BMW F30, Land Cruiser Prado and Porsche 981.
Photographers who appear in the evaluation sets are left out of the `other` training photos.

## Plate detector data

Open Images V7 class "Vehicle registration plate". Annotations are CC BY 4.0 and the photos are listed as CC BY 2.0; Google asks
users to verify each photo's licence, which we have not done one by one. Authors, licence links and source pages are in
`<split>-rights.csv`. Its own train, validation and test splits are used unchanged.

## Catalogue data (Wikidata, 2026-12-14)

The browse-only catalogue (`taxonomy/catalogue/`, docs/CATALOGUE.md) is Wikidata item data: names, makes, years, body
classes, countries, specs, aliases. Wikidata's structured data is **CC0**, so no attribution is required; we still link
every spec row to its item and show the item link in the app. No photos are imported with the catalogue. Specs of the 24
pilot cars stay from English Wikipedia revisions (CC BY-SA 4.0, linked per value).

## Plate photo licence audit (2026-12-14)

`ml/plates_licence_audit.py` checked every Open Images photo used for the plate detector: 7,289 of 7,289 carry a recorded
CC BY 2.0 licence, an author and a Flickr page; `data/plates/ATTRIBUTION.csv` holds the attribution any published detector
must carry. The licences are as recorded by Google, not re-verified on Flickr (needs an API key, owner's decision):
reports/plates-licence-audit-2026-12-14.md.

## Licence duties

`ml/licence_audit.py` fails unless every photo in use has an allowed licence, an author, a licence link and a source page.

- The app and server ship no training photo. If photos or a dataset are ever published, `ATTRIBUTION.csv` must go with them.
- Ship `ATTRIBUTION.csv` beside a published model as well. CC BY-SA's effect on model weights is unsettled, so this is courtesy
  and caution, not proof of compliance.
- `taxonomy/specs.csv` holds facts read from English Wikipedia (text CC BY-SA 4.0), each linked to an article revision. The app
  shows the link. Wikipedia is a secondary source: no value was checked against a manufacturer.
- **Open question: pretrained weights.** The classifier and plate detector start from torchvision's ImageNet weights. ImageNet's
  own terms limit it to non-commercial research, and PyTorch leaves the question to users. We avoid non-commercial car datasets for
  this reason, so the same standard needs a decision here before a public release.
- The repository has no licence of its own yet.

## Street test set (no photos yet)

Protocol (who photographs, targets, pre-registered evaluation): [REAL-WORLD-TESTING.md](REAL-WORLD-TESTING.md).

Commons accuracy does not predict phone-photo accuracy. `ml/street.py` imports our own photos into `data/street`, without
metadata, checks that none is close to a Commons photo, and evaluates a finished model. `load_split` refuses that directory, so
training and tuning code cannot read it. It needs at least 10 photos per class, plus some unsupported cars:

    python ml/street.py add DIR      # DIR/<vehicle id>/*.jpg and DIR/unsupported/*.jpg
    python ml/street.py check
    python ml/street.py eval NAME
