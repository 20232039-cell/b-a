import json

import pytest

from check_rebuild_coverage import LIMITS, compare, measure


def test_measure_checks_fresh_stats_and_recounts_stale_baseline(tmp_path):
    (tmp_path / "products_full.csv").write_text(
        "brand_slug,product_no,category,status,source_url\n"
        "store,1,Tops,ON_SALE,one\nstore,2,Pants,ON_SALE,two\n"
        "store,3,Bags,ON_SALE,three\nstore,4,Tops,SOLD_OUT,four\n",
        encoding="utf-8",
    )
    (tmp_path / "product_tags_full.json").write_text(
        json.dumps({"one": {"mat": ["cotton"]}, "two": {"mat": []}, "three": {"mat": ["nylon"]}}),
        encoding="utf-8",
    )
    (tmp_path / "product_sizes.json").write_text('{"one": {}}', encoding="utf-8")
    stats = tmp_path / "size_stats.json"
    stats.write_text('{"total_products": 5, "products_with_sizes": 1, "coverage": 0.2}', encoding="utf-8")
    expected = dict(total_products=4, size_coverage=0.25, material_coverage=0.5)
    assert measure(tmp_path, baseline=True) == expected
    with pytest.raises(ValueError, match="size_stats"):
        measure(tmp_path)
    stats.write_text('{"total_products": 4, "products_with_sizes": 1, "coverage": 0.25}', encoding="utf-8")
    assert measure(tmp_path) == expected


@pytest.mark.parametrize(
    "metric, edge, drop",
    [("total_products", 999, 998), ("size_coverage", 0.895, 0.894),
     ("material_coverage", 0.895, 0.894)],
)
def test_thresholds_and_manual_override(monkeypatch, metric, edge, drop):
    for _, name, _, _ in LIMITS:
        monkeypatch.delenv(name, raising=False)
    before = dict(total_products=1000, size_coverage=0.9, material_coverage=0.9)
    assert not compare(before, dict(before, **{metric: edge}))
    assert compare(before, dict(before, **{metric: drop}))
    assert not compare(before, dict(before, **{metric: drop}), allow_drop=True)
    name = next(name for key, name, _, _ in LIMITS if key == metric)
    monkeypatch.setenv(name, "1")
    assert not compare(before, dict(before, **{metric: drop}))


@pytest.mark.parametrize("value", ["NaN", "inf", "-1", "101", "invalid"])
def test_bad_threshold_also_fails_with_manual_override(monkeypatch, value):
    monkeypatch.setenv("REBUILD_MAX_PRODUCT_DROP_PCT", value)
    snapshot = dict(total_products=1000, size_coverage=0.9, material_coverage=0.9)
    with pytest.raises(ValueError, match="0~100"):
        compare(snapshot, snapshot, allow_drop=True)
