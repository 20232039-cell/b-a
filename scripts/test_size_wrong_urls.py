import size_from_ocr


def test_wrong_size_follows_same_store_product_number(tmp_path, monkeypatch):
    wrong = tmp_path / "size_wrong.csv"
    old = "https://store.test/product/old-name/25/"
    current = "https://store.test/product/detail.html?product_no=25"
    wrong.write_text(f"링크,왜\n{old},다른 옷 실측\n", encoding="utf-8")
    monkeypatch.setattr(size_from_ocr, "WRONG", wrong)
    rows = [
        {"source_url": current, "product_no": "25"},
        {"source_url": "https://en.store.test/product/old-name/25/", "product_no": "25"},
        {"source_url": "https://store.test/product/old-name/26/", "product_no": "25"},
    ]
    assert size_from_ocr.load_wrong(rows) == {old, current}
    rows.append({"source_url": "https://store.test/product/another/25/", "product_no": "25"})
    assert size_from_ocr.load_wrong(rows) == {old}
