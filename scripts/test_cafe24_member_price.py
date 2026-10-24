"""회원가·공개가의 근거와 새 상세 갱신을 확인한다."""
from unittest.mock import Mock, patch

import pytest

import crawl_cafe24 as cc
import refetch_sizes
import weekly_update


URL = "https://example.com/product/detail.html?product_no=1"


def parse(html):
    return cc.parse_detail(html, URL, cc.Shop("example", "https://example.com", ""))


@pytest.mark.parametrize(("html", "expected"), [
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>회원가</th><td>36,000원</td></tr><tr >'
        '<th>할인판매가</th><td>36,000원 (20%)</td></tr></table></div>',
        (45000, 36000, 36000), id="same_public_and_member_price",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr aria-hidden="true"><th>등급 할인</th>'
        '<td>36,000 won</td></tr></table></div><script>var product_sale_price = 36000;</script>',
        (45000, 45000, None), id="hidden_grade_script_price",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>할인판매가</th><td>₩36,000</td></tr><tr >'
        '<th>Coupon price</th><td>31,500원</td></tr></table></div>'
        '<script>var product_sale_price = 31500;</script>',
        (45000, 36000, 36000), id="coupon_and_public_sale",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr></table></div><table id="totalProducts">'
        '<tr class="option_product"><td>M (+5,000원)</td><td>'
        '<span id="span_product_price_sale">₩36,000</span></td></tr><tr class="option_product">'
        '<td>L (+10,000원)</td><td>41,000원</td></tr></table>',
        (45000, 45000, None), id="option_total_is_not_sale",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>Sign-in price</th><td>36,000 won 20%</td>'
        '</tr></table></div><script>var product_sale_price = 36000;</script>',
        (45000, 45000, None), id="english_sign_in_price",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>할인판매가</th><td>'
        '<span id="span_product_price_sale">36,000 won (Members-only)</span></td></tr></table></div>'
        '<script>var product_sale_price = 36000;</script>',
        (45000, 45000, None), id="members_only_price_suffix",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>할인판매가</th><td>'
        '<span id="span_product_price_sale">From ₩36,000</span></td></tr></table></div>'
        '<script>var product_sale_price = 36000;</script>',
        (45000, 45000, None), id="starting_price_is_not_sale",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>할인판매가</th><td>'
        '<span id="span_product_price_sale"><del>45,000원</del> <span>36,000 won</span></span></td>'
        '</tr></table></div>',
        (45000, 36000, 36000), id="strikethrough_current_price",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script><div class="infoArea"><table>'
        '<tr ><th>판매가</th><td>45,000원</td></tr><tr ><th>할인판매가</th><td>'
        '<span id="span_product_price_sale">₩36,000 (5%)</span></td></tr></table></div>',
        (45000, 45000, None), id="inconsistent_percent",
    ),
    pytest.param(
        '<title>상품</title><script>var product_price = 45000;</script>'
        '<div class="infoArea">상품명 상품 판매가 45,000원 할인판매가 36,000원 20% 할인 기간 남은시간 1일 01:00:00 (9,000원 할인) 2026-09-18 10:00 ~ 2026-09-21 10:00</div>',
        (45000, 45000, None), id="expired_sale_timer",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>할인판매가</th><td><span id="span_product_price_sale">36,000원</span> <a>회원가입 시 쿠폰</a></td>'
        '</tr></table><script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="signup_coupon_note",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>할인판매가</th><td><span id="span_product_price_sale">36,000원</span> <small>등급별 적립</small>'
        '</td></tr></table><script>var product_price = 45000;</script>',
        (45000, 36000, 36000), id="point_earnings_note",
    ),
    pytest.param(
        '<title>Member’s Pick Jacket</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td>'
        '</tr><tr ><th>할인판매가</th><td>'
        '<span id="span_product_price_sale">36,000원</span> <small>Member\'s Pick Jacket</small></td>'
        '</tr></table><script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="member_pick_in_row",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>Sale price</th><td>'
        '<span id="span_product_price_sale">36,000원</span> <a>login to see details</a></td></tr>'
        '</table><script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="login_details_link",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>회원가입 시 쿠폰</th><td>36,000원 할인권</td></tr></table>'
        '<script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="signup_coupon_same_amount",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>할인판매가 (1등급 원단)</th><td><span id="span_product_price_sale">36,000원</span></td></tr>'
        '</table><script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="fabric_grade_in_header",
    ),
    pytest.param(
        '<title>Member’s Pick Jacket</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td>'
        '</tr><tr ><th>할인판매가</th><td><span id="span_product_price_sale">36,000원</span></td></tr>'
        '</table><script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="member_pick_title",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr>'
        '<tr aria-hidden="true"><th>할인판매가</th><td><span id="span_product_price_sale">31,500원</span>'
        '</td></tr><tr ><th>할인판매가</th><td><span id="span_product_price_sale">36,000원</span></td></tr>'
        '</table><script>var product_price = 45000;</script>',
        (45000, 36000, 36000), id="hidden_id_before_public_same_id",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>등급별 적립</th><td>36,000원 적립</td></tr><tr hidden><th>회원가</th><td>36,000원</td></tr><tr >'
        '<th>할인판매가</th><td><span id="span_product_price_sale">36,000원</span></td></tr></table>'
        '<script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 36000, 36000), id="public_id_matches_hidden_member",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr><tr >'
        '<th>할인판매가</th><td><span id="span_product_price_sale">36,000원</span> <small>로그인 구매 전용</small>'
        '</td></tr></table>'
        '<script>var product_price = 45000; var product_sale_price = 36000;</script>',
        (45000, 45000, None), id="login_only_after_amount",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr></table>'
        '<script>var product_price = 45000; var member_price = 36000; var product_sale_price = member_price;</script>'
        '<meta property="product:sale_price:amount" content="36000">',
        (45000, 45000, None), id="script_member_price",
    ),
    pytest.param(
        '<title>상품</title><table class="infoArea"><tr ><th>판매가</th><td>45,000원</td></tr></table>'
        '<script>var product_price = 45000; var product_sale_price = 36000;</script>'
        '<div class="purchase">Members-only price <strong>36,000원</strong></div>',
        (45000, 45000, None), id="outside_table_members_only",
    ),
    pytest.param(
        # 스킨이 기본 가격표를 통째로 숨기고 제 모양으로 다시 그린다(generalidea · spectator, 2027-01-02)
        '<title>상품</title><script>var product_price = 49000;</script><div class="infoArea">'
        '<div class="xans-product-detaildesign" style="display:none;"><table><tr><th>판매가</th><td>'
        '<strong id="span_product_price_text">49,000</strong></td></tr></table></div></div>',
        (49000, 49000, None), id="skin_hides_whole_price_table",
    ),
    pytest.param(
        # 통째로 숨긴 표 안이라도 회원가 줄은 받지 않는다
        '<title>상품</title><script>var product_price = 36000;</script><div class="infoArea">'
        '<div class="xans-product-detaildesign" style="display:none;"><table><tr><th>회원가</th><td>'
        '<strong id="span_product_price_text">36,000</strong></td></tr></table></div></div>',
        (0, 0, None), id="skin_hidden_member_price_stays_blocked",
    ),
])
def test_synthetic_public_price_cases(html, expected):
    assert cc.price_pair(parse(html)) == expected


