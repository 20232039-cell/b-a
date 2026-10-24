from size_from_ocr import (
    parse_detail_slash_rows,
    parse_indexed_detail_rows,
    preserve_measurement_ranges,
)


def test_detail_slash_rows_respect_explicit_girth_and_row_width():
    text = ("사이즈 가이드 사이즈 / 뒷기장 / 어깨너비 / 가슴둘레 / 소매기장 (cm) "
            "S / 74 / 51 / 122 / 58.5 M / 76 / 53 / 126 / 60 재는 방법에 따라 1~2cm")
    assert parse_detail_slash_rows(text) == (
        ["S", "M"], {"총장": [74, 76], "어깨": [51, 53], "가슴": [61, 63], "소매길이": [58.5, 60]})
    assert parse_detail_slash_rows(text.replace(" / 126", "")) is None
    assert parse_detail_slash_rows(text.replace("재는", "L / 78 / 55 재는")) is None
    assert parse_detail_slash_rows(text.replace("(cm)", "(inch)")) is None


def test_indexed_detail_rows_keep_banded_range_and_wide_skirt_hem():
    text = ("[SIZE] 2 size(S,M) 총장 Length : (1) 81 (2) 83 "
            "허리 : (1) 35(~39) (3) 38(~42) 엉덩이 : (1) 47 (2) 49밑단 : (1) 80 (2) 82 "
            "*단면(cm)기준 [MODEL] Height : 174 Waist : 22.5 Hip : 33.5")
    row = {"category": "Skirts", "brand_slug": "et-demain", "options": "S | M"}
    names, sizes, ranges = parse_indexed_detail_rows(text, row)
    assert names == ["S", "M"]
    assert sizes == {"총장": [81, 83], "엉덩이": [47, 49], "밑단": [80, 82]}
    assert preserve_measurement_ranges({"sizes": sizes}, raw_ranges=ranges)["ranges"] == {
        "허리": [[35, 39], [38, 42]]}
    assert parse_indexed_detail_rows(text, {**row, "options": "S"})[2] == {}
    assert parse_indexed_detail_rows(text.replace("2 size", "1 size"), row) is None


def test_indexed_detail_rows_keep_mixed_range_and_fixed_columns():
    text = ("[SIZE] 1, 2 size (S / M) 총장 : (1) 81 (2) 83 "
            "허리 : (1) 35 (~39) (2) 38 엉덩이 : (1) 47 (2) 49 *단면(cm)")
    _, sizes, ranges = parse_indexed_detail_rows(text, {"category": "Skirts"})
    assert sizes["허리"] == [None, 38]
    assert ranges["허리"] == [[35, 39], None]


def test_description_only_slash_rows_keep_size_zero(tmp_path, monkeypatch):
    import csv
    import json
    import sys

    import size_from_ocr as size

    crawl = tmp_path / "crawl"
    crawl.mkdir()
    url = "https://example.test/product/789/"
    row = {"brand_slug": "aeae", "product_no": "789", "source_url": url,
           "name": "T-shirt", "category": "Tops", "category_code": "tops", "options": "0 | 1"}
    with (tmp_path / "products_full.csv").open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(row))
        writer.writeheader()
        writer.writerow(row)
    text = ("SHOULDER / CHEST / SLEEVE / LENGTH (cm) "
            "(0) : 50.5 / 55 / 20.5 / 70.5 (1) : 51 / 57 / 21 / 71.5")
    (crawl / "aeae.jsonl").write_text(json.dumps({**row, "description": text}), encoding="utf-8")
    result = tmp_path / "product_sizes.json"
    for key, path in {"DATA": tmp_path, "CRAWL": crawl, "OCR": crawl / "ocr",
                      "BROWSER": crawl / "browser", "OUT": result, "MANUAL": tmp_path / "manual_sizes.csv",
                      "WRONG": tmp_path / "size_wrong.csv"}.items():
        monkeypatch.setattr(size, key, path)
    monkeypatch.setattr(size, "write_stats", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["size_from_ocr.py"])

    size.main()

    entry = json.loads(result.read_text())[url]
    assert entry["size_names"] == ["0", "1"]
    assert entry["sizes"] == {"어깨": [50.5, 51], "가슴": [55, 57],
                               "소매길이": [20.5, 21], "총장": [70.5, 71.5]}
