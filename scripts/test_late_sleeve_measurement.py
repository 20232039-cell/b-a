import csv
import json

import llm_fill
from sleeve_measurement import sleeve_conflicts


ROW = {"name": "Knitted Coverall Jacket", "item_type": "재킷", "category": "Outerwear"}
SIZE = {"source": "manual", "sizes": {"소매길이": [25, 26, 26.5]}}
RAW = {"소매": [25, 26, 26.5], "_names": ["01", "02", "03"]}


def test_sleeve_checks_all_sizes_and_own_original_axis():
    assert sleeve_conflicts("롱슬리브", SIZE, ROW, RAW)
    mixed = {"source": "html", "sizes": {"소매길이": [25, 56]}}
    assert not sleeve_conflicts("롱슬리브", mixed, ROW, {"소매": [25, 56]})
    assert not sleeve_conflicts("롱슬리브", {**SIZE, "source": "sibling"}, ROW, RAW)
    raglan = {"source": "html", "sizes": {"화장": [25, 26, 26.5]}}
    assert not sleeve_conflicts("롱슬리브", raglan, ROW, {"화장": [25, 26, 26.5]})


def test_sleeve_keeps_layered_and_explicit_name():
    assert not sleeve_conflicts("롱슬리브", SIZE, ROW, {**RAW, "긴팔소매장": [65]})
    assert not sleeve_conflicts("롱슬리브", SIZE, {**ROW, "name": "Layered Tee"}, RAW)
    assert not sleeve_conflicts("롱슬리브", SIZE, {**ROW, "name": "Long Sleeve Tee"}, RAW)
    assert not sleeve_conflicts("반팔", {"source": "html", "sizes": {"소매길이": [62]}},
                                {**ROW, "name": "Short Sleeve Tee"}, {"소매길이": [62]})


def test_sleeve_keeps_single_value_and_ambiguous_measurement_points():
    single = {"source": "html", "sizes": {"소매길이": [24]}}
    assert not sleeve_conflicts("롱슬리브", single, ROW, {"소매길이": [24]})
    assert not sleeve_conflicts("롱슬리브", SIZE, {**ROW, "name": "케이프 맥시 코트"}, RAW)
    assert not sleeve_conflicts("롱슬리브", SIZE, {**ROW, "name": "Off-Shoulder Top"}, RAW)


def test_blank_fill_requires_own_sleeve_table(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_fill, "DATA", tmp_path)
    tag_file = tmp_path / "product_tags_full.json"
    tag_file.write_text(json.dumps({"a": {"tags": {}}, "b": {"tags": {}}}))
    (tmp_path / "product_sizes.json").write_text(json.dumps({"a": SIZE, "b": SIZE}))
    with (tmp_path / "products_full.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["source_url", "brand_slug", "product_no", *ROW])
        w.writeheader()
        w.writerow({"source_url": "a", "brand_slug": "brand", "product_no": "1", **ROW})
        w.writerow({"source_url": "b", "brand_slug": "brand", "product_no": "2", **ROW})
    crawl = tmp_path / "crawl"
    crawl.mkdir()
    (crawl / "brand.jsonl").write_text(
        json.dumps({"product_no": 1, "size_table": RAW}) + "\n"
        + json.dumps({"product_no": 2, "size_table": {**RAW, "긴팔소매장": [65]}}))
    inputs = tmp_path / "llm"
    inputs.mkdir()
    (inputs / "shape.jsonl").write_text("\n".join(
        json.dumps({"u": u, "out": {"sleeve_length": "롱슬리브", "conf": {"sleeve_length": "high"}}})
        for u in ("a", "b")))
    llm_fill.main()
    result = json.loads(tag_file.read_text())
    assert result["a"] == {"tags": {}}
    assert result["b"]["tags"]["sleeve_length"] == ["롱슬리브"]
