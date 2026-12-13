# Progress

> **Historical record (pilot, 2026-12-11/12).** Kept as written. Current state: [docs/KNOWN-ISSUES.md](../docs/KNOWN-ISSUES.md) and [docs/ROADMAP.md](../docs/ROADMAP.md).

Live state: `STATUS.json` (written by the pipeline every 30 s). Results: `reports/pilot.md` (generated when the pipeline ends).

## Phase

24-car pilot, running unattended as `autodex-pilot.service` (`ops/pipeline.py`, logs in `ops/logs/`). Resume after a
reboot or logout with `ops/start.sh`; finished tasks are skipped. No expansion beyond 24 classes before the owner reviews the report.

Pipeline: collect pilot, unknown and other-car photos (Wikimedia, 10 API requests/min) and plate photos (Open Images) ->
licence audit -> clean and split -> train `small`, `small_other`, `large_other` x seeds 0, 1, 2 -> evaluate (validation and
test kept apart) -> select on validation -> export FP32 / FP16 / INT8 -> parity and accuracy through the server code ->
benchmarks under 512 MB / 1 CPU and 1 GB / 2 CPU -> `reports/pilot.md`. A rehearsal with tiny data ran every stage on 2026-12-12.

## Done and verified

- Collector: SQLite checkpoints, kernel lock, heartbeat, `status`, bounded retries and timeouts, full `Retry-After`. SIGKILL and resume tested.
- Grouped split by photographer plus near-duplicates. On 4,144 photos: 745 groups, no photographer on two sides.
- Unsupported cars: three disjoint model sets (other / val / test), enforced by a test.
- Evaluation: top-1/3/5, macro F1, per class, confusion matrix, manufacturer / model / generation accuracy, ECE and NLL,
  AUROC, FPR95, FAR, supported cars rejected, bootstrap intervals.
- INT8 cause found (outlier activations in the first two convolutions, then 8-bit saturation without VNNI). Fixed to 67%
  vs 74.5% float on the 4-class trial. Further INT8 work deferred; FP16 is the deployment candidate (half size, same accuracy).
- Server: plate boxes in `/v1/identify`, no far-fetched alternatives, unknown answers carry no guesses, model note for placeholders.
  18 server tests: access on every route, uploads (malformed, oversized, bombs, 6,000 mutated images), EXIF never stored.
- Specs: 138 values for all 24 cars from Wikipedia revisions (`taxonomy/build_specs.py`); production years corrected.
- Rarity marked editorial in the API and app.
- APK: 41-45 KB, all referenced classes present, clean install on a wiped Android 15 emulator shows the login screen.
- Galaxy A55 (Android 17): paired, development build installed with `android/deploy-phone.sh`, launches in
  286 ms (cold), stays running, no crash. Backend for phones: `ops/phone-backend.sh` (labels the 4-class model as a placeholder).

## Not done

- On-phone UI test (`android/deploy-phone.sh --test`) did not run: the phone was in use. It now refuses to tap anything but
  AutoDex. Run it with the phone unlocked and untouched for about two minutes.
- Camera capture latency needs a person to press the shutter; the app logs `camera_roundtrip_ms` (tag AutoDexPerf).
- Street test set: no photos yet (`ml/street.py` ready).
- ARM64 hardware benchmark.

## Blockers for the owner

1. Public project URL for the Wikimedia User-Agent (`COLLECTOR_CONTACT`). Until then the crawl stays at the unidentified-client limit.
2. Own street photos, at least 10 per car.
3. Decision on ImageNet-pretrained starting weights (ImageNet terms are non-commercial). See docs/DATASETS.md.
4. Disk: about 2 GB free on /home, 7 GB on /. Enough for the pilot only.
