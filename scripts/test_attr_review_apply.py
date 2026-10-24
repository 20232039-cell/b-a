"""사진 판독 반영(export_app_data.apply_attr_review) — 상품명 · 손으로 정한 값이 먼저이고, 색은 매장이 안 적은 상품만."""
import csv
import json

import pytest

import export_app_data as ex


def _run(tmp_path, monkeypatch, row, out, tags=None, model="claude-opus", cur_color=None, extra=None):
    base = tmp_path / "llm" / "attr_review"
    base.mkdir(parents=True)
    r = {"brand_slug": "b", "product_no": "1", "source_url": "u", "name": "", "subtype": "", "category": "Tops",
         "representative_color": "", "options": "S | M", **row}
    rec = {"u": "u", "status": "succeeded", "out": {"photo": "ok", **out},
           "cur": {"color(대표색)": r["representative_color"] if cur_color is None else cur_color}}
    (base / "a.jsonl").write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")
    (base / "a.summary.json").write_text(json.dumps({"model": model, "apply": True}), encoding="utf-8")
    for name, head, line in extra or []:
        with (tmp_path / name).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f); w.writerow(head); w.writerow(line)
    monkeypatch.setattr(ex, "DATA", tmp_path)
    monkeypatch.setattr(ex, "COLOR_FIXED", {})
    t = {"u": {"tags": dict(tags or {})}}
    more = [{**r, "source_url": f"x{i}", "subtype": s} for i, s in enumerate(["반팔", "탑", "미디원피스"])]
    ex.apply_attr_review([r] + more, t)
    return r, t["u"]["tags"]


def _fix(axis, verdict, *fix):
    return {axis: {"verdict": verdict, "fix": list(fix)}}


def test_plain_correction_is_applied(tmp_path, monkeypatch):
    r, t = _run(tmp_path, monkeypatch, {"name": "BIG LOGO TOP", "subtype": "탑"},
                {**_fix("subtype", "wrong", "반팔"), **_fix("pattern", "wrong", "단색")}, {"pattern": ["스트라이프"]})
    assert r["subtype"] == "반팔" and t["pattern"] == ["단색"]


@pytest.mark.parametrize("name,axis,now,new,kept", [
    ("체리 체크 셔츠", "pattern", ["체크"], ["단색"], True),
    ("CHECK POINT TRENCH", "pattern", ["체크"], ["단색"], False),
    ("DOT BUTTON T-SHIRT", "pattern", ["도트"], ["단색"], False),
    ("WOOL HALF COAT", "sleeve_length", ["반팔"], ["롱슬리브"], False),
    ("HARPER HALF SLEEVE TEE", "sleeve_length", ["반팔"], ["슬리브리스"], True),
    ("PUFFER JACKET", "sleeve_length", ["퍼프소매"], ["롱슬리브"], False),
    ("MAXI FLARE DRESS", "length", ["맥시"], ["미디"], True),
    ("BERMUDA SHORTS", "length", ["쇼츠"], ["버뮤다"], False),
    ("WIDE COLLAR SHIRT", "silhouette", ["와이드"], ["루즈핏"], False),
    ("CARA COLLAR JACKET", "neckline", ["카라"], ["스탠드카라"], False),
])
def test_product_name_wins_over_photo(tmp_path, monkeypatch, name, axis, now, new, kept):
    _, t = _run(tmp_path, monkeypatch, {"name": name}, _fix(axis, "wrong", *new), {axis: now})
    assert t[axis] == (now if kept else new)


def test_name_that_says_both_follows_photo():
    assert not ex.name_keeps("STRIPE CHECK SHIRT", ["스트라이프"], ["체크"], ex._NAME_SAYS)


def test_empty_axis_is_filled(tmp_path, monkeypatch):
    _, t = _run(tmp_path, monkeypatch, {"name": "TEE"}, _fix("neckline", "missing", "크루넥"))
    assert t["neckline"] == ["크루넥"]


def test_long_named_dress_stays_long(tmp_path, monkeypatch):
    r, _ = _run(tmp_path, monkeypatch, {"name": "셔링 롱 원피스", "subtype": "롱원피스"}, _fix("subtype", "wrong", "미디원피스"))
    assert r["subtype"] == "롱원피스"


def test_hand_checked_values_stay(tmp_path, monkeypatch):
    r, t = _run(tmp_path, monkeypatch, {"name": "TOP", "subtype": "탑"},
                {**_fix("subtype", "wrong", "반팔"), **_fix("neckline", "wrong", "브이넥"), **_fix("color", "missing", "블랙")},
                {"neckline": ["크루넥"]},
                extra=[("manual_items.csv", ["브랜드", "상품번호", "품목"], ["b", "1", "탑"]),
                       ("manual_tags.csv", ["브랜드", "상품번호", "축", "값"], ["b", "1", "neckline", "크루넥"]),
                       ("color_fix.csv", ["브랜드", "상품번호", "색"], ["b", "1", "레드"])])
    assert r["subtype"] == "탑" and t["neckline"] == ["크루넥"] and r["representative_color"] == ""


@pytest.mark.parametrize("row,want", [
    ({"name": "Standard Shirt", "representative_color": "블루"}, "스카이블루"),
    ({"name": "Standard Shirt", "representative_color": ""}, "스카이블루"),
    ({"name": "Standard Shirt BLUE", "representative_color": "블루"}, "블루"),
    ({"name": "Standard Shirt", "representative_color": "블루", "options": "BLUE | S"}, "블루"),
    ({"name": "Standard Shirt", "representative_color": "블루·블랙"}, "블루·블랙"),
    ({"name": "Standard Shirt [3COLOR]", "representative_color": ""}, ""),
])
def test_color_only_where_store_is_silent(tmp_path, monkeypatch, row, want):
    r, _ = _run(tmp_path, monkeypatch, row, _fix("color", "wrong", "스카이블루"))
    assert r["representative_color"] == want


def test_color_changed_after_review_stays(tmp_path, monkeypatch):
    r, _ = _run(tmp_path, monkeypatch, {"name": "Shirt", "representative_color": "그린"},
                _fix("color", "wrong", "스카이블루"), cur_color="블루")
    assert r["representative_color"] == "그린"


def test_color_from_other_reviewer_is_not_used(tmp_path, monkeypatch):
    r, _ = _run(tmp_path, monkeypatch, {"name": "Shirt"}, _fix("color", "missing", "블랙"), model="other")
    assert r["representative_color"] == ""
