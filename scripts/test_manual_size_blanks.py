import csv

import size_from_ocr


def test_manual_sizes_preserve_dashes_in_place(tmp_path, monkeypatch):
    path = tmp_path / "manual_sizes.csv"
    url = "https://a.example/product/shirt/1/"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["브랜드", "링크", "사이즈이름", "항목", "값"])
        w.writerow(["a", url, "S·M·L", "총장", "60·-·65"])
        w.writerow(["a", url, "S·M·L", "어깨", "-·-·-"])
    monkeypatch.setattr(size_from_ocr, "MANUAL", path)
    entry = size_from_ocr.load_manual()[url]
    assert entry["size_names"] == ["S", "M", "L"]
    assert entry["sizes"] == {"총장": [60, None, 65]}


def test_manual_sizes_preserve_empty_cells_in_place(tmp_path, monkeypatch):
    path = tmp_path / "manual_sizes.csv"
    url = "https://a.example/product/shirt/1/"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["브랜드", "링크", "사이즈이름", "항목", "값"])
        w.writerow(["a", url, "S·M·L", "총장", "·63·65"])
        w.writerow(["a", url, "S·M·L", "어깨", "42| |46"])
        w.writerow(["a", url, "S·M·L", "가슴", "50··"])
        w.writerow(["a", url, "S·M·L", "밑단", "··"])
    monkeypatch.setattr(size_from_ocr, "MANUAL", path)

    assert size_from_ocr.load_manual()[url]["sizes"] == {
        "총장": [None, 63, 65],
        "어깨": [42, None, 46],
        "가슴": [50, None, None],
    }
