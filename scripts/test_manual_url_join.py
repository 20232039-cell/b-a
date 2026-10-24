import csv

import crawl_cafe24 as crawl
import tag_items


def test_manual_material_follows_product_url_change(tmp_path, monkeypatch):
    p = tmp_path / "manual_mat.csv"
    old = "https://a.example/product/old-name/17/category/2/display/1/"
    new = "https://a.example/product/new-name/17/"
    other = "https://b.example/product/new-name/17/"
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["브랜드", "링크", "부위", "섬유", "퍼센트", "왜"])
        w.writerow(["a", old, "겉감", "코튼", 100, "본문 표기"])
    monkeypatch.setattr(tag_items, "MANUAL_MAT", p)
    monkeypatch.setattr(tag_items, "MANUAL_MAT_RAW", {})
    rows = [
        {"brand_slug": "a", "product_no": "17", "source_url": new},
        {"brand_slug": "b", "product_no": "17", "source_url": other},
    ]

    out = {}
    assert new not in tag_items.load_manual_mat(rows, out)
    assert out[new] == [{"p": "", "v": [["코튼", 100]]}]
    assert tag_items.MANUAL_MAT_RAW[new] == ["겉감 코튼 100% [본문 표기]"]
    assert other not in out


def test_manual_url_aliases_require_unambiguous_product():
    new = "https://a.example/product/current/17/"
    old = "https://a.example/product/detail.html?product_no=17"
    renamed = "https://a.example/product/old/17/"
    wrong_no = "https://a.example/product/old/17/?product_no=18"
    wrong_shop = "https://a.example/shop2/product/old/17/"
    rows = [{"brand_slug": "a", "product_no": "17", "source_url": new}]

    assert crawl.manual_url_aliases(rows, {old: "a"}) == {old: new}
    assert crawl.manual_url_aliases(rows, {old: "b", wrong_no: "a", wrong_shop: "a"}) == {}
    assert crawl.manual_url_aliases(rows, {old: "a", renamed: "a"}) == {}
    assert crawl.manual_url_aliases(rows, {old: "a", new: "a"}) == {}
    assert crawl.manual_url_aliases(rows * 2, {old: "a"}) == {}


def test_manual_number_loaders_share_prefixed_key(tmp_path, monkeypatch):
    monkeypatch.setattr(crawl, "DATA", tmp_path)
    row = "example-shop,example-shop-17"
    (tmp_path / "manual_items.csv").write_text(
        f"브랜드,상품번호,분류,품목\n{row},tops,티셔츠\n", encoding="utf-8")
    (tmp_path / "manual_colors.csv").write_text(
        f"브랜드,상품번호,색\n{row},화이트\n", encoding="utf-8")
    path = tmp_path / "manual_tags.csv"
    path.write_text(f"브랜드,상품번호,축,값,동작\n{row},color,화이트,더하기\n", encoding="utf-8")
    tagger = tag_items.Tagger({ax: {} for ax in tag_items.AXES})
    key = ("example-shop", "17")
    assert crawl.load_manual_items()[key]["품목"] == "티셔츠"
    assert crawl.load_manual_colors()[key] == "화이트"
    assert tag_items.load_manual_tags(path, tagger)[key]["color", "화이트"] == "더하기"


def test_partial_tag_rebuild_preserves_unreadable_output(tmp_path, monkeypatch):
    import json
    import sys

    import pytest

    path = tmp_path / "tags.json"
    unreadable = '{"old-product":'
    path.write_text(unreadable, encoding="utf-8")
    (tmp_path / "products_full.csv").write_text(
        "brand_slug,source_url,product_no,category,name\na,https://a.example/1,1,Tops,티셔츠\n",
        encoding="utf-8")
    vocab = tmp_path / "vocab.json"
    vocab.write_text(json.dumps({ax: {} for ax in tag_items.AXES}), encoding="utf-8")
    monkeypatch.setattr(tag_items, "DATA", tmp_path)
    monkeypatch.setattr(tag_items, "VOCAB", vocab)
    for field in ("CRAWL", "OCR", "BROWSER", "SIZEGUIDE"):
        monkeypatch.setattr(tag_items, field, tmp_path / field.lower())
    monkeypatch.setattr(tag_items, "MANUAL_MAT", tmp_path / "manual_mat.csv")
    monkeypatch.setattr(sys, "argv", ["tag_items.py", "--brands", "a", "--out", str(path)])

    with pytest.raises(json.JSONDecodeError):
        tag_items.main()
    assert path.read_text(encoding="utf-8") == unreadable


