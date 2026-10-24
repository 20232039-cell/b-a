"""세일 쌍둥이 접기(fold_sale_twins)와 2026-12-09 안전 규칙 셋(끝 약어 · 신발 꼬리 · 가격 자릿수)의 회귀 검사.
data/에는 쓰지 않는다(임시 폴더만)."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import crawl_cafe24 as crawl


def R(no, price, status="ON_SALE", name="Poplin Shirt [OLIVE]", color="올리브", list_price=73000, sale_price="", slug="b", **kw):
    return {"brand_slug": slug, "product_no": no, "name": name, "representative_color": color, "price": price,
            "list_price": list_price, "sale_price": sale_price, "status": status, "delisted": "", **kw}


def fold(rows, opt=None, gal=None, tbl=None, url=None, meas=None):
    keys = [(r["brand_slug"], str(r["product_no"])) for r in rows]
    opt = opt if opt is not None else {k: ("S", "M", "L") for k in keys}
    url = url if url is not None else {k: "/product/poplin-shirt-olive" for k in keys}
    log = []
    n = crawl.fold_sale_twins(rows, gal or {}, tbl or {}, url, opt, meas=meas, log=log)
    return n, [str(r["product_no"]) for r in rows], log


class SaleTwinTest(unittest.TestCase):
    def test_same_list_price_different_pay_price_is_folded(self):
        # generalidea 6150(59,000) · 6154(9,900 「특별 혜택」 칸) — 정가 · 옵션 · 주소 조각이 같다
        rows = [R(6150, 59000, sale_price=59000), R(6154, 9900, sale_price=9900)]
        n, left, log = fold(rows)
        self.assertEqual((n, left), (1, ["6154"]))          # 둘 다 판매중이면 싸게 파는 쪽
        self.assertEqual(log[0][1:], ("b", "6154", ["6150"]))

    def test_on_sale_beats_sold_out_and_delisted(self):
        rows = [R(1, 9900, status="SOLD_OUT", sale_price=9900), R(2, 59000)]
        self.assertEqual(fold(rows)[1], ["2"])
        rows = [R(1, 9900, status="SOLD_OUT", sale_price=9900, delisted="1"), R(2, 59000, status="SOLD_OUT")]
        self.assertEqual(fold(rows)[1], ["2"])               # 둘 다 품절이면 내려가지 않은 쪽
        rows = [R(1, 59000, status="SOLD_OUT"), R(2, 59000, status="SOLD_OUT", sale_price=9900), R(3, 9900, status="SOLD_OUT", sale_price=9900)]
        self.assertEqual(fold(rows)[1], ["3"])               # 값이 같으면 번호가 큰 쪽(price 칸은 2 · 3 이 다르다)

    def test_same_pay_column_is_left_to_fold_reruns(self):
        rows = [R(1, 59000), R(2, 59000)]
        self.assertEqual(fold(rows)[0], 0)

    def test_different_list_price_color_name_or_shop_is_not_a_twin(self):
        for other in (R(2, 9900, list_price=69000), R(2, 9900, color="블랙"), R(2, 9900, name="Poplin Shirt [OLIVE] 2"),
                      R(2, 9900, slug="c")):
            with self.subTest(other=other):
                self.assertEqual(fold([R(1, 59000), other])[0], 0)

    def test_not_cafe24_shops_are_skipped(self):
        import platforms
        slug = sorted(platforms.NOT_CAFE24)[0]
        self.assertEqual(fold([R(1, 59000, slug=slug), R(2, 9900, slug=slug)])[0], 0)

    def test_needs_equal_size_options(self):
        # kirsh 「체리 숏 다운 점퍼 [블랙]」 000 · 001 대 1 · 2, uniform-bridge 피코트 M~XXL 대 S~XXL — 사이즈 구간을 나눈 페이지는 접지 않는다
        rows = [R(1, 59000), R(2, 9900)]
        self.assertEqual(fold(rows, opt={("b", "1"): ("S", "M"), ("b", "2"): ("M", "L", "XL")})[0], 0)
        self.assertEqual(fold(rows, opt={("b", "1"): ("S", "M"), ("b", "2"): ()})[0], 0)      # 한쪽 옵션을 모르면 안 접는다
        # 재고 표시 · 안내 문구는 옵션 차이가 아니다
        self.assertEqual(fold(rows, opt={("b", "1"): ("S", "M [품절]"), ("b", "2"): ("S", "M")})[0], 1)

    def test_identical_table_stands_in_for_options(self):
        # generalidea 5064 · 5069 — 한 페이지가 세 색을 모아 팔아 옵션 목록은 다르지만 표가 글자까지 같다
        t = json.dumps({"총장": [50.0, 52.0], "허리": [36.0, 38.0]}, ensure_ascii=False, sort_keys=True)
        opt = {("b", "1"): ("CHARCOAL", "S", "M"), ("b", "2"): ("CHARCOAL", "BLACK", "NAVY", "S", "M")}
        rows = [R(1, 59000), R(2, 9900)]
        self.assertEqual(fold(rows, opt=opt, tbl={("b", "1"): t, ("b", "2"): t})[0], 1)
        self.assertEqual(fold([R(1, 59000), R(2, 9900)], opt=opt)[0], 0)

    def test_option_colours_that_differ_block_the_fold(self):
        opt = {("b", "1"): ("BLACK-S", "BLACK-M"), ("b", "2"): ("BROWN-S", "BROWN-M")}
        self.assertEqual(fold([R(1, 59000), R(2, 9900)], opt=opt)[0], 0)

    def test_needs_photo_url_or_table_evidence(self):
        rows = [R(1, 59000), R(2, 9900)]
        self.assertEqual(fold(rows, url={})[0], 0)
        self.assertEqual(fold(rows, url={}, gal={("b", "1"): {"a.jpg", "b.jpg"}, ("b", "2"): {"b.jpg"}})[0], 1)

    def test_photo_evidence_must_link_each_row_to_retained_row(self):
        gal = {("b", "1"): {"shared"}, ("b", "2"): {"shared"}, ("b", "3"): {"other"}}
        self.assertEqual(fold([R(1, 59000), R(2, 9900), R(3, 39000)], url={}, gal=gal)[:2],
                         (1, ["2", "3"]))
        self.assertEqual(fold([R(1, 59000), R(2, 39000), R(3, 9900)], url={}, gal=gal)[:2],
                         (0, ["1", "2", "3"]))

    def test_measures_that_differ_block_the_fold(self):
        # eastlogue 「CINCH BACK CURVED PANTS / BLACK」 1115 · 1309 — 밑위 33.2 대 35.2 · 총장 103 대 100.5. 고쳐 다시 낸 판이다.
        old = {"총장": [103.0, 104.5], "밑위": [33.2, 34.0], "허리": [40.0, 42.5]}
        new = {"총장": [100.5, 102.0], "밑위": [35.2, 36.0], "허리": [40.5, 43.0]}
        ms = {("b", "1"): old, ("b", "2"): new}
        tb = {k: json.dumps(v, ensure_ascii=False) for k, v in ms.items()}
        self.assertEqual(fold([R(1, 328000, list_price=328000), R(2, 229600, list_price=328000)], tbl=tb, meas=ms.get)[0], 0)
        # 한 치수만 1cm 넘게 달라도 안 접는다(fold_reruns 의 「둘 이상 · 절반 이상」보다 엄하다)
        ms[("b", "2")] = {"총장": [103.0, 104.5], "밑위": [33.2, 34.0], "허리": [42.0, 44.5]}
        self.assertEqual(fold([R(1, 59000), R(2, 9900)], tbl=tb, meas=ms.get)[0], 0)
        # 1cm 안이면 다시 잰 것 — 접는다. 한쪽에만 있는 치수(소매 대 화장)는 견주지 않는다
        ms[("b", "2")] = {"총장": [103.0, 104.5], "밑위": [33.5, 34.5], "화장": [80.0, 82.0]}
        self.assertEqual(fold([R(1, 59000), R(2, 9900)], tbl=tb, meas=ms.get)[0], 1)

    def test_tables_without_a_common_measure_block_the_fold(self):
        ms = {("b", "1"): {"총장": [70.0]}, ("b", "2"): {"가슴": [55.0]}}
        tb = {k: json.dumps(v, ensure_ascii=False) for k, v in ms.items()}
        self.assertEqual(fold([R(1, 59000), R(2, 9900)], tbl=tb, meas=ms.get)[0], 0)
        # 한쪽에 표가 아예 없으면 실측으로는 막지 않는다(옵션 · 주소 조각이 같다는 증거로 접는다)
        self.assertEqual(fold([R(1, 59000), R(2, 9900)], tbl={("b", "1"): tb[("b", "1")]}, meas=ms.get)[0], 1)

    def test_switch_off(self):
        with patch.dict("os.environ", {"FOLD_SALE_TWINS": "0"}):
            self.assertEqual(fold([R(1, 59000), R(2, 9900)])[0], 0)

    def test_twin_measures_differ(self):
        f = crawl._twin_measures_differ
        self.assertIsNone(f(None, {"총장": [70.0]}))
        self.assertIsNone(f({"총장": [70.0]}, {"가슴": [50.0]}))
        self.assertIs(f({"총장": [70.0, 72.0]}, {"총장": [70.5, 72.0]}), False)
        self.assertIs(f({"총장": [70.0, 72.0]}, {"총장": [70.0, 73.5]}), True)
        self.assertIs(f({"총장": [70.0, 72.0, 74.0]}, {"총장": [72.0, 74.0]}), False)      # 칸 수가 다르면 밀어 맞춘다
        self.assertIs(f({"총장": [70.0, 72.0, 74.0]}, {"총장": [60.0, 61.0]}), True)


class PriceDigitTest(unittest.TestCase):
    def test_side_price_off_by_100x_is_ignored(self):
        # thug-club 「Clouded Bio Army Pants」 · wednesday-oasis 875
        self.assertEqual(crawl.price_pair({"price": 590000, "price_listed": 899016453}), (590000, 590000, None))
        self.assertEqual(crawl.price_pair({"price": 109000, "price_sale": 990}), (109000, 109000, None))

    def test_deep_but_real_discounts_are_kept(self):
        self.assertEqual(crawl.price_pair({"price": 9900, "price_listed": 299000}), (299000, 9900, 9900))     # generalidea 30배
        self.assertEqual(crawl.price_pair({"price": 139000, "price_sale": 13900}), (139000, 13900, 13900))    # diagonal 10배
        self.assertEqual(crawl.price_pair({"price": 5900, "price_listed": 590000}), (590000, 5900, 5900))     # 딱 100배는 둔다
        self.assertEqual(crawl.price_pair({"price": 59000}), (59000, 59000, None))


class ShoeTailTest(unittest.TestCase):
    MM = ["220", "225", "230", "235"]

    def test_shoe_word_tail_with_shoe_sizes_is_shoes(self):
        for name, opts in [("Den Strap Heel", self.MM), ("Joo platform strap shoes_black", ["35(220)", "35.5(225)", "36(230)"]),
                           ("(freckle made♥)leather brown strap wedge", self.MM), ("넬리 백리스 포인티드 힐_블랙", self.MM)]:
            with self.subTest(name=name):
                self.assertEqual(crawl.classify_category(name, [], "", opts), "shoes")

    def test_without_shoe_sizes_nothing_changes(self):
        for name, opts, want in [("Den Strap Heel", ["S", "M"], "accessories"), ("달스톤 레더 슬링백 - 블랙", ["OS"], "bags"),
                                 ("REGULAR HALF SHIRT / BLUE OXFORD", ["S", "M", "L"], "tops"),
                                 ("Chain Strap Bag", self.MM, "bags"),                 # 신발 낱말로 끝나지 않는다
                                 ("925 silver ring 007 - horse shoe", ["11호", "13호"], "jewelry")]:
            with self.subTest(name=name):
                self.assertEqual(crawl.classify_category(name, [], "", opts), want)


class BuildRulesTest(unittest.TestCase):
    """build_csv 끝까지 — 끝 약어 · 신발 품목 · 세일 쌍둥이."""

    RECS = [
        (1, "Bread CD_(Light Gray)", 98000, ["FREE"], ["SHOP", "OUTER", "TOP", "KNIT"], {}),
        (2, "Rene BL_(Light Gray)", 88000, ["FREE"], ["SHOP", "TOP"], {}),
        (3, "CLASSIC V-NECK OVERFIT KN (NAVY)", 128000, ["FREE"], ["TOP"], {}),
        (4, "Curl Long Fur CT_(Butter)", 298000, ["FREE"], ["SHOP", "OUTER"], {}),
        (5, "Hearty X 1 BL", 58000, ["FREE"], ["BAGS"], {}),                       # 색 약어 BL — 가방 칸이면 안 건드린다
        (6, "Moon BL", 58000, ["FREE"], ["SHOP"], {}),                            # 칸이 상의가 아니면 BL 은 안 받는다
        (7, "Metal Logo Knit Beanie_BL", 38000, ["FREE"], ["ACC"], {}),           # 품목 · 잡화 낱말이 있으면 약어를 안 본다(BL 은 색)
        (8, "Den Strap Heel", 158000, ["220", "225", "230"], ["SHOES"], {}),
        (10, "Poplin Shirt [OLIVE]", 59000, ["S", "M", "L"], ["TOP"], {"price_listed": 73000}),
        (11, "Poplin Shirt [OLIVE]", 9900, ["S", "M", "L"], ["TOP", "특별 혜택"], {"price_listed": 73000}),
        (12, "Poplin Shirt [NAVY]", 59000, ["S", "M", "L"], ["TOP"], {"price_listed": 73000}),
        (13, "Poplin Shirt [NAVY]", 9900, ["M", "L", "XL"], ["TOP", "특별 혜택"], {"price_listed": 73000}),
    ]

    def build(self, tmp, manual_text="", env=None):
        root = Path(tmp)
        (root / "crawl").mkdir()
        recs = []
        for no, name, price, opts, cats, extra in self.RECS:
            slug = re_slug(name)
            recs.append({"product_no": no, "name": name, "price": price, "options": opts,
                         "image_url": f"https://b.example.com/img/{no}.jpg",
                         "source_url": f"https://b.example.com/product/{slug}/{no}/",
                         "category_names": cats, "description": "", "gallery": [], **extra})
        (root / "crawl" / "b.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs), encoding="utf-8")
        (root / "brands_seed.csv").write_text("slug,gender,official_url\nb,U,https://b.example.com\n", encoding="utf-8")
        (root / "manual_items.csv").write_text("브랜드,상품번호,분류,품목,왜\n" + manual_text, encoding="utf-8-sig")
        out = root / "products_full.csv"
        with patch.object(crawl, "DATA", root), patch.object(crawl, "CRAWL_DIR", root / "crawl"), \
                patch.object(crawl, "BRANDS_CSV", root / "brands_seed.csv"), patch.object(crawl, "OUT_CSV", out), \
                patch.dict("os.environ", env or {}), \
                patch.object(crawl, "_PREV_SZ", {}), \
                patch.object(crawl, "_PREV_TAGS", {}), patch("builtins.print"):
            self.assertTrue(str(crawl.OUT_CSV).startswith(tmp))      # 진짜 data/ 에 쓰지 않는다
            _, info = crawl.build_csv({"b": "UNISEX"})
        with out.open(encoding="utf-8-sig") as f:
            return {r["product_no"]: r for r in csv.DictReader(f)}, info

    def test_tail_abbreviations(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _ = self.build(tmp)
        got = {no: (r["category_code"], r["item_type"]) for no, r in rows.items()}
        self.assertEqual(got["1"], ("tops", "가디건"))
        self.assertEqual(got["2"], ("tops", "블라우스"))
        self.assertEqual(got["3"], ("tops", "니트"))
        self.assertEqual(got["4"], ("outer", "코트"))
        self.assertEqual(got["5"][0], "bags")
        self.assertNotEqual(got["5"][1], "블라우스")
        self.assertNotEqual(got["6"][1], "블라우스")
        self.assertEqual(got["7"], ("headwear", "비니"))
        self.assertEqual(rows["1"]["category"], "Knitwear")           # 갈래 라벨도 품목을 따라간다

    def test_manual_category_line_beats_tail_abbreviation(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _ = self.build(tmp, "b,1,outer,,사람 확인\n")
        self.assertEqual((rows["1"]["category_code"], rows["1"]["item_type"]), ("outer", ""))

    def test_shoes_do_not_keep_a_bag_strap_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _ = self.build(tmp)
        self.assertEqual((rows["8"]["category_code"], rows["8"]["item_type"]), ("shoes", ""))

    def test_sale_twin_is_folded_in_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, info = self.build(tmp)
        self.assertNotIn("10", rows)                                   # 정상 페이지가 접히고
        self.assertEqual(rows["11"]["sale_price"], "9900")             # 싸게 파는 세일 페이지가 남는다
        self.assertEqual(rows["11"]["list_price"], "73000")
        self.assertTrue({"12", "13"} <= set(rows))                     # 사이즈가 다른 쌍은 둘 다 남는다
        self.assertEqual(info["dropped_sale_twin"], 1)

    def test_sale_twin_switch_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, info = self.build(tmp, env={"FOLD_SALE_TWINS": "0"})
        self.assertTrue({"10", "11"} <= set(rows))
        self.assertEqual(info["dropped_sale_twin"], 0)


def re_slug(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "x"


if __name__ == "__main__":
    unittest.main()


def test_rerun_retains_live_page_with_all_purchase_sizes():
    older = R(550, 235000, name="FLARED PANTS", color="블랙")
    newer = R(977, 235000, name="FLARED PANTS", color="블랙")
    a, b = ("b", "550"), ("b", "977")
    tables = {a: '{"허리": [40.5,43,45.5]}', b: '{"허리": [40.5,43,45.5]}'}
    options = {a: ("S", "M", "L"), b: ("S", "M")}
    rows = [older, newer]
    assert crawl.fold_reruns(rows, {}, tables, opt=options) == 1
    assert rows == [older]

    rows = [older, newer]
    options[a] = (*options[a], "교환·반품 불가에 동의합니다")
    assert crawl.fold_reruns(rows, {}, tables, opt=options) == 1
    assert rows == [newer]


def test_rerun_keeps_live_pages_with_different_size_ranges():
    a, b = ("b", "10500"), ("b", "10546")
    rows = [R(10500, 73000), R(10546, 73000)]
    original = rows.copy()
    options = {a: ("S", "M", "L", "XL", "XXL"), b: ("XXS", "XS", "S", "M")}
    assert crawl.fold_reruns(rows, {a: {"사진"}, b: {"사진"}}, opt=options) == 0
    assert rows == original


def test_rebuild_gallery_tuples_keep_shared_photo_evidence():
    gal = {("b", "1"): ("one.jpg", "shared.jpg", "shared.jpg"), ("b", "2"): ("shared.jpg",)}
    rows = [R(1, 59000), R(2, 59000)]
    assert crawl.fold_reruns(rows, gal) == 1
    assert [r["product_no"] for r in rows] == [2]
    rows = [R(1, 59000), R(2, 9900)]
    assert fold(rows, gal=gal, url={})[:2] == (1, ["2"])
