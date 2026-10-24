"""상품 이름 → 품목 회귀 검사."""
import unittest

import crawl_cafe24 as C


class CapeNameTest(unittest.TestCase):
    def test_cape_only_when_head_word(self):
        cases = {
            "CUT-OUT KNIT CAPE": "케이프/판초",
            "AE packable poncho": "케이프/판초",
            "Cape Alpaca Coat": "코트",
            "Cape-effect knitted dress": "원피스",
            "Flare Knit Skirt & Cape": "스커트",
            "Volume note two-piece": "투피스",
        }
        for name, want in cases.items():
            with self.subTest(name=name):
                self.assertEqual(C.garment_head(name), want)

    def test_scarf_cape_stays_accessory(self):
        for name in ("3 Way Button Hole Cape Stole", "루넬 니트 숄 케이프", "Double-faced wool-blend muffler poncho"):
            with self.subTest(name=name):
                self.assertEqual(C.classify_category(name, []), "accessories")
                self.assertEqual(C.match_acc(name), "스카프")


class IncludedItemsTest(unittest.TestCase):
    def test_included_belt(self):
        cases = {
            "Raglan-sleeve Jacket(벨트 제공)/ Ivory(3color)": ("outer", "재킷"),
            "Square-Neck Layered Dress(벨트 제공) / Black": ("dress", "원피스"),
            "Signature Square-Neck Top(벨트 제공) / Gray": ("tops", "탑"),
        }
        for name, (category, item) in cases.items():
            with self.subTest(name=name):
                self.assertEqual(C.classify_category(name, []), category)
                self.assertEqual(C.garment_head(name), item)
        self.assertEqual(C.match_acc("WIDE LEATHER BELT"), "벨트")

    def test_named_set_has_two_distinct_components(self):
        for name in (
            "[SET] 더블 스트랩 슬리브리스 탑+와이드 스트레이트핏 팬츠 (Butter)",
            "[2차] [SET] LILAC Tweed Trimmed Jacket & Sleeveless Mini Dress / Ivory(3color)",
            "[SET] Shirring Sleeveless Blouse & Long Skirt",
        ):
            with self.subTest(name=name):
                self.assertEqual(C.classify_category(name, []), "dress")
                self.assertEqual(C.garment_head(name), "투피스")

    def test_other_set_markers_are_preserved(self):
        cases = {
            "[SET] Essential V Neck Knit & Shawl-Blue": "니트",
            "[SET] Shimmery knit skirt (deep gray)+Shimmery knit skirt (deep gray)": "스커트",
            "STRIPE SET-UP JACKET (BLACK)": "재킷",
            "Knit with a mini skirt": "니트",
        }
        for name, item in cases.items():
            with self.subTest(name=name):
                self.assertEqual(C.garment_head(name), item)

    def test_skirt_set_keeps_gender_evidence(self):
        name = "[SET] Shimmery strap knit (ivory)+Shimmery knit skirt (ivory)"
        self.assertEqual(C.classify_gender([], "UNISEX", name, "투피스"), "WOMENSWEAR")
        self.assertEqual(C.classify_gender(["UNISEX"], "UNISEX", name, "투피스"), "UNISEX")
        pants_set = "[SET] 와이드 스트레이트핏 팬츠 + 라운드넥 탑"
        self.assertEqual(C.classify_gender([], "UNISEX", pants_set, "투피스"), "UNISEX")

    def test_round_cardigan_knit(self):
        name = "(우먼)파인 메리노 울 100 라운드 가디건 니트 차콜"
        self.assertEqual(C.garment_head(name), "가디건")
        self.assertEqual(C.garment_head("캐시미어 레이어드 풀오버 가디건 니트"), "니트")


def test_explicit_card_wallet_keeps_the_accessory_head():
    assert C.match_acc("PILLOW CARD WALLET (MUSTARD YELLOW)") == "카드지갑"
    assert C.match_acc("코크 카드 월렛 W76324010") == "카드지갑"
    assert C.match_acc("HOBO BAG & CARD WALLET SET_BLACK") == "지갑"
    assert C.match_acc("COIN WALLET") == "지갑"


if __name__ == "__main__":
    unittest.main()
