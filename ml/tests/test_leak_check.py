import csv, json, sys
import leak_check

F = ["path", "class", "box", "split", "group", "dhash", "sha256", "person"]


def put(root, name, rows):
    (root / "data" / name).mkdir(parents=True)
    with (root / "data" / name / "split.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, F); w.writeheader(); [w.writerow(dict(zip(F, r))) for r in rows]


def test_drops_copies_near_copies_and_known_photographers(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path); (tmp_path / "artifacts/phase2").mkdir(parents=True)
    put(tmp_path, "pilot", [("a", "x", "", "train", "g", "00000000000000ff", "s1", "alice")])
    put(tmp_path, "fresh", [("1", "f", "", "test", "g", "ffffffff00000000", "s1", "zed"),       # same file
                            ("2", "f", "", "test", "g", "00000000000000fe", "s9", "yan"),       # 1 bit from a pilot photo
                            ("3", "f", "", "test", "g", "ffff0000ffff0000", "s8", "alice"),     # known photographer
                            ("4", "f", "", "test", "g", "ffff0000ffff0000", "s7", ""),          # photographer unknown
                            ("5", "f", "", "test", "g", "0f0f0f0f0f0f0f0f", "s6", "bob")])      # kept
    monkeypatch.setattr(sys, "argv", ["x", "fresh", "--against", "pilot"]); leak_check.main()
    kept = [r["path"] for r in csv.DictReader(open("data/fresh/clean.csv"))]
    assert kept == ["5"] and json.load(open("artifacts/phase2/fresh_leak.json"))["kept"] == 1
