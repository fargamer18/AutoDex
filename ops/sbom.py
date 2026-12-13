"""Software bill of materials: Rust crates (server, native, on-device bench, from their Cargo.lock via `cargo metadata
--offline`), Python packages of the ML venv, the Android build's only runtime library, and the model weights.
Writes docs/sbom.cdx.json (CycloneDX 1.5) and prints a licence summary. Reads metadata only; builds nothing.
Usage: python3 ops/sbom.py [VENV_PYTHON]"""
import collections, json, pathlib, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[1]
VENV = sys.argv[1] if len(sys.argv) > 1 else "/var/tmp/autodex/venv/bin/python"
comps, seen = [], set()


def add(kind, name, version, lic, used_by, purl):
    k = (kind, name, version)
    if k in seen:
        next(c for c in comps if (c["_kind"], c["name"], c["version"]) == k)["_used_by"].add(used_by); return
    seen.add(k)
    comps.append({"_kind": kind, "_used_by": {used_by}, "type": "library", "name": name, "version": version, "purl": purl,
                  "licenses": [{"expression": lic}] if lic else []})


for crate in ["server", "native", "bench/ondevice"]:
    m = json.loads(subprocess.run(["cargo", "metadata", "--offline", "--format-version", "1", "--manifest-path", str(ROOT / crate / "Cargo.toml")],
                                  capture_output=True, text=True, check=True).stdout)
    # Only what the build really links: walk the resolved graph from the root, normal dependencies only.
    nodes = {n["id"]: n for n in m["resolve"]["nodes"]}; pk = {p["id"]: p for p in m["packages"]}
    todo, reach = [m["resolve"]["root"]], set()
    while todo:
        i = todo.pop()
        if i in reach: continue
        reach.add(i)
        todo += [d["pkg"] for d in nodes[i]["deps"] if any(k["kind"] in (None, "build") for k in d["dep_kinds"])]
    for i in reach:
        p = pk[i]
        if p["source"] is None: continue  # our own crates
        add("cargo", p["name"], p["version"], p.get("license"), crate, f"pkg:cargo/{p['name']}@{p['version']}")

py = subprocess.run([VENV, "-I", "-c", "import json,importlib.metadata as m;print(json.dumps([(d.metadata['Name'],d.version,d.metadata.get('License-Expression') or d.metadata.get('License') or '',[c for c in (d.metadata.get_all('Classifier') or []) if c.startswith('License')]) for d in m.distributions()]))"],
                    capture_output=True, text=True)
for name, ver, lic, cls in json.loads(py.stdout or "[]"):
    lic = lic.strip().splitlines()[0][:80] if lic.strip() else "; ".join(c.split(" :: ")[-1] for c in cls)
    add("pypi", name, ver, lic or None, "ml (training tools, not shipped)", f"pkg:pypi/{name.lower()}@{ver}")

add("maven", "kotlin-stdlib", "bundled with kotlinc", "Apache-2.0", "android (only runtime library in the APK)", "pkg:maven/org.jetbrains.kotlin/kotlin-stdlib")
add("model", "DINOv2 ViT-S/14 weights (teacher, not shipped)", "facebookresearch/dinov2", "Apache-2.0", "ml", "pkg:generic/dinov2-vits14")
add("model", "MobileNetV3 ImageNet weights (torchvision; baseline init)", "torchvision", "BSD-3-Clause (code); ImageNet-derived weights: terms unresolved, owner decision open", "ml, shipped model", "pkg:generic/torchvision-mobilenet-v3")

bom = {"bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
       "metadata": {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "component": {"type": "application", "name": "AutoDex"}},
       "components": [{k: v for k, v in c.items() if not k.startswith("_")} | {"properties": [{"name": "autodex:used_by", "value": ", ".join(sorted(c["_used_by"]))}]} for c in comps]}
(ROOT / "docs/sbom.cdx.json").write_text(json.dumps(bom, indent=1) + "\n")

shipped = [c for c in comps if c["_kind"] in ("cargo", "maven")]
by = collections.Counter((c["licenses"][0]["expression"] if c["licenses"] else "UNKNOWN") for c in shipped)
print(f"{len(comps)} components ({len(shipped)} in shipped binaries: server, libautodex, APK)")
for l, n in by.most_common(): print(f"  {n:4} {l}")
flag = [c for c in comps if not c["licenses"] or any(w in c["licenses"][0]["expression"].upper() for w in ("GPL", "AGPL", "SSPL", "PROPRIETARY", "UNKNOWN", "UNRESOLVED", "MPL", "CC-BY-NC", "NON-COMMERCIAL"))]
print("needs review:")
for c in flag: print(f"  {c['_kind']} {c['name']} {c['version']}: {c['licenses'][0]['expression'] if c['licenses'] else 'no licence metadata'} ({', '.join(sorted(c['_used_by']))})")
