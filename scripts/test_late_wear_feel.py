import wear_feel


def test_broken_option_tail_is_not_a_single_sheerness_value():
    assert "비침" not in wear_feel.feel_of("적당한편 oro 없음 조금있음 비침있음 부드러움 적당한편")
    assert wear_feel.feel_of("신축성 없음 / 비침있음")["비침"] == "있음"


def test_sheer_trim_shell_and_rating_are_not_whole_garment_evidence():
    for phrase in (
        "밑단 비침 있는 레이스 디테일 포인트",
        "작성자 이정 평점 안감이 있어 비치지 않고 맥시한 기장이라 멋스럽네요",
        "작성자 이정\n 평점\n 안감이 있어 비치지 않고 맥... 안감이 있어 비치지 않고 맥시한 기장이라 멋스럽네요",
        "은은한 비침이 있는 시스루 겉감은 시원하며, 안쪽에는 면 소재 하프 안감을 더했습니다.",
        "안감 있음 / 비침 약간(크림) / 신축성 없음",
    ):
        assert "비침" not in wear_feel.feel_of(phrase)


def test_fiber_notice_review_weight_and_subtle_gloss():
    assert "신축성" not in wear_feel.feel_of(
        "나일론은 경량 직물로 탄성이 좋은 소재입니다. 탄성이 좋고 건조가 빠르며 관리가 쉽습니다.")
    assert "무게" not in wear_feel.feel_of(
        "작성자 이정 평점 전부 구매했는데 총장도 잘맞구요! 좀 무게가 있지만 겨울에 쓸 수 있어요.")
    assert wear_feel.feel_of("비스코스 특유의 은은하고 고급스러운 광택감입니다.")["광택"] == "약간"


def test_sheer_warning_for_dark_underwear_does_not_override_the_table():
    text = (
        "비침 : 없음\n두께감 : 기본\n"
        "화이트 컬러의 경우 진한 색상 이너를 입으면\n"
        "약간 비침이 있습니다. 누드톤의 이너를 권장드립니다."
    )
    assert wear_feel.feel_of(text)["비침"] == "없음"
    assert wear_feel.feel_of("원단은 약간의 비침이 있습니다.")["비침"] == "약간"
    conditional = (
        "비침 : 약간있음 (밝은 컬러)\n두께감 : 기본\n"
        "밝은 컬러의 경우 진한 색상 이너를 입으면\n약간 비침이 있습니다."
    )
    assert "비침" not in wear_feel.feel_of(conditional)


def test_stretch_of_lining_does_not_override_the_shell():
    assert wear_feel.feel_of(
        "신축성 : 없음 / 안감 : 있음\n신축성이 있는 안감으로 편안한 착용감"
    )["신축성"] == "없음"
    assert "신축성" not in wear_feel.feel_of("신축성이 뛰어난 매끄러운 스판 혼방\n안감")
    assert wear_feel.feel_of("신축성이 좋은 코튼 혼방 소재입니다.")["신축성"] == "좋음"
    assert wear_feel.feel_of("신축성이 좋고 안감도 부드러워요.")["신축성"] == "좋음"