def test_empty_brand_selection_keeps_existing_tag_file(tmp_path, monkeypatch):
    import json
    import sys
    import pytest

    path = tmp_path / "tags.json"
    original = '{"old":{"brand_slug":"unknown","tags":{}}}'
    path.write_text(original, encoding="utf-8")
    (tmp_path / "products_full.csv").write_text(
        "brand_slug,source_url,product_no,category,name\na,https://a.example/1,1,Tops,티셔츠\n",
        encoding="utf-8")
    vocab = tmp_path / "vocab.json"
    vocab.write_text(json.dumps({ax: {} for ax in tag_items.AXES}), encoding="utf-8")
    monkeypatch.setattr(tag_items, "DATA", tmp_path)
    monkeypatch.setattr(tag_items, "VOCAB", vocab)
    monkeypatch.setattr(tag_items, "MANUAL_MAT", tmp_path / "manual_mat.csv")
    for field in ("CRAWL", "OCR", "BROWSER", "SIZEGUIDE"):
        monkeypatch.setattr(tag_items, field, tmp_path / field.lower())
    for selected in ([], ["unknown"]):
        monkeypatch.setattr(sys, "argv", ["tag_items.py", "--out", str(path), "--brands", *selected])
        with pytest.raises(SystemExit) as error:
            tag_items.main()
        assert error.value.code == 2
        assert path.read_text(encoding="utf-8") == original


def test_partial_tag_rebuild_fills_only_missing_material(tmp_path, monkeypatch):
    import json
    import sys
    from types import SimpleNamespace

    current = [f"https://a.example/product/new/{no}/" for no in (17, 18, 19)]
    with (tmp_path / "products_full.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["brand_slug", "product_no", "source_url", "category", "name"])
        for no, url in zip((17, 18, 19), current):
            w.writerow(["a", no, url, "Tops", "티셔츠"])
    manual = tmp_path / "manual_mat.csv"
    with manual.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["브랜드", "링크", "부위", "섬유", "퍼센트"])
        for no in (17, 18, 19):
            w.writerow(["a", f"https://a.example/product/old/{no}/", "겉감", "코튼", 100])
    vocab = tmp_path / "vocab.json"
    vocab.write_text("{}", encoding="utf-8")
    out = tmp_path / "tags.json"
    existing = [{"p": "", "v": [["울", 100]]}]
    monkeypatch.setattr(tag_items, "DATA", tmp_path)
    monkeypatch.setattr(tag_items, "VOCAB", vocab)
    monkeypatch.setattr(tag_items, "MANUAL_MAT", manual)
    monkeypatch.setattr(tag_items, "MANUAL_MAT_RAW", {})
    monkeypatch.setattr(tag_items, "ensure_lexicon", set)
    monkeypatch.setattr(tag_items, "Tagger", lambda _: SimpleNamespace(tag=lambda *a, **kw: {}))
    monkeypatch.setattr(tag_items, "prepare_brand", lambda slug, items, **kwargs: ([(r, "", [], "ok", "") for r in items], frozenset()))

    def blend(slug, items, why=None, raw=None, fiber_names=None, composition_evidence=None, representative=None):
        if why is not None:
            why[current[2]] = ("conflict", "", [])
        return {current[1]: existing}

    monkeypatch.setattr(tag_items, "blend_of_brand", blend)
    monkeypatch.setattr(tag_items, "sleeve_of", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["tag_items.py", "--brands", "a", "--out", str(out)])

    out.write_text(json.dumps({
        "https://b.example/old/1/": {
            "brand_slug": "b",
            "mat": [{"p": "겉감", "v": [["코튼", 100]]}, {"p": "안감", "v": [["레이온", 101]]}],
            "mat_raw": "예전 원문",
            "tags": {"color": ["화이트"]},
        },
        "https://b.example/old/2/": {"brand_slug": "b", "mat": [{"p": "", "v": [["울", 99]]}]},
    }), encoding="utf-8")
    tag_items.main()
    tags = json.loads(out.read_text(encoding="utf-8"))
    assert tags["https://b.example/old/1/"] == {
        "brand_slug": "b", "mat": [{"p": "겉감", "v": [["코튼", 100]]}],
        "mat_raw": "예전 원문", "tags": {"color": ["화이트"]},
    }
    assert tags["https://b.example/old/2/"]["mat"] == []
    assert tags["https://b.example/old/2/"]["mat_rep"] == "울"
    assert tags[current[0]]["mat"] == [{"p": "", "v": [["코튼", 100]]}]
    assert tags[current[1]]["mat"] == existing
    assert tags[current[2]]["mat"] == []


