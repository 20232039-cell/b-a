import json

import numpy as np

from similar_shoes import Product, build_lists, item_kind, neighbors, read_vectors


def shoe(pid, **changes):
    values = dict(pid=pid, brand=pid[0], kind=("스니커즈", ""), gender="WOMENSWEAR",
                  price=50000, color="블랙", material=frozenset({"가죽"}), family=None, image=pid)
    return Product(**(values | changes))


def test_catalog_label_cannot_override_use_or_boot_length():
    assert item_kind(dict(category_code="bags", name="Canvas Tote")) is None
    assert item_kind(dict(category_code="shoes", name="Pumps", subtype="플랫")) is None
    assert item_kind(dict(category_code="shoes", name="Triangle Flat")) == ("플랫", "")
    assert item_kind(dict(category_code="shoes", name="Knee-High Boots")) == ("부츠", "긴목")
    assert item_kind(dict(category_code="shoes", name="Chelsea Boots")) == ("부츠", "발목")
    assert item_kind(dict(category_code="shoes", name="Strap Sandals / Flip Flops")) is None


def test_order_brand_cap_colour_and_five_candidate_minimum():
    products = [
        shoe("q-1"), shoe("a-1", family=1), shoe("a-2", family=1), shoe("a-3"),
        shoe("a-4"), shoe("b-1"), shoe("b-2"), shoe("c-1"),
        shoe("d-1", kind=("부츠", "발목")), shoe("e-1", color="화이트"),
        shoe("f-1", gender="MENSWEAR"), shoe("g-1", price=160000),
        shoe("h-1", image="q-1"), shoe("i-1", material=frozenset({"면"})), shoe("j-1"),
    ]
    vectors = np.ones((len(products), 2), dtype=np.float32)
    vectors[-1] = [1, -1]
    got = neighbors(products, vectors)
    assert [pid for pid, _ in got["q-1"]] == ["a-1", "a-3", "b-1", "b-2", "c-1"]
    assert got == neighbors(products[::-1], vectors[::-1])
    assert "q-1" not in neighbors(products[:7], vectors[:7])


def test_no_off_sale_unknown_gender_or_colour_in_input(tmp_path, monkeypatch):
    rows, thin, brands = [], {}, {}
    for slug in "abcdefgh":
        pid = slug + "-1"
        thin[pid] = {"p": 50000, "g": "U", "co": "" if slug == "h" else "블랙"}
        brands[slug] = slug
        rows.append(dict(brand_slug=slug, product_no="1", category_code="shoes", subtype="스니커즈",
                         name="Canvas Sneakers", status="SOLD_OUT" if slug == "f" else "ON_SALE",
                         gender_target="" if slug == "g" else "UNISEX", source_url=slug, image_url=slug))

    def vectors(_path, urls):
        assert urls == {slug: slug for slug in "abcde"}
        return np.ones((5, 2)), {slug: i for i, slug in enumerate("abcde")}

    monkeypatch.setattr("similar_shoes.read_vectors", vectors)
    assert build_lists(rows, thin, brands, tmp_path, {}) == {}


def test_photo_update_prefers_matching_latest_vector(tmp_path):
    np.savez(tmp_path / "part_001.npz", E=[[1, 0], [1, 1]],
             meta=json.dumps([{"u": "same", "img": "current"}, {"u": "wrong", "img": "old"}]))
    np.savez(tmp_path / "part_002.npz", E=[[0, 1], [0, 0]],
             meta=json.dumps([{"u": "same", "img": "current"}, {"u": "same", "img": "old"}]))
    vectors, lookup = read_vectors(tmp_path, {"same": "current", "wrong": "current"})
    assert lookup == {"same": 0}
    np.testing.assert_array_equal(vectors[0], [0, 1])