@pytest.mark.parametrize("attribute", ['aria-hidden="true"', 'style="display: none"'])
def test_hidden_rows_do_not_supply_base_list_or_sale(attribute):
    html = f"""<title>상품</title><table>
        <tr {attribute}><th>판매가</th><td id="span_product_price_text">31,500원</td></tr>
        <tr {attribute}><th>소비자가</th><td id="span_product_price_custom">62,000원</td></tr>
        <tr {attribute}><th>할인판매가</th><td id="span_product_price_sale">24,000원</td></tr>
        <tr><th>판매가</th><td id="span_product_price_text">45,000원</td></tr>
        </table><script>var product_price=31500; var product_sale_price=24000;</script>"""
    row = parse(html)
    assert row["price"] == 45000
    assert "price_listed" not in row
    assert cc.price_pair(row) == (45000, 45000, None)


@pytest.mark.parametrize("label", ["회원가", "멤버십 가격", "로그인 판매가", "등급 할인", "Sign‑in price", "Grade price"])
def test_member_header_blocks_its_own_amount(label):
    html = f"""<title>상품</title><table>
        <tr><th>{label}</th><td><del>45,000원</del> <strong>36,000원</strong></td></tr>
        </table><script>var product_price=45000; var product_sale_price=36000;</script>"""
    assert cc.price_pair(parse(html)) == (45000, 45000, None)


