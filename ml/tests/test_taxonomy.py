"""Cars used to train, tune and test rejection must be different models, and none may be a supported vehicle."""
import csv, pathlib, re
T = pathlib.Path(__file__).parents[2] / "taxonomy"
rows = lambda f: list(csv.DictReader((T / f).open()))

def test_unknown_sets_are_disjoint():
    known, unk, other = rows("vehicles.csv"), rows("pilot_unknown.csv"), rows("pilot_other.csv")
    assert all(r["id"].startswith(("val-", "test-")) for r in unk) and all(r["id"].startswith("other-") for r in other)
    cats = [r["category"] for r in known + unk + other]; assert len(cats) == len(set(cats))
    names = {s: {re.sub(r"^(val|test|other)-", "", r["id"]) for r in unk + other if r["id"].startswith(s)} for s in ("val", "test", "other")}
    assert not names["val"] & names["test"] and not names["other"] & (names["val"] | names["test"])

def test_catalogue_files_refer_to_known_vehicles():
    ids = {r["id"] for r in rows("vehicles.csv")}
    for f in ("specs.csv", "rarity.csv", "variants.csv"): assert {r["vehicle_id"] for r in rows(f)} <= ids
    assert {r["vehicle_id"] for r in rows("specs.csv")} == ids
    assert all(re.fullmatch(r"https://en\.wikipedia\.org/w/index\.php\?oldid=\d+", r["source"]) for r in rows("specs.csv"))
