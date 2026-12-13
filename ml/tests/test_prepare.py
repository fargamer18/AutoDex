import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
import numpy as np, pytest
from prepare import assign, join, person, plates

@pytest.mark.parametrize("t,want", [("File:1990 BMW 325i (H123 ABC).jpg", {"H123ABC"}), ("File:BMW E30 WJD832M front.jpg", {"WJD832M"}), ("File:LAND CRUISER (3DA-FJA300W).jpg", set()), ("File:Land Cruiser FZJ80R.jpg", set()),
    ("File:DSC01234.jpg", set()), ("File:Toyota Camry XV40 2007.jpg", set()), ("File:Nissan Patrol Y62 400HP.jpg", set()), ("File:IMG 2034.jpg", set())])
def test_plates(t, want): assert plates(t) == want

def test_person(): assert person("Kevauto") == person("kevauto ") and person("Alex from Ithaca, NY") == "alex"

def rows(*r): return [dict(zip(("author", "uploader", "class", "title", "hash"), x)) for x in r]

def test_joins():
    r = rows(("ann", "ann", "a", "x", 0), ("ann", "bot", "b", "y", 2**64 - 1), ("bob", "bob", "a", "car AB12 CDE", 2**32 - 1), ("cat", "cat", "a", "AB12CDE rear", 2**63), ("dan", "dan", "a", "z", 12345), ("eve", "eve", "b", "w", 12345))
    e = np.eye(6, dtype=np.float32); e[5] = e[4]
    d, why = join(r, e)
    assert d.find(0) == d.find(1) and d.find(2) == d.find(3) and d.find(4) == d.find(5)
    assert len({d.find(i) for i in (0, 2, 4)}) == 3

def test_similar_hash_alone_is_not_a_duplicate():
    d, _ = join(rows(("a", "a", "c", "x", 7), ("b", "b", "c", "y", 7)), np.eye(2, dtype=np.float32))
    assert d.find(0) != d.find(1)

def test_transfer_bot_does_not_join_strangers():
    r = rows(*[(f"p{i}", "Flickr upload bot", "c", "x", 0) for i in range(8)]); d, _ = join(r, np.eye(8, dtype=np.float32))
    assert len({d.find(i) for i in range(8)}) == 8

def test_groups_are_never_split():
    rng = np.random.default_rng(0); g = {str(i): [{"class": str(rng.integers(3))} for _ in range(rng.integers(1, 9))] for i in range(200)}
    import collections
    tot = collections.Counter(r["class"] for v in g.values() for r in v); where, have = assign(g, tot, {"train": .7, "val": .15, "test": .15})
    assert set(where) == set(g) and abs(sum(have["test"].values()) / sum(tot.values()) - .15) < .03
