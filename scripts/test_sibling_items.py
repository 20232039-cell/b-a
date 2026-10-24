"""수동 고침(manual_items)을 색 형제에게 퍼뜨리는 규칙의 회귀 검사. data/에는 쓰지 않는다(임시 폴더만)."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import crawl_cafe24 as crawl
import sibling_items as sib


def M(**rows):
    """{"101": ("bags", "토트백")} → manual_items 사전(브랜드 b)."""
    return {("b", no): {"분류": c, "품목": i} for no, (c, i) in rows.items()}


class SiblingKeyTest(unittest.TestCase):
    def test_color_tail_and_prefix_are_dropped(self):
        key = sib.sibling_key("Raptor Cargo Pants (Khaki Beige)")
        self.assertEqual(key, "raptor cargo pants")
        for name in ["Raptor Cargo Pants (Black)", "[리퍼브] Raptor Cargo Pants (Black)", "RAPTOR CARGO PANTS - NAVY",
                     "(예약)[2차] Raptor Cargo Pants_Grey", "raptor-cargo pants / black"]:
            with self.subTest(name=name):
                self.assertEqual(sib.sibling_key(name), key)

    def test_different_garments_keep_different_keys(self):
        self.assertNotEqual(sib.sibling_key("Raptor Cargo Pants (Black)"), sib.sibling_key("Raptor Cargo Shorts (Black)"))
        self.assertNotEqual(sib.sibling_key("울 셋업 자켓 블랙"), sib.sibling_key("울 셋업 팬츠 블랙"))

    def test_name_piece_in_tail_is_not_a_key(self):
        # saintpain — 「SP_」 뒤가 통째로 색 꼬리로 떨어져 머플러 · 패딩 · 후드집업이 한 열쇠(sp)가 됐다
        self.assertEqual(sib.sibling_key("SP_TARTAN_CHECK_MUFFLER BLACK"), "")
        self.assertEqual(sib.sibling_key("SP_LETTERING_QUILTING_PUFFER_JACKET BLACK"), "")
        # 꼬리 끝의 품번은 이름 토막이 아니다
        self.assertEqual(sib.sibling_key("WIDE SLACKS_BLACK_UDPA6B230BK"), sib.sibling_key("WIDE SLACKS_GREY_UDPA6B230GR"))
        self.assertTrue(sib.sibling_key("WIDE SLACKS_BLACK_UDPA6B230BK"))

    def test_too_short_key_is_not_a_key(self):
        self.assertEqual(sib.sibling_key("Tee"), "")
        self.assertEqual(sib.sibling_key("TIE_NAVY"), "")
        self.assertTrue(sib.sibling_key("삭 보 블랙"))        # 두 낱말이면 짧아도 묶는다(lememe 가방)

    def test_denim_edition_is_kept_apart(self):
        # eastlogue 「M-35 PANTS / BLACK DENIM」은 소재가 다른 판 — 「/ OLIVE」의 팬츠 고침을 받으면 안 된다
        self.assertNotEqual(sib.sibling_key("M-35 PANTS / BLACK DENIM"), sib.sibling_key("M-35 PANTS / OLIVE"))
        self.assertEqual(sib.sibling_key("M-35 PANTS / BLACK DENIM"), sib.sibling_key("M-35 PANTS / INDIGO"))


class SpreadTest(unittest.TestCase):
    P = [("101", "Offset Big Bag (Black)", 98000), ("102", "Offset Big Bag (Brown)", 98000),
         ("103", "[리퍼브] Offset Big Bag (Ivory)", 98000)]

    def test_spreads_to_siblings_and_keeps_source(self):
        manual = M(**{"101": ("bags", "토트백")})
        extra, rows, conflicts = sib.spread("b", self.P, manual)
        self.assertEqual(extra, {("b", "102"): {"분류": "bags", "품목": "토트백", "from": ["101"]},
                                 ("b", "103"): {"분류": "bags", "품목": "토트백", "from": ["101"]}})
        self.assertEqual([(r["상품번호"], r["준_상품번호"], r["분류"], r["품목"]) for r in rows],
                         [("102", "101", "bags", "토트백"), ("103", "101", "bags", "토트백")])
        self.assertIn("형제 전파 ← b 101", rows[0]["왜"])
        self.assertEqual(conflicts, [])
        self.assertEqual(manual, M(**{"101": ("bags", "토트백")}))       # 원본 사전은 안 바뀐다

    def test_explicit_gender_keeps_spread_inside_same_prefix(self):
        products = [("1", "(WOMEN) Hearty Shirt (Black)", 98000),
                    ("2", "[예약] (w) Hearty Shirt (Navy)", 98000),
                    ("3", "(MEN) Hearty Shirt (Blue)", 98000),
                    ("4", "Hearty Shirt (Ivory)", 98000)]
        extra, _, _ = sib.spread("b", products, M(**{"1": ("tops", "셔츠")}))
        self.assertEqual(set(extra), {("b", "2")})

    def test_direct_line_always_wins(self):
        # 102 에 직접 적힌 줄이 있으면 — 칸이 비어 있어도 — 형제 값을 받지 않는다
        manual = M(**{"101": ("bags", "토트백"), "102": ("bags", "")})
        extra, rows, _ = sib.spread("b", self.P, manual)
        self.assertEqual(set(extra), {("b", "103")})
        self.assertEqual(extra[("b", "103")]["품목"], "토트백")
        self.assertEqual(extra[("b", "103")]["from"], ["101", "102"])

    def test_item_conflict_spreads_category_only_and_is_listed(self):
        manual = M(**{"101": ("bags", "토트백"), "102": ("bags", "미니백")})
        extra, rows, conflicts = sib.spread("b", self.P, manual)
        self.assertEqual(extra, {("b", "103"): {"분류": "bags", "품목": "", "from": ["101", "102"]}})
        self.assertEqual(len(conflicts), 1)
        self.assertEqual((conflicts[0]["갈린_칸"], conflicts[0]["막힌_상품번호"], conflicts[0]["퍼뜨린_분류"]), ("품목", "103", "bags"))
        self.assertIn("101=bags/토트백", conflicts[0]["수동_줄"])
        self.assertIn("분류만", rows[0]["왜"])

    def test_conflict_inside_one_big_item_is_marked(self):
        # 「티셔츠 · 반팔」은 품목 계층의 같은 큰 품목 — 갈림은 갈림이라 퍼뜨리지 않되 목록에 표시한다
        _, _, conflicts = sib.spread("b", self.P, M(**{"101": ("tops", "티셔츠"), "102": ("tops", "반팔")}))
        self.assertEqual((conflicts[0]["갈린_칸"], conflicts[0]["큰_품목"]), ("품목", "티셔츠"))
        _, _, conflicts = sib.spread("b", self.P, M(**{"101": ("bags", "토트백"), "102": ("bags", "미니백")}))
        self.assertEqual(conflicts[0]["큰_품목"], "")
        _, _, conflicts = sib.spread("b", self.P, M(**{"101": ("", "셔츠"), "102": ("", "자켓")}))
        self.assertEqual(conflicts[0]["큰_품목"], "")

    def test_category_conflict_spreads_nothing(self):
        manual = M(**{"101": ("bags", "토트백"), "102": ("accessories", "토트백")})
        extra, rows, conflicts = sib.spread("b", self.P, manual)
        self.assertEqual((extra, rows), ({}, []))
        self.assertEqual((conflicts[0]["갈린_칸"], conflicts[0]["막힌_상품번호"], conflicts[0]["퍼뜨린_분류"]), ("분류", "103", ""))

    def test_conflict_is_listed_even_without_takers(self):
        manual = M(**{"101": ("bags", "토트백"), "102": ("bags", "미니백"), "103": ("bags", "토트백")})
        extra, _, conflicts = sib.spread("b", self.P, manual)
        self.assertEqual(extra, {})
        self.assertEqual(len(conflicts), 1)

    def test_renamed_item_is_not_a_conflict(self):
        manual = M(**{"101": ("outer", "재킷"), "102": ("outer", "자켓")})
        extra, _, conflicts = sib.spread("b", self.P, manual, {"재킷": "자켓"})
        self.assertEqual(conflicts, [])
        self.assertEqual(extra[("b", "103")]["품목"], "자켓")

    def test_price_must_match_and_be_known(self):
        prods = [("101", "Offset Big Bag (Black)", 98000), ("102", "Offset Big Bag (Brown)", 128000),
                 ("103", "Offset Big Bag (Ivory)", 0), ("104", "Offset Big Bag (Red)", "98000")]
        extra, _, _ = sib.spread("b", prods, M(**{"101": ("bags", "토트백")}))
        self.assertEqual(set(extra), {("b", "104")})

    def test_other_names_and_other_brands_are_untouched(self):
        prods = self.P + [("201", "Offset Small Bag (Black)", 98000)]
        extra, _, _ = sib.spread("b", prods, {("other", "101"): {"분류": "bags", "품목": "토트백"}})
        self.assertEqual(extra, {})
        extra, _, _ = sib.spread("b", prods, M(**{"101": ("bags", "토트백")}))
        self.assertNotIn(("b", "201"), extra)

    def test_blank_fields_are_no_opinion(self):
        manual = M(**{"101": ("", "카고팬츠"), "102": ("bottoms", "")})
        extra, _, conflicts = sib.spread("b", self.P, manual)
        self.assertEqual(conflicts, [])
        self.assertEqual(extra[("b", "103")], {"분류": "bottoms", "품목": "카고팬츠", "from": ["101", "102"]})


class BuildCsvSpreadTest(unittest.TestCase):
    """build_csv 끝까지 — 퍼뜨린 값이 수동 줄과 같은 길을 타고, 곁 파일이 남는다."""

    def build(self, tmp, manual_text, spread="1"):
        root = Path(tmp)
        (root / "crawl").mkdir()
        recs = []
        for no, name, price in [(1, "Hearty X 1 (Black)", 58000), (2, "Hearty X 1 (Brown)", 58000),
                                (3, "[리퍼브] Hearty X 1 (Ivory)", 58000), (4, "Hearty X 1 (Red)", 68000),
                                (5, "Wide Cotton Pants (Black)", 98000), (6, "Wide Cotton Pants (Beige)", 98000),
                                (7, "Wide Cotton Pants (Navy)", 98000)]:
            recs.append({"product_no": no, "name": name, "price": price, "options": ["FREE"],
                         "image_url": f"https://b.example.com/img/{no}.jpg",
                         "source_url": f"https://b.example.com/product/x/{no}/",
                         "category_names": ["NEW"], "description": "", "gallery": []})
        (root / "crawl" / "b.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs), encoding="utf-8")
        (root / "brands_seed.csv").write_text("slug,gender,official_url\nb,U,https://b.example.com\n", encoding="utf-8")
        (root / "manual_items.csv").write_text("브랜드,상품번호,분류,품목,왜\n" + manual_text, encoding="utf-8-sig")
        out = root / "products_full.csv"
        with patch.object(crawl, "DATA", root), patch.object(crawl, "CRAWL_DIR", root / "crawl"), \
                patch.object(crawl, "BRANDS_CSV", root / "brands_seed.csv"), patch.object(crawl, "OUT_CSV", out), \
                patch.dict("os.environ", {"MANUAL_ITEMS_SPREAD": spread}), \
                patch.object(crawl, "_PREV_SZ", {}), \
                patch.object(crawl, "_PREV_TAGS", {}), patch("builtins.print"):     # 지난 판 캐시가 다른 검사로 새지 않게
            self.assertTrue(str(crawl.OUT_CSV).startswith(tmp))      # 진짜 data/ 에 쓰지 않는다
            crawl.build_csv({"b": "UNISEX"})
        def read(p):
            with p.open(encoding="utf-8-sig") as f:
                return list(csv.DictReader(f))

        def side(name):
            return read(root / name) if (root / name).exists() else None
        rows = {r["product_no"]: r for r in read(out)}
        return rows, side("manual_items_spread.csv"), side("manual_items_conflicts.csv")

    def test_spread_reaches_siblings_through_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, spread, conflicts = self.build(tmp, "b,1,bags,카드지갑,사람 확인\nb,5,bottoms,카고팬츠,사람\nb,6,bottoms,슬랙스,사람\n")
        got = {no: (r["category_code"], r["subtype"]) for no, r in rows.items()}
        self.assertEqual(got["1"], ("bags", "카드지갑"))
        self.assertEqual(got["2"], ("bags", "카드지갑"))          # 색 형제
        self.assertEqual(got["3"], ("bags", "카드지갑"))          # 머리말 달린 형제
        self.assertNotEqual(got["4"], ("bags", "카드지갑"))       # 정가가 다르면 안 받는다
        self.assertEqual(rows["2"]["category"], rows["1"]["category"])
        self.assertEqual(rows["2"]["sub_code"], rows["1"]["sub_code"])
        # 수동 값이 갈린 묶음 — 직접 적힌 줄은 그대로, 줄 없는 형제는 품목을 받지 않는다
        self.assertEqual((got["5"], got["6"]), (("bottoms", "카고팬츠"), ("bottoms", "슬랙스")))
        self.assertEqual(got["7"], ("bottoms", "팬츠"))
        self.assertEqual({(r["상품번호"], r["준_상품번호"]) for r in spread}, {("2", "1"), ("3", "1"), ("7", "5 6")})
        self.assertEqual([(c["갈린_칸"], c["막힌_상품번호"]) for c in conflicts], [("품목", "7")])

    def test_row_dropped_by_spread_is_still_listed(self):
        # 형제의 「lifestyle」(살림 — 상품표에서 뺀다) 줄을 받아 빠진 행도 곁 파일에는 남는다
        with tempfile.TemporaryDirectory() as tmp:
            rows, spread, _ = self.build(tmp, "b,1,lifestyle,,굿즈\n")
        self.assertFalse({"1", "2", "3"} & set(rows))
        self.assertIn("4", rows)
        self.assertEqual({r["상품번호"] for r in spread}, {"2", "3"})
        self.assertTrue(all("상품표에서 빠짐" in r["왜"] for r in spread))

    def test_switch_off_restores_old_behaviour(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, spread, conflicts = self.build(tmp, "b,1,bags,카드지갑,사람 확인\n", spread="0")
        self.assertEqual((rows["1"]["category_code"], rows["1"]["subtype"]), ("bags", "카드지갑"))
        self.assertNotEqual(rows["2"]["category_code"], "bags")
        self.assertIsNone(spread)
        self.assertIsNone(conflicts)


def test_bracket_marks_and_notice_tails():
    key = sib.sibling_key("[Studio] Raptor Cargo Pants (Black) (Restock)")
    assert key == sib.sibling_key("[Studio][당일발송] Raptor Cargo Pants (Navy)")
    assert key != sib.sibling_key("Raptor Cargo Pants (Ivory)")
    assert sib.sibling_key("Pino bag - black (M)") != sib.sibling_key("Pino bag - ivory (L)")
    assert sib.sibling_key("[SAMPLE] Raptor Cargo Pants (Ivory)") != sib.sibling_key("Raptor Cargo Pants (Navy)")
    assert sib.sibling_key("[W] Raptor Cargo Pants (Ivory)") != sib.sibling_key("(M) Raptor Cargo Pants (Navy)")


if __name__ == "__main__":
    unittest.main()