def test_manual_size_aliases_keep_exclusions_and_unique_join(tmp_path, monkeypatch):
    import size_from_ocr as size

    monkeypatch.setattr(size, "DATA", tmp_path)
    manual_path = tmp_path / "manual_sizes.csv"
    monkeypatch.setattr(size, "MANUAL", manual_path)
    old = {i: f"https://a.example/product/old/{i}/" for i in range(1, 11)}
    new = {i: f"https://a.example/product/new/{i}/" for i in old}
    with manual_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["브랜드", "링크", "항목", "값", "왜"])
        for i, url in old.items():
            w.writerow(["b" if i == 10 else "a", url, "총장", "60", "검수" if i == 9 else ""])
        w.writerow(["a", new[5], "총장", ""])
        w.writerow(["a", "https://a.example/product/detail.html?product_no=6", "총장", "62"])
        w.writerow(["b", old[8], "가슴", "49"])
    (tmp_path / "size_unavailable.csv").write_text(f"링크\n{old[3]}\n", encoding="utf-8")
    (tmp_path / "no_size_confirmed.csv").write_text("브랜드,상품번호\na,4\n", encoding="utf-8")
    rows = [dict(brand_slug="a", product_no=str(i), source_url=u, category_code="tops", name="상의")
            for i, u in new.items()]
    rows.append({**rows[6], "source_url": "https://a.example/product/another/7/"})
    by_url = {r["source_url"]: r for r in rows}
    brands = {}
    manual = size.load_manual(brands)
    out = {}
    assert size.apply_manual_size_aliases(out, rows, by_url, manual, brands,
                                          size.manual_axis_fixes(), {new[2]}) == []
    assert set(out) == {new[1]}
    assert out[new[1]]["sizes"] == {"총장": [60]}
    assert out[new[1]] is not manual[old[1]]


def test_manual_size_aliases_compare_existing_table(tmp_path, monkeypatch):
    import size_from_ocr as size

    monkeypatch.setattr(size, "DATA", tmp_path)
    old = {i: f"https://a.example/product/old/{i}/" for i in range(1, 8)}
    new = {i: f"https://a.example/product/new/{i}/" for i in old}
    rows = [dict(brand_slug="a", product_no=str(i), source_url=u, category_code="tops", name="상의")
            for i, u in new.items()]
    by_url = {r["source_url"]: r for r in rows}

    def table(source, names, sizes, **extra):
        return dict(source=source, brand_slug="a", size_names=names, sizes=sizes, **extra)

    common = table("manual", ["S", "M"], {"총장": [60, 62], "가슴": [47, 50]})
    manual = {u: common for u in old.values()}
    manual[old[5]] = table("manual", None, {}, ranges={"허리": [[29, 41.5]]})
    manual[old[6]] = table("manual", ["S"], {"총장": [60]},
                           size_parts=[{"part": "하의", "size_names": ["S"], "sizes": {"허리": [33]}}])
    manual[old[7]] = table("manual", ["S", "M"], {"총장": [60, 62], "가슴": [None, 50]})
    before = {
        new[1]: table("ocr", ["M", "S"], {"총장": [63.5, 60], "가슴": [50, 47]}),
        new[2]: table("html", ["S", "M"], {"총장": [60, 64], "가슴": [47, 50]}),
        new[3]: table("html", [None, None], {"가슴": [47, 50]}),
        new[4]: table("ocr", ["S", "M"], {"총장": [60, 62], "가슴": [47, 50], "어깨": [39, 40]}),
        new[5]: table("html", ["FREE"], {}, ranges={"허리": [[29, 40]]}),
        new[6]: table("html", ["S"], {"총장": [60]},
                      size_parts=[{"part": "하의", "size_names": ["S"], "sizes": {"허리": [36]}}]),
        new[7]: table("ocr", ["S", "M"], {"총장": [60, 62], "가슴": [47, 50]}),
    }
    out = dict(before)
    review = size.apply_manual_size_aliases(out, rows, by_url, manual, {u: "a" for u in manual}, set(), set())
    reasons = {no: why for _, no, _, _, _, why in review}
    assert reasons["2"].startswith("1.5cm 초과")
    assert reasons["3"] == "비교할 수 있는 공통 칸 없음"
    assert reasons["6"].startswith("1.5cm 초과")
    assert reasons["7"] == "수기 우선 적용 시 기존 실측 칸 누락"
    assert set(reasons) == {"2", "3", "6", "7"}
    assert all(out[new[int(no)]] == before[new[int(no)]] for no in reasons)
    assert all(out[new[i]]["source"] == "manual" for i in (1, 4, 5))
    assert out[new[1]]["sizes"] == common["sizes"]
    assert out[new[4]]["sizes"]["어깨"] == [39, 40]
    assert out[new[5]]["ranges"] == {"허리": [[29, 41.5]]}


