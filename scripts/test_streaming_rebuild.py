import csv
import json
import sys
from collections import Counter

import pytest

import crawl_cafe24 as crawl
import detail_from_ocr as detail
import size_from_ocr as size
import tag_items as tag
from json_output import write_json


def test_jsonl_keeps_last_row_in_first_position_across_line_separators(tmp_path, monkeypatch):
    path = tmp_path / "shop.jsonl"
    first = '{"product_no":1,"name":"이전"}'
    second = '{"product_no":2,"name":"다른 옷"}'
    last = '{"product_no":1,"name":"새 값"}'
    path.write_bytes(f"{first}\u2028깨진 줄\r\n\r{second}\v{last}".encode())
    monkeypatch.setattr(size, "_BAD_LINES", Counter())

    assert [row["name"] for row in size.iter_jsonl(path)] == ["이전", "다른 옷", "새 값"]
    assert size._BAD_LINES == {"shop.jsonl": 1}
    assert [(key, row["name"]) for key, row in tag.load_latest(path).items()] == [
        ("1", "새 값"), ("2", "다른 옷"),
    ]


def test_product_rebuild_reads_again_after_manual_sibling_pass(tmp_path, monkeypatch):
    store = tmp_path / "crawl"
    store.mkdir()
    for key, path in {"DATA": tmp_path, "CRAWL_DIR": store, "OUT_CSV": tmp_path / "products_full.csv",
                      "BRANDS_CSV": tmp_path / "brands_seed.csv"}.items():
        monkeypatch.setattr(crawl, key, path)
    monkeypatch.setattr(crawl, "_PREV_SZ", {})
    monkeypatch.setattr(crawl, "_PREV_TAGS", {})
    monkeypatch.setenv("MANUAL_ITEMS_SPREAD", "1")
    (tmp_path / "manual_items.csv").write_text(
        "브랜드,상품번호,분류,품목,왜\nshop,1,tops,티셔츠,매장 확인\n", encoding="utf-8"
    )
    one = {"product_no": 1, "name": "Old Cotton Tee", "price": 40000, "category_names": ["TOP"],
           "source_url": "https://shop.example/product/tee/1/", "image_url": "https://shop.example/img/1.jpg"}
    two = {**one, "product_no": 2, "name": "Linen Tee", "image_url": "https://shop.example/img/2.jpg"}
    last = {**one, "name": "Updated Cotton Tee"}
    (store / "shop.jsonl").write_text("\u2028".join(map(json.dumps, [one, two, last])), encoding="utf-8")
    (store / "zero.jsonl").touch()

    crawl.build_csv({"shop": "MENSWEAR", "zero": "MENSWEAR"})

    with crawl.OUT_CSV.open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert [(r["product_no"], r["name"]) for r in rows] == [("1", last["name"]), ("2", two["name"])]


def test_tag_cache_keeps_the_evidence_used_to_refine_pants(tmp_path, monkeypatch):
    monkeypatch.setattr(crawl, "CRAWL_DIR", tmp_path / "crawl")
    monkeypatch.setattr(crawl, "_PREV_TAGS", None)
    entries = {
        "denim": {"tags": {"material": ["데님"], "pattern": ["단색"]}},
        "synthetic": {"tags": {"material": ["데님"]}, "mat": [{"p": "겉감", "v": [["나일론", 100]]}]},
        "wool": {"tags": {"material": ["울"], "construction": ["투턱"]}},
    }
    (tmp_path / "product_tags_full.json").write_text(json.dumps(entries), encoding="utf-8")
    assert crawl._pants_refine("Denim Pants", "denim") == "데님"
    assert crawl._pants_refine("Denim Pants", "synthetic") is None
    assert crawl._pants_refine("Wide Pants", "wool") == "슬랙스"
    assert crawl._pants_refine("Denim Pants", "missing") is None


def set_detail_paths(tmp_path, monkeypatch):
    store = tmp_path / "crawl"
    (store / "ocr").mkdir(parents=True)
    (store / "detail").mkdir()
    monkeypatch.setattr(detail, "CRAWL", store)
    monkeypatch.setattr(detail, "OUT_DIR", store / "detail")
    monkeypatch.setattr(detail, "mine", lambda text: {
        "material": ["면 100%"] if text else [], "description": text, "care": [], "ok": bool(text),
    })
    monkeypatch.setattr(sys, "argv", ["detail_from_ocr.py"])
    return store


def test_detail_empty_brand_preserves_old_file_and_does_not_make_new_file(tmp_path, monkeypatch):
    store = set_detail_paths(tmp_path, monkeypatch)
    for brand in ("empty", "old"):
        (store / "ocr" / f"{brand}.jsonl").write_text('{"product_no":1}\n', encoding="utf-8")
    (detail.OUT_DIR / "old.jsonl").write_bytes(b"old\n")
    (store / "ocr" / "shop.jsonl").write_text(
        '{"product_no":2,"ocr_text":"첫 옷"}\u2028{"product_no":1,"ocr_text":"둘째 옷"}', encoding="utf-8"
    )

    assert detail.main() == 0
    assert not (detail.OUT_DIR / "empty.jsonl").exists()
    assert (detail.OUT_DIR / "old.jsonl").read_bytes() == b"old\n"
    written = (detail.OUT_DIR / "shop.jsonl").read_bytes()
    assert written.endswith(b"\n") and "첫 옷".encode() in written
    assert [json.loads(line)["product_no"] for line in written.splitlines()] == [2, 1]


