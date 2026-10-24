import json

import tag_items
from wear_feel import feel_of, inner_shorts_only_lining, partial_only_lining


def test_lining_from_inner_shorts_only():
    assert inner_shorts_only_lining(["속바지 안감\n밑단 52.5 / 안감(바지) O"], skirt=True)
    assert inner_shorts_only_lining(["안감 속바지 디자인\n밑단 59 / 안감 O"], skirt=True)
    assert inner_shorts_only_lining(["Composition\nLining (inner shorts): polyester 100%"])


def test_keeps_explicit_garment_lining():
    assert not inner_shorts_only_lining(["밑단 40 / 안감(바지) O"])
    assert not inner_shorts_only_lining(["밑단 40 / 안감 O"], skirt=True)
    assert not inner_shorts_only_lining(["속바지 안감", "몸판 안감은 면 100%"], skirt=True)
    assert not inner_shorts_only_lining(["Inner shorts lining: nylon", "Shell lining: cotton"])


def test_white_underwear_advice_does_not_cancel_nonwhite_sheerness_row():
    row = "비침 : 없음 (화이트의 경우 밝은 컬러의 속옷 착용을 권합니다)"
    text = row + "\n전체 안감 라이닝으로 밝은 컬러도 비침 염려 없이 안심하고 즐길 수 있습니다."
    assert feel_of(text, color="카키").get("비침") == "없음"
    assert "비침" not in feel_of(text, color="화이트")
    assert "비침" not in feel_of(row, color="카키")


def test_folded_lining_checks_that_the_same_images_are_attached(tmp_path, monkeypatch):
    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    (tmp_path / "ocr").mkdir()
    (tmp_path / "ocr" / "store.jsonl").write_text(json.dumps({
        "product_no": 1, "images": [{"url": "detail-a", "chars": 89}],
        "ocr_text": "LINING (안감) - VISCOSE RAYON 48% POLYESTER 52%",
    }), encoding="utf-8")
    crawl = tmp_path / "store.jsonl"
    rows = [{"source_url": "current", "product_no": 2}]
    members = {"current": [{"source_url": "former", "product_no": "1"}]}
    restored = {"current": "former"}
    mats = {"current": [{"p": "안감", "v": [["레이온", 48], ["폴리에스터", 52]]}]}
    raw = {"current": "WOOL 60% POLYESTER 40% LINING (안감) - VISCOSE RAYON 48% POLYESTER 52%"}
    crawl.write_text(json.dumps({"product_no": 2, "detail_images": ["detail-a"]}), encoding="utf-8")
    assert tag_items.folded_bilingual_lining("store", rows, members, restored, mats, raw) == {"current"}
    crawl.write_text(json.dumps({"product_no": 2, "detail_images": ["detail-b"]}), encoding="utf-8")
    assert not tag_items.folded_bilingual_lining("store", rows, members, restored, mats, raw)


def test_partial_lining_keeps_the_body_when_it_is_listed_separately():
    assert not partial_only_lining(["속바지 안감", "비침을 최소화하는 스커트 안감과 쇼츠 이중 안감"], skirt=True)
    assert not partial_only_lining(["Lining_1 : 100% Cotton - Lining_2 : 50% Polyester, 50% Bemberg", "소매 안감"])
    assert not partial_only_lining(["LINING1: POLYESTER 100% / SLEEVE LINING: COTTON 100%"])
    assert not partial_only_lining(["소매 안감 : 폴리에스터 57% / 몸판/주머니 안감 : 면 100%"])
    assert not partial_only_lining(["주머니 안감은 플리스", "안 감 :폴리에스터 100%"])
    assert not partial_only_lining(["브라 패드 안감과 속치마 형태의 안감."], skirt=True)
    assert not partial_only_lining(["포켓 안감과 전체 퀼팅 안감"])
    assert not partial_only_lining(["주머니 안감", "코튼 나일론 혼방의 안감을 배치하였습니다."])


def test_partial_lining_uses_the_stated_scope():
    assert partial_only_lining(["속바지 형태의 안감으로 부담없는 착용감", "안감 : 있음"], skirt=True)
    assert partial_only_lining(["Composition\nLining(속바지 위쪽) : Polyester 100%"], skirt=True)
    assert partial_only_lining(["속바지형 안감을 더해 활동성을 고려했습니다"], skirt=True)
    assert partial_only_lining(["Side Pocket\nBuilt-In Shorts Lining"], skirt=True)
    assert partial_only_lining(["허리 전체 밴딩 • 따로 속치마 • 혼용률: 안감: 폴리에스터 100%"], skirt=True)
    assert partial_only_lining(["SHELL : COTTON 100% / POCKET LINING : POLYESTER 100%"])
    assert partial_only_lining(["배색2 (소매 안감): 면 100"])
    assert partial_only_lining(["브라 패드 안감"])
    assert partial_only_lining(["보이 쇼츠 바텀 -탑 내부 안감 작업 -탑 캡 내장 포켓"], pants=True)
    assert partial_only_lining(["메쉬 포켓 안감 / 메쉬소재의 안감으로 부드러운 착용감"], pants=True)
    assert not partial_only_lining(["탑 내부 안감 작업", "바텀 안감: 폴리에스터 100%"], pants=True)
    assert partial_only_lining(["몸판 안감을 생략하고 소매에는 안감을 적용", "Lining: Cotton 100%"])


def test_additional_named_part_lining_leaves_the_wear_feel_blank():
    for text in (
        "겉감 : 면 100% / 후드 안감 : 폴리에스터 100%",
        "SHELL: COTTON 100% / COLLAR LINING: POLYESTER 100%",
        "안감(요크) : 폴리에스터 100%",
        "허리단 안감: 면 100%",
        "KNEE LINING: POLYESTER 100%",
        "밑단 안감: 면 100%",
        "포켓감 : 면 100%",
        "LINING (BRA CUP) : POLYESTER 100%",
        "Pocket bag : Cotton 100%",
    ):
        assert partial_only_lining([text])
    assert partial_only_lining(["Mesh brief liner"], pants=True)
    assert partial_only_lining(["내부 스판메쉬 브리프 적용"], pants=True)
    assert not partial_only_lining(["Mesh brief liner"])
    assert partial_only_lining(["탈부착 속치마"], skirt=True)


def test_additional_named_part_lining_keeps_independent_lining():
    for text in (
        "겉감 : 면 100% / 안감 : 폴리에스터 100%",
        "안감 있음",
        "안감 ○",
        "몸판과 후드 안감 : 폴리에스터 100%",
        "안감, 주머니감 : 면 100%",
        "안감 (몸판/소매) : 폴리에스터 100%",
        "허리 밴드에 안감이 고정되어 있어 비침이 적습니다.",
        "반안감으로 마감",
        "Half-lined in cotton",
        "내부 퀼팅",
        "스커트 안감을 덧대었습니다",
    ):
        assert not partial_only_lining(["후드 안감 : 면 100%", text])


def test_partial_feel_row_is_limited_to_the_part_described_for_coverage():
    shorts = "속바지가 내장되어 있어 비침 없이 착용할 수 있습니다."
    cups = "얇은 원단을 내부에 덧대어 캡 비침 보완"
    row = "안감 : 부분있음 / 비침 : 없음"
    assert partial_only_lining([shorts, row], pants=True)
    assert partial_only_lining([cups, row])
    assert not partial_only_lining([shorts, row])
    assert not partial_only_lining(["속바지 내장", row], pants=True)
    assert not partial_only_lining([shorts, "안감 : 있음"], pants=True)
    assert not partial_only_lining([cups, row, "안감 : 레이온 100%"])