def test_login_link_beside_a_public_price_is_an_action():
    html = """<title>상품</title><script>var product_price=45000;</script>
        <table><tr><th>Sale price</th><td><span id="span_product_price_sale">36,000원</span>
        <a href="/member/login.html"><span>Login</span></a></td></tr></table>"""
    assert cc.price_pair(parse(html)) == (45000, 36000, 36000)


def test_members_only_label_next_to_price_id():
    html = """<title>상품</title><script>var product_price=45000; var product_sale_price=36000;</script>
        <div><small>Members-only price</small> <span id="span_product_price_sale">36,000원</span></div>"""
    assert cc.price_pair(parse(html)) == (45000, 45000, None)


def test_legacy_member_sale_uses_the_matching_products_own_spec():
    row = {"name": "상품 - 네이비", "price": 45000, "price_sale": 36000,
           "spec": {"상품명": "상품", "정상가": "45,000 won", "세일가": "45,000 won",
                    "회원가": "36,000 won 20%"}}
    assert cc.price_pair(row) == (45000, 45000, None)
    row["spec"]["할인판매가"] = "36,000원"
    assert cc.price_pair(row) == (45000, 36000, 36000)
    row["spec"].update({"상품명": "다른 상품"})
    row["spec"].pop("할인판매가")
    assert cc.price_pair(row) == (45000, 36000, 36000)


def test_carry_over_does_not_publish_previous_discount_or_listed_price():
    prev = {"price": 45000, "price_sale": 36000, "price_listed": 50000,
            "sale_log": [["2026-12-09", 36000]]}
    current = {"price": None, "soldout": True}
    cc.carry_over(prev, current, "2026-12-10T00:00:00")
    assert cc.price_pair(current) == (45000, 45000, None)
    assert current["sale_log"] == prev["sale_log"]


@pytest.mark.parametrize("public_sale", [False, True])
def test_refetch_text_replaces_the_old_member_discount(public_sale):
    sale_row = '<tr><th>할인판매가</th><td>40,000원</td></tr>' if public_sale else ''
    html = f"""<title>상품</title><table class="xans-product-detaildesign">
        <tr><th>상품명</th><td>상품</td></tr><tr><th>판매가</th><td>45,000원</td></tr>
        <tr hidden><th>회원가</th><td>31,500원</td></tr>{sale_row}</table>
        <script>var product_price=45000; var product_sale_price=31500;</script>"""
    row = {"product_no": 1, "name": "상품", "source_url": URL, "price": 45000, "price_sale": 36000,
           "price_listed": 50000, "spec": {"상품명": "상품", "판매가": "45,000원", "회원가": "36,000원"}}
    http = Mock()
    http.get.return_value = Mock(status_code=200, url=URL, text=html)
    with patch.object(refetch_sizes, "load_rows", return_value={1: row}), \
            patch.object(refetch_sizes, "save_rows") as save, patch.object(cc, "load_robots"):
        refetch_sizes.refetch(http, cc.Shop("example", "https://example.com", ""),
                             False, lambda _: None, fields=("text",), select="all")
    saved = save.call_args.args[1][1]
    assert cc.price_pair(saved) == ((45000, 40000, 40000) if public_sale else (45000, 45000, None))
    assert saved["spec"]["회원가"] == "31,500원"


@pytest.mark.parametrize("icon", ["F", "T"])
def test_weekly_detail_price_filter_preserves_stock_status(icon):
    html = f"""<title>상품</title><table class="infoArea">
        <tr hidden><th>회원가</th><td>36,000원</td></tr></table>
        <script>var product_price=36000; var soldout_icon="{icon}";</script>
        <meta property="og:image" content="https://example.com/web/product/big/coat.jpg">
        <select id="product_option_id1"><option>M</option></select><button>구매하기</button>"""
    http = Mock()
    http.get.return_value = Mock(status_code=200, url=URL, text=html)
    shop = cc.Shop("o-oi", "https://example.com", "")
    result, row = weekly_update.fetch_one(http, shop, 1, URL)
    assert result == "ok"
    assert row["price"] is None
    assert not row.get("price_missing")
    assert cc.is_soldout({**row, "brand_slug": shop.slug}) is (icon == "T")
