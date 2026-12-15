# Private beta release: 0.1.0-alpha

Status: **draft**, not given to testers. Distillation was running throughout, so the emulator was not started and no
release testing was done yet.

## The APK

| | |
|---|---|
| File | `AutoDex-v0.1.0-alpha.apk`, 57,947 bytes |
| SHA-256 | `2fed8d6ad94d81bdb5ab103bdf61fa1a4d2125af6f70aed43b6d3efc397b0e26` |
| Built from | `fargamer18/AutoDex` commit `e8f0836` by `android/build-release.sh`. Two builds were byte-identical. |
| Application id | `app.autodex` (stable, never change it) |
| Version | `0.1.0-alpha`, version code **100**. Development builds use the commit count (31 or lower), so the release installs over them. |
| Signing | Release key, RSA 4096, valid 30 years, `CN=AutoDex release`. Certificate SHA-256 `65:09:90:d9:47:5a:fe:b2:e5:57:26:2c:91:05:64:3f:a4:90:b3:ab:dc:32:82:ec:60:ad:05:e5:ab:21:57:20` |
| Checks by the script | Release-key signature, not debuggable, `cleartextTrafficPermitted=false` with no exceptions, no `10.0.2.2`/`192.168.`/`http://<ip>` inside, version code |
| Architectures | No native code, so one APK runs on ARM64 phones and on x86_64 emulators. When `libautodex.so` arrives: an `arm64-v8a` release, plus a separate x86_64 development APK for the emulator. |
| Model | **Not in the APK.** Recognition runs on the server, and the model is never published until its rights are settled. |

Data survives updates when the version code rises, the id stays the same and the release key is the same. The release key
cannot be replaced. If it is lost, every tester must uninstall, which deletes their local photos, and reinstall.

## Release key: where it is and how to back it up

