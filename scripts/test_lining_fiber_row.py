from wear_feel import feel_of


def test_lining_fiber_row_without_percentage():
    assert feel_of("겉감 : Cowhide\n안감 Polyester\n색상 Black") == {"안감": "있음"}
    assert feel_of("FABRIC\n- LINING : POLYESTER\nSIZE") == {"안감": "있음"}
    assert feel_of("안감 : 폴리에스터") == {"안감": "있음"}


def test_lining_fiber_row_ignores_pockets_choices_and_explicit_absence():
    assert feel_of("주머니 안감 : Polyester") == {}
    assert feel_of("포켓 / 안감 : Polyester") == {}
    assert feel_of("안감 : Polyester / Nylon") == {}
    assert feel_of("안감 : 없음\nLining : Polyester") == {"안감": "없음"}
