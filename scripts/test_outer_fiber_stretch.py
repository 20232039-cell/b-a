"""겉감 신축성 제안의 범위와 기존 태그 보존을 확인한다."""
from copy import deepcopy

import pytest

import tag_items as tags


def product(*, name="라운드 티셔츠", category="Tops", subtype="반팔", part="겉감", amount=5):
    row = {"name": name, "category": category, "subtype": subtype}
    entry = {
        "tags": {"function": ["경량"]},
        "mat": [{"p": part, "v": [["코튼", 100 - amount], ["스판덱스", amount]]}],
    }
    return row, entry


def test_outer_fiber_stretch_default_off():
    row, entry = product()
    original = deepcopy(entry)
    assert tags.ENABLE_OUTER_FIBER_STRETCH_TAG is False
    tags.apply_outer_fiber_stretch_tag(row, entry, "")
    assert entry == original


@pytest.mark.parametrize("part,amount", [("", 5), ("겉감", 5), ("몸판", 6), ("겉감 1", 5.5)])
def test_proposal_adds_only_stretch(monkeypatch, part, amount):
    monkeypatch.setattr(tags, "ENABLE_OUTER_FIBER_STRETCH_TAG", True)
    row, entry = product(part=part, amount=amount)
    expected = deepcopy(entry)
    expected["tags"]["function"].append("신축성")
    tags.apply_outer_fiber_stretch_tag(row, entry, "")
    tags.apply_outer_fiber_stretch_tag(row, entry, "")
    assert entry == expected


@pytest.mark.parametrize("args", [
    {"part": "안감"}, {"part": "배색"}, {"part": "시보리"},
    {"part": "겉감 2"}, {"amount": 4}, {"amount": 7}, {"amount": 10},
    {"name": "인조가죽 티셔츠"}, {"name": "코팅 면 티셔츠"}, {"name": "본딩 티셔츠"},
    {"name": "패딩 탑"}, {"category": "Outerwear"}, {"category": "Knitwear"},
    {"subtype": "블라우스"}, {"subtype": "탑"}, {"subtype": "링거티"},
])
def test_proposal_rejects_out_of_scope_parts_and_clothes(monkeypatch, args):
    monkeypatch.setattr(tags, "ENABLE_OUTER_FIBER_STRETCH_TAG", True)
    row, entry = product(**args)
    original = deepcopy(entry)
    tags.apply_outer_fiber_stretch_tag(row, entry, "")
    assert entry == original


@pytest.mark.parametrize("body", [
    "신축성 : 없음 / 안감 있음", "신축성이 전혀 없는 원단", "Stretch: none",
    "신축성 ● 없음 ○ 약간 ○ 있음", "겉감은 본딩 원단을 사용했어요.",
])
def test_proposal_rejects_conflicting_text(monkeypatch, body):
    monkeypatch.setattr(tags, "ENABLE_OUTER_FIBER_STRETCH_TAG", True)
    row, entry = product()
    original = deepcopy(entry)
    tags.apply_outer_fiber_stretch_tag(row, entry, body)
    assert entry == original


@pytest.mark.parametrize("state", ["시보리", "다른 색상의 조성", "미확인 조성", "깨진 비율", "착용감", "수기 제외", "코팅 수지"])
def test_proposal_rejects_ambiguous_material_or_existing_decision(monkeypatch, state):
    monkeypatch.setattr(tags, "ENABLE_OUTER_FIBER_STRETCH_TAG", True)
    row, entry = product()
    if state == "시보리":
        entry["mat"].append({"p": "시보리", "v": [["코튼", 94], ["스판덱스", 6]]})
    elif state == "다른 색상의 조성":
        entry["mat_fold_source_url"] = "이전 주소"
    elif state == "미확인 조성":
        entry["mat"][0]["v"] = [["코튼", 70], ["스판덱스", 5]]
    elif state == "깨진 비율":
        entry["mat_raw"] = "면 95% 스판 596"
    elif state == "착용감":
        entry["feel"] = {"신축성": "없음"}
    elif state == "코팅 수지":
        entry["mat"][0]["v"] = [["코튼", 95], ["폴리우레탄", 5]]
    original = deepcopy(entry)
    tags.apply_outer_fiber_stretch_tag(row, entry, "", blocked=state == "수기 제외")
    assert entry == original