Location: `~/.local/share/autodex-release/` (folder `0700`, files `0600`): `autodex-release.jks` (PKCS#12) and
`password` (40 random characters). Outside every repository. `.gitignore` also blocks `*.jks` and `password` files.

Back it up **before any tester installs** (issue #3). The key file and its password are kept apart, so one lost or stolen
copy is not enough to sign an update:

1. **Make the encrypted archive** (key only, never the `password` file):

       tar -c -C ~/.local/share/autodex-release autodex-release.jks | gpg --symmetric --cipher-algo AES256 \
           -o autodex-release-key.tar.gpg

   The archive passphrase is new and different from the key password.
2. **Two offline copies** of the archive, in two places (for example a USB stick at home and one kept elsewhere). Not in
   cloud sync, email, chat, GitHub (secrets included) or any repository.
3. **Passwords, kept apart from the archives:** the key password (the `password` file's content) and the archive passphrase,
   in a password manager or on paper stored separately from both sticks.
4. **Check each copy** right after writing it, and again once a year:

       ops/check_key_backup.sh /path/to/autodex-release-key.tar.gpg

   It decrypts into a private temporary folder, checks with `keytool` that the password opens alias `autodex` and that the
   certificate SHA-256 equals the fingerprint above, prints `ok` or what failed, and deletes the decrypted copy.
5. **Record it** on issue #3 as "copy 1 and copy 2 verified on DATE": no paths, places or passwords.

Restoring: decrypt one archive into `~/.local/share/autodex-release/` (folder `0700`, file `0600`), write the password to
`password` there (`0600`), and run `android/build-release.sh`, which refuses a build not signed by `CN=AutoDex release`.
The key cannot be rotated for existing installs: losing every copy means every tester must uninstall and lose local photos.

## In-app beta features

| Feature | State |
|---|---|
| Invitation codes | Done: `AUTODEX_REQUIRE_INVITE=1`, `autodex-server add-invite USES [NOTE]`. Codes are hashed and counted, and spent in the sign-up transaction (test: `invitation_codes_gate_registration`). |
| "Experimental alpha" label, supported-car count | Done (login, Spot, Me) |
| App version and model version | Done (Me). The model version is the first 12 hex digits of `model.onnx`'s SHA-256, reported by the server. |
| Report a problem | Done: Me → opens GitHub Issues. Templates for bugs and wrong recognitions. |
| Public sharing | Off. Sharing a card is the user's own Android share action. Nothing is posted anywhere. |
| Analytics | None |
| Training consent | Tester photos are not used, and the server keeps none. Any future use needs explicit per-photo consent (PRIVACY.md). |
| Offline recognition | Not in this release. When it arrives it shows a result only: XP needs the server's own identification. |

## Known recognition errors

From the 717-photo test set ([reports/pilot.md](../reports/pilot.md)). Commons photos, not phone photos.

| True car | Often named as | Count |
|---|---|---|
| Porsche 911 993 | 911 964 | 6 |
| Land Cruiser J100 | Patrol Y61 | 3 |
| Patrol Y61 | Land Cruiser J100 | 3 |
| Patrol Y60 | Land Cruiser J70 | 3 |
| Mustang VI | Mustang V | 3 |
| Land Cruiser J70 / J300 | Land Cruiser J200 | 2 each |

The weakest classes are Patrol Y60 (60%, 10 photos), Ferrari 458 (72%) and Land Cruiser J70 (75%). 16.9% of unsupported cars
are still accepted as one of the 24. 22.9% of supported cars are turned away as "not recognised". Tell testers so.

## Backend: no public server yet

Requirements: HTTPS, the PC not exposed, nothing paid, and no account created without approval. Auth, rate limits and
server-side XP are unchanged. The server needs about 44 MB at idle and up to about 225 MB under load at 4000 px (measured
under a 512 MB / 1 CPU limit).

| Option | Fit | Caveats |
|---|---|---|
| **Oracle Cloud Always Free, Ampere A1** (recommended) | ARM64 VM. Reported at 2 OCPU / 12 GB since a 2026 cut (was 4 / 24). Plenty for one Rust process, with a real disk for SQLite, and it gives real **ARM64** server numbers. | Needs an account with card verification. Idle free instances can be reclaimed. Region choice matters for GCC latency. Limits changed in 2026, so check the current page before signing up. |
| Google Cloud e2-micro (Always Free) | 1 GB RAM, x86, standard disk. The server fits. | US regions only (us-west1, us-central1, us-east1), so latency from the GCC is higher. Card verification. Static IP and egress beyond the allowance cost money. |
| Cloudflare Tunnel from the PC | Free | **Rejected:** it serves from your PC, which the brief rules out. It also caps request bodies at 100 MB on the free plan. |
| Fly.io | | No standing free tier for new accounts found (trial only). A changelog entry from 2026-11-23 mentions a free plan, but I could not confirm it. Not recommended until verified. |
| Platforms with ephemeral disks | | SQLite would be lost on restart. Unsuitable. |

HTTPS on a VM: Caddy (distro package) in front of `127.0.0.1:8420`, with automatic Let's Encrypt. That needs a host name,
for example a free dynamic-DNS subdomain, which is another account to approve. Then use `deploy/autodex.service` (already
sets `AUTODEX_REQUIRE_INVITE=1`).

Backup and recovery: `autodex-server backup FILE` makes a consistent online copy. Run it daily from a systemd timer, keep 7
copies, copy them off the VM (to the PC with `scp`, pulled from the PC side), and restore-test once before inviting anyone.
Restoring means stopping the service, putting the copy at `AUTODEX_DB` and starting the service. Migrations run on start.

## Release testing (after distillation finishes)

Partly run 2026-12-15 on the emulator: [reports/release-tests-0.1.0.md](../reports/release-tests-0.1.0.md) (9 passed, 0 failed; the
account steps wait for two invitation codes). Results are labelled **emulator** or **phone**.

1. Clean install of the release APK on the emulator (x86_64). Login against an HTTPS test server, `http://` refused, `http://127.0.0.1` refused.
2. Upgrade: a development build over the release must be refused for its key (build it with a version code above the
   release's, or Android refuses it as a downgrade first). Development and release keys differ, so testers must start from a release. Then release 100 → 101: data kept.
3. Auth: register with and without an invitation code, login, logout (warning, photos wiped, session revoked), sign out everywhere, password change, deletion.
4. Recognition on the 717-photo test split through the emulator (`android/emu_test.py`), plus the hardening suite (`android/hardening_test.py`).
5. Network failures: server down, timeouts, airplane mode during identify and logout (revocation retried later).
6. `apksigner verify --print-certs` (release certificate), APK size, cold start and identify latency, all **emulator** figures.
7. ARM64: on the Galaxy A55 when you can connect it. Install, same flows, latency. Only these are phone figures.

## Blockers before publishing the draft

1. **Hosting:** choose an option above and approve creating its account, plus a domain or DNS name for HTTPS.
2. **Release testing** above, after distillation.
3. **Licence:** your choice of licence for the code, or keep all rights reserved for the beta.
4. **Weights:** redistribution rights. This blocks publishing a model and offline recognition, not the server-side beta.
5. **Tester access:** personal-repository collaborators get write access (docs/github-publication.md).
6. **Key backup** done and tested.
7. Bundle the dependencies' licence texts with binaries before any distribution outside the collaborators.
