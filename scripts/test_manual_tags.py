import csv
from copy import deepcopy
from types import SimpleNamespace

from tag_items import apply_manual_tags, load_manual_tags


def test_manual_tags_without_csv_keeps_entry(tmp_path):
    entry = {"tags": {"pattern": ["단색"]}, "grade": [], "mat": []}
    before = deepcopy(entry)
    apply_manual_tags(entry, load_manual_tags(tmp_path / "없는.csv", None))
    assert entry == before


def test_manual_tags_applies_last_action_by_product_and_axis(tmp_path):
    path = tmp_path / "manual_tags.csv"
    tagger = SimpleNamespace(vocab={"sleeve_length": {"반팔": [], "롱슬리브": []}}, color_rules=[])
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["브랜드", "상품번호", "축", "값", "동작", "왜"])
        writer.writerows([
            ("shop", "12", "sleeve_length", "반팔", "더하기", ""),
            ("shop", "12", "sleeve_length", "반팔", "빼기", ""),
            ("shop", "12", "sleeve_length", "롱슬리브", "더하기", ""),
            ("shop", "12", "pattern", "카모", "빼기", ""),
            ("shop", "12", "grade", '{"k":"원피","of":"가죽","v":"소"}', "더하기", ""),
            ("shop", "12", "grade", '{"k":"원피","of":"가죽","v":"양"}', "빼기", ""),
            ("shop", "12", "grade", '{"k":[],"of":"가죽","v":"양"}', "더하기", ""),
            ("shop", "12", "sleeve_length", "없는 값", "더하기", ""),
            ("shop", "12", "없는 축", "원피", "더하기", ""),
            ("sibling", "12", "sleeve_length", "반팔", "빼기", ""),
        ])

    fixes = load_manual_tags(path, tagger)
    entry = {"tags": {"sleeve_length": ["반팔"], "pattern": ["카모"]},
             "grade": [{"k": "원피", "of": "가죽", "v": "양", "raw": "양가죽"}], "mat": []}
    apply_manual_tags(entry, fixes["shop", "12"])
    apply_manual_tags(entry, fixes["shop", "12"])
    assert entry == {"tags": {"sleeve_length": ["롱슬리브"]},
                     "grade": [{"k": "원피", "of": "가죽", "v": "소"}], "mat": []}
    other = {"tags": {"sleeve_length": ["반팔"], "pattern": ["카모"]}, "grade": []}
    apply_manual_tags(other, fixes["sibling", "12"])
    assert other == {"tags": {"pattern": ["카모"]}, "grade": []}


def test_photo_fill_preserves_manual_values_during_replacement():
    from photo_fill import apply_photo_tags

    tags = {
        "u": {"tags": {"design_element": ["플리츠"], "neckline": ["카라", "브이넥"]},
              "photo_tags": {"design_element": ["플리츠"]}, "text_sources": ["desc", "photo"]},
        "v": {"tags": {}, "text_sources": ["desc"]},
        "w": {"tags": {}},
    }
    pred = {
        "u": {"detail": [["construction", "리본", 0.9]], "neckline": ["후드", 0.9]},
        "v": {"detail": [["design_element", "플리츠", 0.9], ["construction", "리본", 0.9]],
              "neckline": ["카라", 0.9]},
        "w": {"detail": [["design_element", "플리츠", 0.9]], "neckline": ["카라", 0.9]},
    }
    manual = {
        "u": {("design_element", "플리츠"): "더하기", ("neckline", "카라"): "더하기"},
        "v": {("design_element", "플리츠"): "빼기", ("neckline", "카라"): "빼기"},
    }
    apply_photo_tags(tags, pred, manual)
    before = deepcopy(tags)
    apply_photo_tags(tags, pred, manual)
    assert tags == before
    assert tags["u"] == {
        "tags": {"design_element": ["플리츠"], "neckline": ["카라"], "construction": ["리본"]},
        "photo_tags": {"construction": ["리본"]}, "text_sources": ["desc"],
    }
    assert tags["v"] == {"tags": {"construction": ["리본"]},
                         "photo_tags": {"construction": ["리본"]}, "text_sources": ["desc"]}
    assert tags["w"]["tags"] == {"design_element": ["플리츠"], "neckline": ["카라"]}


def test_blank_fill_checks_manual_actions_with_folded_product_number(tmp_path, monkeypatch):
    import json

    import llm_fill
    from tag_items import AXES

    vocab = {axis: {} for axis in AXES}
    vocab["neckline"] = {"카라": []}
    (tmp_path / "vocab_aliases.json").write_text(json.dumps(vocab), encoding="utf-8")
    (tmp_path / "products_full.csv").write_text(
        "brand_slug,product_no,source_url\nshop,2,u\nshop,3,v\nshop,4,w\n", encoding="utf-8")
    (tmp_path / "fold_members.json").write_text(json.dumps({
        "u": [{"brand_slug": "shop", "product_no": "1", "survivor_no": "2", "source_url": "old"}],
    }), encoding="utf-8")
    (tmp_path / "manual_tags.csv").write_text(
        "브랜드,상품번호,축,값,동작\nshop,1,neckline,카라,빼기\n"
        "shop,1,sleeve_length,반팔,빼기\nshop,3,neckline,카라,더하기\n", encoding="utf-8")
    path = tmp_path / "product_tags_full.json"
    path.write_text(json.dumps({
        "u": {"tags": {}}, "v": {"tags": {"neckline": ["카라"]}}, "w": {"tags": {}},
    }), encoding="utf-8")
    output = {"neckline": ["카라", "후드"], "sleeve_length": "반팔",
              "conf": {"neckline": "high", "sleeve_length": "high"}}
    monkeypatch.setattr(llm_fill, "DATA", tmp_path)
    monkeypatch.setattr(llm_fill, "rows", lambda kind:
                        ({"u": url, "out": output} for url in ("u", "v", "w")) if kind == "shape" else ())
    llm_fill.main()
    tags = json.loads(path.read_text(encoding="utf-8"))
    assert tags["u"]["tags"] == {"neckline": ["후드"]}
    assert tags["v"]["tags"] == {"neckline": ["카라"], "sleeve_length": ["반팔"]}
    assert tags["w"]["tags"] == {"neckline": ["카라", "후드"], "sleeve_length": ["반팔"]}
