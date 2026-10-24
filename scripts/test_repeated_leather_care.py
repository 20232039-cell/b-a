from tag_items import Tagger, repeated_leather_care


CARE = "0.3 MOUTON %! SPLIT 전용 브러시로 정리한 후 통풍이 잘 되는 곳에 보관해 주세요."
VARYING_CARE = "1.5 MOUTON %! SPLIT  전용 브러시로 정리한 후 통풍이 잘 되는 곳에 보관해 주세요."


def products(total, repeated):
    return [
        ({"category": "Outerwear", "product_no": str(i)},
         (CARE if i % 2 else VARYING_CARE) if i < repeated else "상품 설명")
        for i in range(total)
    ]


def test_leather_care_counts_distinct_garments_and_normalizes_numbers():
    assert not repeated_leather_care(products(74, 14))
    assert not repeated_leather_care(products(76, 15))
    rows = products(75, 15)
    assert len(repeated_leather_care(rows)) == 1
    assert not repeated_leather_care(products(75, 14) + rows[:1] * 30)
    assert not repeated_leather_care(products(75, 0) + [
        ({"category": "Bags", "product_no": str(i)}, CARE) for i in range(90)
    ])


def test_leather_care_only_removes_unsupported_shearling():
    tagger = Tagger.__new__(Tagger)
    tagger.text_blocklist = []
    care = repeated_leather_care(products(60, 15))
    tags = {"material": ["시어링", "소가죽"], "function": ["보온성"]}
    tagger.remove_care_shearling(tags, "송아지 가죽 재킷", CARE, care, [])
    assert tags == {"material": ["소가죽"], "function": ["보온성"]}
    for name, body, mat in (
        ("Shearling Jacket", CARE, []),
        ("카프스킨 재킷", CARE + "\n목칼라에 무톤소재", []),
        ("카프스킨 재킷", CARE, [{"p": "카라", "v": [["시어링", 100]]}]),
        ("카프스킨 재킷", "MOUTON 통풍이 잘 되는 곳에 보관하세요", []),
        ("카프스킨 재킷", "MOUTON / SPLIT 재킷", []),
    ):
        tags = {"material": ["시어링"]}
        tagger.remove_care_shearling(tags, name, body, care, mat)
        assert tags == {"material": ["시어링"]}
