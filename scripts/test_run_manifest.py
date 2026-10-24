import csv
import json

import pytest

import diff_manifest as diff
import run_manifest as manifest


def snapshot(root, *, value="면", stamp="2026-12-10T12:00:00Z"):
    root.mkdir()
    (root / "crawl/ocr").mkdir(parents=True)
    (root / "crawl/b.jsonl").write_text(
        '{"crawled_at":"2026-12-10T12:30:00+09:00"}\n'
        '{"crawled_at":"2026-12-10T04:00:00Z"}\n깨진 행\n', encoding="utf-8"
    )
    (root / "crawl/_weekly_log.jsonl").write_text("{}\n", encoding="utf-8")
    (root / "crawl/ocr/b.jsonl").write_text('{"ocr_text":"면 100%"}', encoding="utf-8")
    (root / "manual_items.csv").write_text(
        f'브랜드,상품번호,품목,왜\na,1,{value},"이름\n설명"\nb,2,셔츠,이름\n', encoding="utf-8"
    )
    (root / "products_full.csv").write_text(
        "brand_slug,product_no,source_url,name\na,1,u1,상품 A\nb,2,u2,상품 B\n", encoding="utf-8"
    )
    (root / "styles.csv").write_text("brand_slug,product_no,style_id\na,1,a1\n", encoding="utf-8")
    (root / "styles_stats.json").write_text(
        json.dumps({"generated_at": stamp, "by_brand": {"a": {"rows": 1}}}), encoding="utf-8"
    )
    (root / "product_tags_full.json").write_text('{"u1":{"tag":"원래"},"u2":{"tag":"원래"}}', encoding="utf-8")


def read_manifest(path, scripts):
    manifest.write_manifest(path, scripts=scripts)
    return json.loads((path / manifest.MANIFEST).read_text())


def test_stable_manifest(tmp_path):
    root = tmp_path / "data"
    snapshot(root)
    before = read_manifest(root, tmp_path)
    stored = (root / manifest.MANIFEST).read_bytes()
    stats = root / "styles_stats.json"
    stats.write_text(stats.read_text().replace("12:00", "13:00"))
    after = read_manifest(root, tmp_path)
    assert stored == (root / manifest.MANIFEST).read_bytes()
    assert before == after
    assert before["brands"] == {
        "b": {"crawl_records": 2, "latest_record_timestamp": "2026-12-10T04:00:00Z", "ocr_rows": 1}
    }
    assert set(before["inputs"]) == {"crawl/b.jsonl", "crawl/ocr/b.jsonl", "manual_items.csv"}
    assert before["inputs"]["crawl/b.jsonl"]["invalid_records"] == 1
    assert before["inputs"]["crawl/ocr/b.jsonl"]["lines"] == 1
    assert before["inputs"]["manual_items.csv"]["lines"] == 4
    assert before["outputs"]["styles_stats.json"]["rows"] == 1
    assert before["outputs"]["product_tags_full.json"]["rows"] == 2
    assert str(root).encode() not in stored


def test_partial_manifest_keeps_other_files(tmp_path):
    root = tmp_path / "data"
    snapshot(root)
    (root / "product_tags_full.json").write_text('{"broken":')
    result = read_manifest(root, tmp_path)
    assert result["errors"] == ["output:product_tags_full.json"]
    assert result["outputs"]["styles.csv"]["rows"] == 1
    assert result["outputs"]["product_tags_full.json"]["rows"] is None
    assert "sha256" in result["outputs"]["product_tags_full.json"]


@pytest.mark.parametrize("chunk", [1, 3, 10])
def test_json_chunks(tmp_path, monkeypatch, chunk):
    path = tmp_path / "data.json"
    path.write_text('{"items":{"a":1.25e-2,"b":{"c":["한글",true]}},"after":"ok"}')
    monkeypatch.setattr(manifest, "CHUNK", chunk)
    assert list(manifest.json_records(path, "items")) == [
        (True, "a", 0.0125), (True, "b", {"c": ["한글", True]}), (False, "after", "ok")
    ]


def test_diff_brand_changes_and_script_changes(tmp_path, capsys, monkeypatch):
    one, two = tmp_path / "first", tmp_path / "second"
    snapshot(one)
    snapshot(two, value="울")
    (two / "crawl/ocr/b.jsonl").write_text('{"ocr_text":"울 100%"}\n')
    (two / "product_tags_full.json").write_text('{"u1":{"tag":"면"},"u2":{"tag":"울"}}')
    before, after = (read_manifest(path, tmp_path) for path in (one, two))
    inputs, scripts, counts = diff.compare(before, after, one, two)
    assert inputs == {"a": ["manual_items.csv"], "b": ["crawl/ocr/b.jsonl"]}
    assert not scripts
    assert counts == {(brand, "product_tags_full.json", "brand_input_only", "changed"): 1
                      for brand in ("a", "b")}

    output = tmp_path / "diff.csv"
    monkeypatch.setattr("sys.argv", ["diff_manifest", str(one / manifest.MANIFEST), str(two / manifest.MANIFEST),
                                     str(one), str(two), "--csv", str(output)])
    diff.main()
    assert "합계 2행" in capsys.readouterr().out
    with output.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 4

    after["scripts"] = {"scripts/example.py": "test-hash"}
    _, _, counts = diff.compare(before, after, one, two)
    assert all(key[2] == "both_or_unknown" for key in counts)
    after["inputs"] = before["inputs"]
    _, _, counts = diff.compare(before, after, one, two)
    assert all(key[2] == "script_change" for key in counts)
    with pytest.raises(ValueError, match="지문"):
        diff.compare(before, after, two, one)


def test_rank_rows_compare_item_ids(tmp_path):
    one, two = tmp_path / "first", tmp_path / "second"
    snapshot(one)
    snapshot(two)
    name = "similar_items.json"
    (one / name).write_text('{"index":["a-1","b-2"],"items":{"a-1":[1,42],"b-2":[0,21]}}')
    (two / name).write_text('{"index":["b-2","a-1"],"items":{"a-1":[0,42],"b-2":[1,21]}}')
    before, after = (read_manifest(path, tmp_path) for path in (one, two))
    _, _, counts = diff.compare(before, after, one, two)
    assert not counts
