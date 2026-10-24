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
