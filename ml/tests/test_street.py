import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import pytest
from PIL import Image
import street
from data import load_split
from licence_audit import problems

def test_training_code_cannot_open_the_street_set(tmp_path):
    (tmp_path / "street").mkdir()
    with pytest.raises(PermissionError): load_split(tmp_path / "street", "train")

def test_import_strips_metadata_and_skips_repeats(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(street, "ROOT", tmp_path / "out"); d = tmp_path / "in/ferrari-458"; d.mkdir(parents=True)
    ex = Image.Exif(); ex[0x0110] = "SECRETPHONE"; ex[0x0112] = 6; Image.new("RGB", (400, 200), "red").save(d / "a.jpg", exif=ex)
    street.add(tmp_path / "in"); street.add(tmp_path / "in"); r = street.index(); assert len(r) == 1
    f = tmp_path / "out" / r[0]["path"]; assert b"SECRETPHONE" not in f.read_bytes() and Image.open(f).size == (200, 400) and not Image.open(f).getexif()

def test_licence_problems():
    ok = dict(licence="CC BY-SA 4.0", author="A", attribution="", uploader="u", licence_url="https://creativecommons.org/licenses/by-sa/4.0", page="https://commons.wikimedia.org/wiki/File:X.jpg")
    assert not problems(ok) and problems(ok | {"licence": "CC BY-NC 4.0"}) and problems(ok | {"licence_url": ""}) and problems(ok | {"author": "", "uploader": ""})
    assert not problems(ok | {"licence": "CC0", "licence_url": "", "author": ""})


def test_training_code_cannot_open_the_fresh_set(tmp_path):
    (tmp_path / "fresh").mkdir()
    with pytest.raises(PermissionError): load_split(tmp_path / "fresh", None)
