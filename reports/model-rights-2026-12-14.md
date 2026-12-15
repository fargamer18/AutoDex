# Hosting and redistribution rights: models and training data, 2026-12-14

An engineering reading of licences to support an owner decision. **Not legal advice.** Two uses are distinguished:
**hosting** (weights stay on our server or our Vercel function; users send photos and get answers) and **redistribution**
(weights leave our hands: in the APK, `libautodex.so` for offline recognition, a download, or a published release).

## Sources read today

| Source | What it says (quoted) |
|---|---|
| github.com/facebookresearch/dinov2, README and LICENSE | "DINOv2 code and model weights are released under the Apache License 2.0." The CC BY-NC and "FAIR Noncommercial Research License" notes in the same README cover Cell-DINO and XRay-DINO only |
| docs.pytorch.org/vision/stable/models.html | "The pre-trained models provided in this library may have their own licenses or terms and conditions derived from the dataset used for training. It is your responsibility to determine whether you have permission to use the models for your use case." |
| Open Images V7, facts and figures | "The annotations are licensed by Google LLC under CC BY 4.0 license. The images are listed as having a CC BY 2.0 license." and "we make no representations or warranties regarding the license status of each image and you should verify the license for each image yourself." |
| image-net.org terms | **Could not be fetched today** (connection refused). docs/DATASETS.md (checked 2026-12-11) records them as non-commercial research and education only |

## Per artefact

| Artefact | Starts from | Trained on | Hosting | Redistribution |
|---|---|---|---|---|
| **Baseline classifier** (pilot, `f0ec962c1ead`, MobileNetV3-Large) | torchvision ImageNet weights | Commons photos (CC0, PD, CC BY, CC BY-SA per file) | **Unresolved**: ImageNet-derived weights, non-commercial-research terms; torchvision leaves the question to the user | **Unresolved**, same reason, plus wider exposure |
| **Distilled classifier** (running now) | **random weights** (`--scratch`) | Commons photos, with soft targets from DINOv2 ViT-S/14 (Apache-2.0) and a linear probe we trained on the same Commons photos | **Clearest of the three**: no ImageNet weights in it; the teacher is Apache-2.0 | Likely acceptable with attribution (Apache-2.0 NOTICE for DINOv2 as courtesy; Commons ATTRIBUTION.csv); CC BY-SA's reach into weights is unsettled |
| **Plate detector** (MobileNetV3-Small backbone) | torchvision ImageNet weights | Open Images V7 plates (annotations CC BY 4.0; images "listed as" CC BY 2.0, not verified one by one) | **Unresolved**: ImageNet-derived backbone, and per-image licences unverified | **Unresolved**, same reasons |
| Training photos (Commons) | | | Not hosted or shipped | Only with ATTRIBUTION.csv; CC BY-SA files keep their licence |
| Catalogue text (`taxonomy/specs.csv`) | | Wikipedia facts, CC BY-SA 4.0, linked per value | Shown with links | Same licence and links |

Tools used only to prepare data (not inside any shipped model): a COCO-trained Faster R-CNN for car crops and an ImageNet
ResNet-50 for near-duplicate detection (`ml/prepare.py`). They chose which crops were kept; no weights of theirs are in the
product. Low risk, recorded for completeness.

## Reading

1. **The distilled model removes the ImageNet question** for the classifier. If its accuracy is close enough to the baseline
   (report pending: reports/distillation.md, run resumed 2026-12-14), it is the candidate for hosting.
2. **The plate detector still carries both open questions.** Options: retrain from random weights (the same scratch recipe;
   needs approval for a training run), or verify Open Images licences per image for the plates used, or ship without plate
   detection (the app then asks users to cover plates by hand, which it already supports).
3. **Hosting is lower exposure than redistribution**, but it is still use. The non-commercial-research reading of ImageNet
   terms does not depend on whether weights are distributed, so hosting the baseline or the current plate detector is not
   cleared by keeping them on the server.
4. **Commons CC BY-SA and model weights**: unsettled. Keep `ATTRIBUTION.csv` with any published model and name the sources
   in the app's about screen.

## Owner decisions needed

- Accept the distilled classifier for hosting once its report is in (recommended path), or settle the ImageNet question
  for the baseline.
- Choose for the plate detector: scratch retrain (approval for training), per-image licence check, or no detector at first.
- Only after that: `AUTODEX_WEIGHTS_CLEARED=1 deploy/vercel/deploy.sh --prod --model DIR` with the release database
  (docs/DEPLOYMENT.md). The deploy script refuses weights without that confirmation.

## Addendum, later on 2026-12-14

- **Distilled classifier: results in, not promoted** (reports/distillation-comparison-2026-12-14.md). It is the cleanest on
  rights but 12.6 points below the baseline on test top-1 and turns away nearly half of supported cars. So "accept the
  distilled classifier for hosting" is no longer the recommended path. The options are now: (A) settle the ImageNet question
  and host the baseline, or (B) measure hosting DINOv2 ViT-S/14 + our linear probe (88.8% validation top-1; Apache-2.0
  weights, with the LVD-142M provenance caveat above). Either is an owner decision; nothing is deployed.
- **Plate detector**: per-image licence audit done (reports/plates-licence-audit-2026-12-14.md): 7,289 of 7,289 photos have a
  recorded CC BY 2.0 licence, author and source page, kept in `data/plates/ATTRIBUTION.csv`. Recorded, not live-verified
  (needs a Flickr API key). A from-scratch retrain is prepared (~4.1 h) and waits for approval. The alpha uses manual masking;
  the existing detector stays undeployed.
- **Catalogue data**: Wikidata (CC0) for the 5,000-6,000-vehicle catalogue; specs from it link to their item. No photos are
  imported with the catalogue.
- `AUTODEX_WEIGHTS_CLEARED=1` stays unset: no model has cleared review.
