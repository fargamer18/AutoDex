# Plate detector: per-image licence audit and from-scratch experiment (prepared), 2026-12-14

## Decision context

The current plate detector (`artifacts/plates`, Open Images, MobileNetV3-Small backbone) starts from torchvision ImageNet
weights, and its photos' licences were never checked one by one (reports/model-rights-2026-12-14.md). Owner's instruction
(2026-12-14): do not deploy it while its rights are unresolved; prepare a from-scratch model on licence-checked photos; the
private alpha uses **manual plate masking** before upload; no automatic public sharing.

Current state in the product, unchanged: no detector is deployed (Vercel has no `plates.onnx`), so `/v1/identify` returns
`plates: null` and the app asks the user to cover plates by hand; sharing is the user's own Android share action only.

## Audit (ran 2026-12-14, offline)

Tool: `ml/plates_licence_audit.py`. Reads the per-image rights records that Google publishes with Open Images (saved by
`ml/fetch_plates.py` as `<split>-rights.csv`) and checks every photo the detector trains or is evaluated on.

| Split | Photos | Accepted | Licence (as recorded) |
|---|---|---|---|
| train | 4,500 | 4,500 | CC BY 2.0 |
| validation | 724 | 724 | CC BY 2.0 |
| test | 2,065 | 2,065 | CC BY 2.0 |

Every photo has a recorded licence we accept (CC BY 2.0), a named author and its Flickr source page. A first pass flagged 22
photos as "no Flickr page"; all 22 had valid Flickr links in a shorter URL form (`flickr.com/<user>/<id>`), and the check was
corrected. Box annotations: CC BY 4.0, Google LLC.

Outputs (not in git, under `data/plates/`): `licence_audit.csv` (every photo, status, reasons), `ATTRIBUTION.csv` (author,
title, licence, source page for each accepted photo: what a published model must carry), `licence_audit.json` (summary).

**Limit of this audit: "recorded", not "verified".** The licence is what Google recorded when it built the dataset. A Flickr
owner can change a licence or delete a photo later, and Google asks users to verify each image. The tool can check every
photo's current licence through the Flickr API (`--verify-flickr`, `flickr.photos.getInfo`, ~1 request per second, about
2 hours for 7,289 photos), but that needs a Flickr API key, i.e. a Flickr account: **owner's decision**. CC licences
granted earlier are not revocable for copies already obtained, so a later change does not by itself void our copy; the
verification is about catching photos that were never properly licensed (deleted or private ones).

## From-scratch experiment (prepared, NOT started)

`ops/plates_scratch.sh`, refuses to run unless `AUTODEX_PLATES_SCRATCH_APPROVED=1`:

| | |
|---|---|
| Model | same detector (`ml/plates.py`), backbone randomly initialised (`--scratch`): no ImageNet weights |
| Data | only photos the audit accepted (training refuses to start without the audit file) |
| Recipe | as the ImageNet-start model (24 epochs) but 96 epochs, since a random start learns slower |
| Time | measured 130 s per epoch on the GTX 1650 Ti: 96 epochs = 3.5 h, plus 3 hourly 12-minute breaks = **about 4.1 h** |
| Disk | no download (photos already in /var/tmp/autodex/oi, 896 MB); checkpoints ~11 MB, export ~4 MB (8.7 GB free today) |
| Thermal | `autodex-plates-scratch` added to the guard's units; `ml/plates.py train` added to the breakable list, so the hourly breaks apply |
| Output | `artifacts/plates_scratch/` with the same evaluation as the old detector (hidden plates overall, legible, large; false boxes per photo). The old model is untouched. Nothing deployed |

Approval needed: (1) start this training run; (2) optionally, a Flickr account for the API key to verify the licences live.

Comparison bar (old ImageNet-start detector, threshold 0.25, `artifacts/plates/report.json`): validation 70.7% of all plates
hidden, 85.2% of legible plates, 89.3% of large plates, 0.29 false boxes per photo (test: 71.0%, 84.5%, 88.5%, 0.27). A scratch model below that would still be usable as an assist,
but manual masking stays the rule until a detector is cleared.
