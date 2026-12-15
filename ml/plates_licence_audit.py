"""Per-image licence audit for the plate-detector photos (Open Images V7, class "Vehicle registration plate").

Approved 2026-12-14 as preparation for a from-scratch plate detector. Offline by default: reads the per-image rights records
that fetch_plates.py saved from Google's image lists (`<split>-rights.csv`: licence URL, author, Flickr page) and checks
every photo the detector would train or be evaluated on:

  - a rights record exists, the licence is one we accept (CC BY 2.0 or CC BY-SA 2.0 here; nothing non-commercial or "all
    rights reserved"), the author and the Flickr landing page are present, and the downloaded file exists;
  - writes data/plates/licence_audit.csv (every photo, its status) and data/plates/ATTRIBUTION.csv (author, title,
    licence, source page for every accepted photo), plus a summary JSON for the report.

What this does NOT do: confirm the licence on Flickr today. Google recorded it when the dataset was built and says to verify
each image. `--verify-flickr` does that through the Flickr API (flickr.photos.getInfo, which returns the current licence id),
but it needs an API key in FLICKR_API_KEY, i.e. a Flickr account: the owner's decision. Without it, the audit says
"recorded", not "verified".

    /var/tmp/autodex/venv/bin/python ml/plates_licence_audit.py [--data /var/tmp/autodex/oi] [--verify-flickr]
"""
import argparse, csv, json, os, pathlib, re, time, urllib.parse, urllib.request

ACCEPT = {"https://creativecommons.org/licenses/by/2.0/": "CC BY 2.0", "https://creativecommons.org/licenses/by-sa/2.0/": "CC BY-SA 2.0"}
# Flickr licence ids (flickr.photos.licenses.getInfo): 4 = CC BY 2.0, 5 = CC BY-SA 2.0, 9 = CC0, 10 = Public Domain Mark.
FLICKR_OK = {"4": "CC BY 2.0", "5": "CC BY-SA 2.0", "9": "CC0 1.0", "10": "Public Domain Mark"}
ROOT = pathlib.Path(__file__).resolve().parents[1]


def flickr_licence(photo_id, key):
    q = urllib.parse.urlencode({"method": "flickr.photos.getInfo", "api_key": key, "photo_id": photo_id, "format": "json", "nojsoncallback": 1})
    with urllib.request.urlopen(urllib.request.Request("https://api.flickr.com/services/rest/?" + q, headers={"User-Agent": "AutoDexLicenceAudit/0.1"}), timeout=30) as r:
        d = json.load(r)
    return d.get("photo", {}).get("license") if d.get("stat") == "ok" else None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default="/var/tmp/autodex/oi"); ap.add_argument("--out", default=str(ROOT / "data/plates"))
    ap.add_argument("--verify-flickr", action="store_true"); a = ap.parse_args()
    data, out = pathlib.Path(a.data), pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    key = os.environ.get("FLICKR_API_KEY") if a.verify_flickr else None
    if a.verify_flickr and not key: raise SystemExit("--verify-flickr needs FLICKR_API_KEY (a Flickr account: owner's decision)")
    rows, summary = [], {"accepted": 0, "rejected": 0, "by_split": {}, "by_licence": {}, "reasons": {}, "verified_on_flickr": 0 if key else None}
    for split in ("train", "validation", "test"):
        used = sorted(p.stem for p in (data / "img" / split).glob("*.jpg"))
        rights = {r["ImageID"]: r for r in csv.DictReader((data / f"{split}-rights.csv").open(newline=""))}
        ok = 0
        for i in used:
            r = rights.get(i); why = []
            if r is None: why.append("no rights record")
            else:
                if r["License"] not in ACCEPT: why.append(f"licence not accepted: {r['License'] or 'none'}")
                if not r["Author"].strip(): why.append("no author")
                if not re.match(r"https?://(www\.)?flickr\.com/", r["OriginalLandingURL"]): why.append("no Flickr page")
            status = "recorded" if not why else "rejected"
            if key and not why:
                lic = flickr_licence(re.search(r"/(\d+)(?:/|$)", r["OriginalLandingURL"].split("/in/")[0] + "/").group(1), key); time.sleep(1.1)
                if lic in FLICKR_OK: status = "verified"; summary["verified_on_flickr"] += 1
                else: status = "rejected"; why.append(f"Flickr today: licence {lic or 'unavailable (deleted or private)'}")
            for w in why: summary["reasons"][w.split(":")[0]] = summary["reasons"].get(w.split(":")[0], 0) + 1
            lic_name = ACCEPT.get(r["License"], r["License"]) if r else ""
            rows.append({"split": split, "image_id": i, "status": status, "licence": lic_name, "author": r["Author"] if r else "",
                         "title": r["Title"] if r else "", "source": r["OriginalLandingURL"] if r else "", "reasons": "; ".join(why)})
            if status != "rejected": ok += 1; summary["by_licence"][lic_name] = summary["by_licence"].get(lic_name, 0) + 1
        summary["by_split"][split] = {"photos": len(used), "accepted": ok}
        summary["accepted"] += ok; summary["rejected"] += len(used) - ok
    with (out / "licence_audit.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
    with (out / "ATTRIBUTION.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["image_id", "author", "title", "licence", "source"])
        for r in rows:
            if r["status"] != "rejected": w.writerow([r["image_id"], r["author"], r["title"], r["licence"], r["source"]])
    summary["annotations"] = "Open Images V7 boxes, CC BY 4.0 (Google LLC)"
    summary["status_meaning"] = "recorded = licence as recorded by Google when the dataset was built; verified = confirmed on Flickr by this run"
    (out / "licence_audit.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
