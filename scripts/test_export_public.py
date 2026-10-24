import csv
import json
import re
import runpy
import sys
from datetime import datetime, timezone

import crawl_cafe24
import export_app_data


def test_catalog_version_changes_for_each_export(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "products_full.csv").write_text(
        "brand_slug,product_no,source_url,name,status\n"
        "test,1,https://shop.example/1,셔츠,ON_SALE\n",
        encoding="utf-8",
    )
    (data / "brands_seed.csv").write_text("slug\ntest\n", encoding="utf-8")
    for name in ("product_tags_full.json", "product_sizes.json"):
        (data / name).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(crawl_cafe24, "DATA", data)
    monkeypatch.setattr(export_app_data.photo_attrs, "load", lambda: {})
    monkeypatch.setattr(export_app_data.photo_attrs, "load_pattern_fix", lambda: {})

    class FixedClock(datetime):
        second = 5

        @classmethod
        def now(cls, tz):
            assert tz == timezone.utc
            return cls(2026, 12, 12, 10, 0, cls.second, tzinfo=tz)

    versions = []
    for attempt, second in enumerate((5, 8, 8)):
        FixedClock.second = second
        out = tmp_path / f"export-{attempt}"
        monkeypatch.setattr(sys, "argv", ["export_app_data.py", "--out", str(out)])
        main = runpy.run_path(export_app_data.__file__)["main"]
        main.__globals__.update(DATA=data, datetime=FixedClock)
        assert main() == 0
        catalog = json.loads((out / "catalog.json").read_text(encoding="utf-8"))
        version = catalog["v"]
        assert re.fullmatch(rf"2026-12-12T10:00:{second:02d}Z-[0-9a-f]{{32}}", version)
        versions.append(version)
    assert len(set(versions)) == 3


def test_export_uses_current_exclusions_for_stale_product_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(crawl_cafe24, "DATA", tmp_path)
    for path, number in (("excluded_products.csv", " 123 "), ("dead_products.csv", "124"),
                         ("dead/0.csv", "125")):
        target = tmp_path / path
        target.parent.mkdir(exist_ok=True)
        with target.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerows([("브랜드", "상품번호"), ("a-brand", number)])

    rows = [{"brand_slug": "a-brand", "product_no": no} for no in ("123", "124", "125", "126")]
    other = {"brand_slug": "b-brand", "product_no": "123"}
    assert export_app_data.exclude_dropped(rows + [other], crawl_cafe24.load_dropped()) == [rows[-1], other]


def test_export_omits_only_incomplete_material_parts():
    complete = {"p": "겉감", "v": [["코튼", 33.3], ["나일론", 66.7]]}
    missing = {"p": "안감", "v": [["폴리에스터", 95]]}
    excess = {"p": "충전재", "v": [["다운", 91], ["깃털", 10]]}
    invalid = {"p": "배색", "v": [["코튼", 100], ["나일론", 0]]}
    parts = [complete, missing, excess, invalid]

    assert export_app_data.complete_mat_parts(parts) == [complete]
    assert parts == [complete, missing, excess, invalid]
    assert export_app_data.complete_mat_parts([missing]) == []


def test_export_preserves_decimal_material_and_respects_empty_tag():
    row = {"brand_slug": "test", "product_no": "1", "source_url": "product"}
    crawl = {"product": {"description": "COTTON 46.5% MODAL 46.5% SPAN 7%"}}
    mat = [{"p": "", "v": [["코튼", 46.5], ["모달", 46.5], ["스판덱스", 7]]}]
    assert export_app_data.full(row, {"product": {"mat": mat}}, {}, crawl)["mat"] == mat
    assert export_app_data.full(row, {}, {}, crawl)["mat"] == mat
    assert "mat" not in export_app_data.full(row, {"product": {"mat": []}}, {}, crawl)
    crawl["product"]["description"] = "COTTON 46.5% MODAL 46.4% SPAN 7%"
    assert "mat" not in export_app_data.full(row, {}, {}, crawl)


def test_product_url_encodes_spaces_without_reencoding_existing_escapes():
    url = "https://shop.example/product/a b%20c\u00a0d/123/"
    assert export_app_data.app_product_url(url) == "https://shop.example/product/a%20b%20c%C2%A0d/123/"
