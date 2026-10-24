import json
import sys

from validate_export import main


def test_validate_export_checks_manifest_and_public_details(tmp_path, monkeypatch, capsys):
    out = tmp_path / "app"

    def write(name, obj):
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj), encoding="utf-8")
        return path.stat().st_size

    number = "shop-1"
    detail = {"id": number, "u": "shop%20shirt", "mat": [{"p": "", "v": [["코튼", 100]]}]}
    size = write("index/tops.json", [{"i": number}])
    ranges_size = write("size-ranges.json", {"rows": {}})
    write("brands/shop.json", [detail])
    write("catalog.json", {
        "count": 1, "brands": [{"s": "shop", "up": "https://shop.example/",
                                "bp": 1, "dp": 0, "cp": 0, "sp": 0, "ap": 0}],
        "cats": [{"c": "tops"}],
        "files": {"index/tops.json": {"n": 1, "bytes": size},
                  "brands/shop.json": {"n": 1, "parts": 1},
                  "size-ranges.json": {"n": 0, "bytes": ranges_size}},
    })
    excluded = tmp_path / "excluded.csv"
    excluded.write_text("브랜드,상품번호\n", encoding="utf-8")

    def run(name):
        issues = tmp_path / name
        monkeypatch.setattr(sys, "argv", ["validate_export.py", str(out), "--data", str(tmp_path),
                                          "--excluded", str(excluded), "--issues", str(issues)])
        return main(), issues.read_text(encoding="utf-8-sig")

    assert run("ok.csv") == (0, "검사,파일,ID,필드\n")
    assert "0건" in capsys.readouterr().out
    excluded.write_text("브랜드,상품번호\nshop,1\n", encoding="utf-8")
    detail["u"] = "shop shirt"
    detail["mat"][0]["v"][0][1] = 99
    write("brands/shop.json", [detail])
    write("index/tops.json", [])
    status, issues = run("bad.csv")
    assert status == 1
    for reason in ("비공개 상품 노출", "상품 주소 형식", "혼용률 부위 합계", "매니페스트 건수 불일치",
                   "매니페스트 바이트 불일치", "목록에 없는 조각 상품"):
        assert reason in issues
