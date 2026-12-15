# Real-world testing plan: street photos and phone benchmarks

Status (2026-12-15): **prepared, not started.** No street photo exists (`data/street` is empty), and no ARM64 phone figure has
been measured. Every result so far comes from Wikimedia photos on the PC, or from the x86_64 emulator. This page fixes the
protocol **before** any data exists, so nobody can tune it after seeing results. Changing it after the first photo is
imported needs a dated note here saying what changed and why.

## Part 1: independent street-photo test

### Why "independent"
Commons photos come mostly from shows and museums and a few prolific photographers (docs/DATASETS.md). The question is how
the app does on what testers actually photograph. The set must not be seen by whoever chooses models or thresholds before
it is evaluated, and it is evaluated once per model.

### Who takes the photos
- The **Backend and Android track members** (not the person training models), with their own phones, in their own streets.
  Photos the owner took on the Galaxy A55 for upload-size work (`bench/resize_native.py`) are kept apart and do **not** count.
- Each photographer keeps their photos in their own folder (`DIR/<vehicle id>/*.jpg`, unsupported cars in
  `DIR/unsupported/`) and hands them to the owner offline, never through GitHub. Raw photos can show people and plates. They
  never go into git, issues or pull requests.

### What to photograph (targets fixed now)
| | Target | Minimum to report |
|---|---|---|
| Each of the 24 recognised cars | 15 photos, from at least 2 different cars where possible | 10 (`ml/street.py check` enforces `MIN = 10`) |
| Unsupported cars (any other model; close relatives such as Lexus LX, Land Cruiser Prado and Porsche 718/981 especially welcome) | 150 | 100 |
| Conditions to cover, roughly evenly | day / dusk or night; front, rear, side, three-quarter; parked and in traffic; near (whole car fills the frame) and far | |

Cars that are rare where the testers live will fall short. They are reported as "too few photos" and kept out of
averages, never padded with Commons photos.

### Import and checks
    python ml/street.py add DIR     # strips EXIF, at most 1600 px, records the source hash
    python ml/street.py check       # count per class, and photos too close (cosine >= 0.93) to a Commons training photo

Photos flagged as near-duplicates of Commons photos are removed before evaluation, and the count is reported.

### Evaluation (pre-registered)
- Models: the frozen baseline `pilot-v1` first. Any later candidate (DINOv2 probe, a retrained or distilled model) is
  evaluated on the same set, once, with its temperature and threshold already fixed on Commons validation.
- Command: `python ml/street.py eval <model>`. No other script may open `data/street` (`load_split` refuses it).
- Reported, with 95% bootstrap intervals: top-1, top-5, accepted-and-right, supported cars turned away, unsupported cars
  accepted (per unseen model where there are 10 or more), accepted-but-wrong, ECE. Also through the production server
  path (FP16, production resize), as for Commons.
- Reported next to the Commons test figures of the same model. The gap is the headline result.
- Written to a new dated report, `reports/street-<date>.md`, which also lists photographers (by track, not by name),
  phones, conditions, and every class below the minimum.

### What must not happen
- No threshold, temperature, checkpoint or class list is changed because of a street result. A change is a new model, with
  its own validation-only choices, and it gets one new street evaluation.
- No street photo is used for training, hard-negative mining, calibration or the embedding index.

## Part 2: physical Android performance benchmarks

Nothing has been measured on a phone yet. Emulator figures are x86_64 under KVM and are **not** phone figures.

### Device and conditions
- Owner's Galaxy A55 (wireless adb), and any team phone that volunteers. Record the model, Android version and SoC for each.
- Battery 50% or more, not charging, screen on at the default brightness, flight mode on except Wi-Fi for adb, 10 minutes
  idle first, room temperature noted. The scripts record battery and thermal readings before and after.
- Never while the owner is using the phone, and never UI automation outside AutoDex (`android/phone_test.py` refuses).

### What to measure, and with what
| Measurement | Script | Output |
|---|---|---|
| Recognition on the phone CPU through `core/` (1, 2, 4 threads; 640 to 4000 px inputs) | `android/ondevice-bench.sh` | `artifacts/phone/ondevice.json` |
| App flows: start-up, photo preparation, identify round trip, memory (PSS), scrolling a 300-entry garage | `android/phase2-phone.sh`, `android/phone_test.py` | `artifacts/phone/*.json` |
| Upload size from native phone photos (not upscaled thumbnails) | `bench/resize_native.py` | report section |
| Thermal behaviour over 10 minutes of repeated identification | `android/ondevice-bench.sh` (long mode, to add) | |

### Before the first run (open items)
1. ~~Rebuild `bench/ondevice` for ARM64~~ Done 2026-12-15 against the current `core/`: `bench/ondevice/build-arm64.sh`
   (static `aarch64-unknown-linux-musl`, rust-lld, 3.6 MB). Functional check only: it ran 5 validation photos end to end
   (model, plate detector, decode, hash) under QEMU user-mode emulation on the PC; emulated timings are not phone
   figures. Run the phone benchmark with `BIN=<that path> android/ondevice-bench.sh`.
2. Install the current development APK (`android/deploy-phone.sh`), which includes the 2026-12-15 Activity split.
3. Start the phone backend (`ops/phone-backend.sh`) with the release server binary.
4. Results go to `reports/phone-<date>.md`, each figure labelled "Galaxy A55 (ARM64)" or the device it came from.