def test_detail_limit_still_rejects_bad_encoding_before_writing(tmp_path, monkeypatch):
    store = set_detail_paths(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["detail_from_ocr.py", "--limit", "1"])
    (store / "ocr" / "shop.jsonl").write_bytes(
        b'{"product_no":1,"ocr_text":"cotton"}\n{"product_no":2}\n' + b'\n' * 20000 + b'\xff'
    )
    with pytest.raises(UnicodeDecodeError):
        detail.main()
    assert not (detail.OUT_DIR / "shop.jsonl").exists()


@pytest.mark.parametrize("options", [{"indent": 0}, {"separators": (",", ":")}])
@pytest.mark.parametrize("data", [{}, {"둘째": {"허리": [33.25, None]}, "첫째": "한글\n"}])
def test_streamed_json_matches_original_bytes(tmp_path, options, data):
    target = tmp_path / "out.json"
    write_json(target, data, **options)
    assert target.read_bytes() == json.dumps(data, ensure_ascii=False, **options).encode("utf-8")


@pytest.mark.parametrize(("value", "error"), [(object(), TypeError), ("\ud800", UnicodeEncodeError)])
def test_streamed_json_failure_preserves_previous_file(tmp_path, value, error):
    target = tmp_path / "out.json"
    target.write_bytes(b"old")
    with pytest.raises(error):
        write_json(target, {"후속": value})
    assert target.read_bytes() == b"old"


def test_streamed_preview_remains_exclusive(tmp_path):
    target = tmp_path / "preview.json"
    write_json(target, {"서울": []}, exclusive=True, separators=(",", ":"))
    with pytest.raises(FileExistsError):
        write_json(target, {}, exclusive=True)
    assert target.read_bytes() == '{"서울":[]}'.encode("utf-8")


@pytest.mark.parametrize("with_fill", [False, True])
def test_size_reuses_last_address_row_and_preserves_empty_outputs(tmp_path, monkeypatch, with_fill):
    store = tmp_path / "crawl"
    store.mkdir()
    for key, path in {"DATA": tmp_path, "CRAWL": store, "OCR": store / "ocr", "BROWSER": store / "browser",
                      "OUT": tmp_path / "product_sizes.json", "MANUAL": tmp_path / "manual_sizes.csv",
                      "WRONG": tmp_path / "size_wrong.csv"}.items():
        monkeypatch.setattr(size, key, path)
    monkeypatch.setattr(sys, "argv", ["size_from_ocr.py"])
    product_csv = tmp_path / "products_full.csv"
    product_csv.write_text(
        "brand_slug,product_no,source_url,name,category,category_code,item_type,options\n"
        "a,1,shared,첫 옷,Tops,tops,셔츠,S\n"
        "b,2,another,둘째 옷,Tops,tops,셔츠,M\n"
        "c,3,shared,셋째 옷,Tops,tops,셔츠,L\n", encoding="utf-8"
    )
    if with_fill:
        fill_dir = tmp_path / "llm"
        fill_dir.mkdir()
        for file_name, chest in (("size.jsonl", 49), ("size2.jsonl", 52)):
            entry = {"u": "shared", "out": {"names": ["L"], "rows": {"총장": [65], "가슴": [chest]}}}
            (fill_dir / file_name).write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
    looked_up = []

    def capture(_tables, index):
        looked_up.append(index)
        return set()

    monkeypatch.setattr(size, "shop_wide_browser", capture)
    stats = tmp_path / "size_stats.json"
    write_stats = size.write_stats
    monkeypatch.setattr(size, "write_stats", lambda *args: write_stats(*args, path=stats))

    size.main()

    assert list(looked_up[0]) == ["shared", "another"]
    assert looked_up[0]["shared"]["product_no"] == "3"
    if with_fill:
        entry = json.loads(size.OUT.read_bytes())["shared"]
        assert entry["brand_slug"] == "c"
        assert entry["sizes"]["가슴"] == [52.0]
    else:
        assert size.OUT.read_bytes() == b"{}"
    assert len((tmp_path / "size_manual_url_review.csv").read_text(encoding="utf-8-sig").splitlines()) == 1
    assert json.loads(stats.read_text(encoding="utf-8"))


def test_tag_zero_row_brand_leaves_the_previous_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tag, "DATA", tmp_path)
    monkeypatch.delenv(tag._DETAIL_PREVIEW_ENV, raising=False)
    (tmp_path / "products_full.csv").write_text("brand_slug,product_no\nother,1\n", encoding="utf-8")
    out = tmp_path / "tags.json"
    out.write_bytes(b'{"old":{}}')
    monkeypatch.setattr(sys, "argv", ["tag_items.py", "--out", str(out), "--brands", "empty"])
    with pytest.raises(SystemExit) as error:
        tag.main()
    assert error.value.code == 2
    assert out.read_bytes() == b'{"old":{}}'


def test_fold_color_caption_uses_retained_gallery_tuples(tmp_path, monkeypatch):
    monkeypatch.setattr(crawl, "CRAWL_DIR", tmp_path)
    ocr = tmp_path / "ocr"
    ocr.mkdir()
    row = {"brand_slug": "shop", "product_no": "2", "name": "Linen Jacket / SIGNAL",
           "source_url": "https://shop.example/product/jacket/2/", "representative_color": ""}
    key = ("shop", "2")
    members = {row["source_url"]: [{"product_no": "1"}]}
    data = {"product_no": 1, "ocr_text": "Colors\nSIGNAL: 블랙",
            "images": [{"url": "caption.jpg", "chars": 15}, {"url": "unused.jpg", "chars": 0}]}
    (ocr / "shop.jsonl").write_text(json.dumps(data), encoding="utf-8")
    inherited = {key: "아이보리"}
    assert crawl._fold_color_captions([row], members, inherited, {key: ("cover.jpg", "caption.jpg")}) == {
        key: "블랙",
    }
    assert crawl._fold_color_captions([row], members, inherited, {key: ("cover.jpg",)}) == {}