def test_manual_www_alias_requires_same_product_path_and_unique_brand():
    new = "https://shop.example/product/wool-coat/17/"
    old = "https://www.shop.example/product/wool-coat/17/category/2/display/1/"
    row = {"brand_slug": "a", "product_no": "17", "source_url": new}
    assert crawl.manual_url_aliases([row], {old: "a"}) == {old: new}
    assert crawl.manual_url_aliases([row], {old: "b"}) == {}
    for other in (
        old.replace("www.", "en."),
        old.replace("wool-coat", "wool-jacket"),
        old.replace("/17/", "/18/"),
        old + "?variant=19",
    ):
        assert crawl.manual_url_aliases([row], {other: "a"}) == {}
    assert crawl.manual_url_aliases([row, row], {old: "a"}) == {}
    assert crawl.manual_url_aliases([row], {old: "a", new: "a"}) == {}
    assert crawl.manual_url_aliases([row], {old: "a", old.removesuffix("/"): "a"}) == {}


def test_manual_www_alias_keeps_existing_same_host_behavior():
    new = "https://shop.example/product/wool-coat/17/"
    www = "https://www.shop.example/product/wool-coat/17/"
    first = "https://shop.example/product/old-coat/17/"
    second = "https://shop.example/product/detail.html?product_no=17"
    rows = [{"brand_slug": "a", "product_no": "17", "source_url": new}]
    assert crawl.manual_url_aliases(rows, {www: "a", first: "a"}) == {first: new}
    assert crawl.manual_url_aliases(rows, {www: "a", first: "a", second: "a"}) == {}


def test_manual_www_size_alias_preserves_current_numbers(tmp_path, monkeypatch):
    import size_from_ocr as size

    monkeypatch.setattr(size, "DATA", tmp_path)
    new = "https://shop.example/product/wool-coat/17/"
    old = "https://www.shop.example/product/wool-coat/17/"
    row = dict(brand_slug="a", product_no="17", source_url=new, category_code="outer", name="코트")
    current = dict(source="html", brand_slug="a", size_names=["S"], sizes={"총장": [60]})
    manual = dict(source="manual", brand_slug="a", size_names=["S"], sizes={"총장": [61], "가슴": [48]})
    out = {new: current}
    review = size.apply_manual_size_aliases(out, [row], {new: row}, {old: manual}, {old: "a"}, set(), set())
    assert len(review) == 1 and "www 변경 전후 값 다름" in review[0][-1]
    assert out[new] == current

    manual["sizes"]["총장"] = [60]
    review = size.apply_manual_size_aliases(out, [row], {new: row}, {old: manual}, {old: "a"}, set(), set())
    assert not review
    assert out[new]["sizes"] == {"총장": [60], "가슴": [48]}
