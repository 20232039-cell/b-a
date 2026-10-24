import csv
import json

import llm_fill


def test_blank_fill_respects_partial_and_full_lining(tmp_path, monkeypatch):
    monkeypatch.setattr(llm_fill, "DATA", tmp_path)
    tg = tmp_path / "product_tags_full.json"
    tg.write_text(json.dumps({u: {"tags": {}, "category": cat} for u, cat in
                              (("b", "Skirts"), ("c", "Skirts"))}))
    with (tmp_path / "products_full.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(("source_url", "category", "brand_slug", "product_no"))
        w.writerows((("b", "Skirts", "brand", 2), ("c", "Skirts", "brand", 3)))
    detail = tmp_path / "crawl" / "detail"
    detail.mkdir(parents=True)
    records = [
        {"product_no": 2, "description": "속바지 안감을 사용하여 비침 걱정 없이 착용 가능합니다."},
        {"product_no": 3, "description": "속바지 안감이 있습니다."},
    ]
    (detail / "brand.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    ocr = tmp_path / "crawl" / "ocr"
    ocr.mkdir()
    (ocr / "brand.jsonl").write_text(
        json.dumps({"product_no": 3, "ocr_text": "몸판 안감은 면 100%입니다."}), encoding="utf-8")
    inputs = tmp_path / "llm"
    inputs.mkdir()
    feel = [{"u": u, "out": {"feel": {"안감": "있음", "무게": "가벼움"}}} for u in ("b", "c")]
    (inputs / "feel.jsonl").write_text("\n".join(map(json.dumps, feel)))
    llm_fill.main()
    result = json.loads(tg.read_text())
    assert result["b"]["feel"] == {"무게": "가벼움"}
    assert result["c"]["feel"] == {"안감": "있음", "무게": "가벼움"}
