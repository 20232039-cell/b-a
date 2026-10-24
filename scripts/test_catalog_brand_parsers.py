"""보관 상품 행에서 발췌한 값으로 검사하는 매장별 파서."""

import sys

from bs4 import BeautifulSoup
import pytest

import crawl_pages
import similar_items
from stores import ader_error, concepts1one, doucan, insane_garage, khakis, minju_kim, rolarola, we11done


def soup(text):
    return BeautifulSoup(text, "html.parser")


# minju-kim 1124와 4378의 SIZING INFORMATION.
BOXING_SHORTS = "36사이즈 기준\n전체기장 40cm\n허리둘레 71cm\n엉덩이둘레 116.5cm\n밑단둘레 71.5cm"
MINI_DRESS = "34사이즈 기준\n총기장 56.5cm\n가슴둘레 85cm\n허리둘레 68cm\n엉덩이둘레 68cm"
BOXING_PATH = "/ko/shop/boxing-shorts-red-print"


def test_pages_size_table_has_names_and_blanks():
    shorts = "Size 총장 허리 엉덩이 밑단\n36 40 35.5 58.25 35.75"
    assert crawl_pages.size_table_from_text(shorts) == {
        "_names": ["36"], "총장": [40], "허리": [35.5], "엉덩이": [58.25], "밑단": [35.75]
    }
    assert crawl_pages.size_table_from_text("총기장 77\n밑단둘레 136") == {"총장": [77]}
    assert crawl_pages.size_table_from_text("총기장 77\n총기장 85") == {}
    assert crawl_pages.size_table_from_text("") == {}


def test_minju_kim_size_rows():
    assert minju_kim._sizing_text(BOXING_SHORTS, ["34", "36", "38"]) == (
        "Size 총장 허리 엉덩이 밑단\n36 40 35.5 58.25 35.75"
    )
    assert minju_kim._sizing_text(MINI_DRESS, ["34", "36", "38", "40"]) == (
        "Size 총장 가슴 허리 엉덩이\n34 56.5 - - -"
    )
    assert minju_kim._sizing_text("총기장 56.5cm") == ""


def test_minju_kim_width_and_label_normalization():
    blocks = [["36", [("전체기장", "40"), ("허리둘레", "71"), ("엉덩이둘레", "116.5")]]]
    minju_kim._girths(blocks)
    assert blocks == [["36", [("전체기장", "40"), ("허리둘레", "35.5"), ("엉덩이둘레", "58.25")]]]
    minju_kim._canon(blocks)
    assert blocks == [["36", [("총장", "40"), ("허리", "35.5"), ("엉덩이", "58.25")]]]


def test_minju_kim_product_link_and_text():
    product = "https://www.minjukim.co" + BOXING_PATH
    assert minju_kim._norm(BOXING_PATH + "/category/8") == product
    assert minju_kim._norm("/ko/shop/category/8") == ""
    page = soup(f'<div class="shop-list"><div class="item"><a class="link" href="{BOXING_PATH}">'
                '<span class="info sold-out-"></span></a></div></div>')
    assert minju_kim._items(page) == [(product, True)]
    assert minju_kim._items(soup("<div></div>")) == []
    label = soup("<div>36사이즈&nbsp;기준<br>허리둘레　71cm</div>").div
    assert minju_kim._block_text(label) == "36사이즈 기준\n허리둘레 71cm"


def test_ader_error_archive_color_and_kind():
    assert ader_error.sku_color("BO01SSHW0204BK") == "BLACK"  # ader-error 44
    assert ader_error.sku_color("BO01SSHW0204BK / BO01SSHW0204WH") == ""
    # ader-error 1 상품 정보.
    lines = "Made in Korea\n세미 오버사이즈 핏\n데님 트러커 자켓"
    assert ader_error.kind_line(lines) == "세미 오버사이즈 핏"
    assert ader_error.kind_line("데님 트러커 자켓") == ""
    assert ader_error._body_text(soup(f'<dd><div class="body">{lines.replace(chr(10), "<br>")}</div></dd>').dd) == lines
    assert ader_error._body_text(soup("<dd></dd>").dd) == ""


def test_ader_error_cap_measurements():
    # ader-error 44의 머리둘레, 깊이, 챙길이를 한 칸씩 주는 표로 재구성한다.
    matrix = [("S", "둘레", 56), ("S", "깊이", 19), ("S", "챙길이", 8),
              ("M", "둘레", 58), ("M", "깊이", 19.5), ("M", "챙길이", 8)]
    rows = "".join(f"<tr><td>{name}</td><td>{label}</td><td>{value}</td></tr>"
                   for name, label, value in matrix)
    names, cells = ader_error._size_rows(soup(f'<table class="vs-product-data"><tbody>{rows}</tbody></table>'))
    assert names == ["S", "M"]
    assert cells == {"S": {"둘레": "56", "깊이": "19", "챙길이": "8"},
                     "M": {"둘레": "58", "깊이": "19.5", "챙길이": "8"}}
    assert ader_error._head_text(names, cells) == "머리둘레 56 / 58 깊이 19 / 19.5 챙길이 8 / 8"
    assert ader_error._head_text(["S"], {"S": {"둘레": "56"}}) == ""
    assert ader_error._size_rows(soup("<table></table>")) == ([], {})


def test_concepts1one_stock_chips_and_product():
    # concepts1one 4138의 칩 형식에 재고 경계를 추가한다.
    html = """<input name="option_name1" value="사이즈">
    <input name="option_name2" value="색상">
    <a onclick="selectOptionChip(1, 'M::')"></a>
    <a onclick="selectOptionChip(1, 'L::')" class="soldout"></a>
    <a onclick="selectOptionChip(1, 'XL::')"></a>
    <a onclick="selectOptionChip(2, 'BLACK::')"></a>"""
    assert concepts1one._options(soup(html)) == (["M", "L", "XL"], ["L"])
    assert concepts1one._options(soup("")) == ([], [])
    product = '<script type="application/ld+json">{"@type":"Product","name":"쿨 수트 블레이저"}</script>'
    assert concepts1one._ld_product(product)["name"] == "쿨 수트 블레이저"
    assert concepts1one._ld_product('<script>{"@type":"Product"}</script>') == {}
    assert concepts1one._won("39,000원") == 39000
    assert concepts1one._won("품절") == 0


def test_doucan_width_range_stays_blank_in_flat_table():
    # doucan 167, 원문에 폭으로 적힌 허리의 한쪽 값을 단면으로 고르지 않는다.
    raw = "Shoulder : - / Bust : - / Waist : 30~45 / Sleeve : - / Length : 90"
    assert doucan._size_text(raw) == "Shoulder - / Bust - / Waist - / Sleeve - / Length 90"
    assert doucan._size_text("Waist : 30~45") == ""
    assert crawl_pages.size_table_from_text(doucan._size_text(raw)) == {"총장": [90]}


def test_insane_garage_measurements_preserve_armhole():
    # insane-garage 1000000611의 실측 두 줄.
    knit = ("1 SIZE - 총장 66 / 어깨 60 / 가슴단면 65 /AH 28 / 소매기장 56 (CM)\n"
            "2 SIZE - 총장 68 / 어깨 62 / 가슴단면 67 / AH 29 / 소매기장 54 (CM)")
    assert insane_garage._size_text(knit + "\nHeight 180 / Weight 70") == (
        "SIZE 총장 어깨 가슴단면 암홀 소매기장\n1 66 60 65 28 56\n2 68 62 67 29 54"
    )
    assert insane_garage._size_text("POLYAMIDE 100%") == "POLYAMIDE 100%"


def test_insane_garage_description_and_options():
    # insane-garage 1000000044의 상품 설명과 OS 옵션.
    raw = "<div>[배송 지연 안내]<br>출고가 지연됩니다.<br>[CONTENT]<br>POLYAMIDE 100%</div>"
    assert insane_garage._desc_text(soup(raw).div) == "[CONTENT]\nPOLYAMIDE 100%"
    assert insane_garage._desc_text(None) == ""
    html = '''<dl><dt class="option-name">COLOR / SIZE</dt>
        <dd><select name="optionSnoInput"><option value="">옵션 선택</option>
        <option value="1||0^|^BLACK^|^OS">[품절]</option>
        <option value="2||0^|^NAVY^|^OS">선택 가능</option></select></dd></dl>'''
    assert insane_garage._options(soup(html)) == (["OS"], [], True)
    assert insane_garage._options(soup(html.replace("COLOR / SIZE", "COLOR"))) == ([], [], True)


def test_khakis_options_ignore_color_and_style_code():
    # khakis 8634567491811의 옵션명과 사이즈. 재고는 경계 검증용으로 구성한다.
    sizes = ["Small", "Medium", "Large", "X-Large"]
    options = [{"name": "Color"}, {"name": "Size"}, {"name": "Style Code"}]
    variants = [{"option1": "Ivory", "option2": name, "available": name != "Medium"} for name in sizes]
    assert khakis._sizes({"options": options, "variants": variants}) == (sizes, ["Medium"])
    assert khakis._sizes({"options": options[:1], "variants": variants}) == ([], [])
    raw = '["Small", "Medium", "Large", "X-Large"]'
    assert khakis._val({"size": {"value": raw}}, "size") == raw
    assert khakis._val({}, "size") == ""
    assert khakis._list(raw) == sizes
    assert khakis._list("") == []


@pytest.mark.parametrize(("parser", "raw", "expected"), [
    (rolarola._won, "45,000원", 45000),  # rolarola 2907
    (rolarola._won, "품절", 0),
    (we11done._won, "175,000", 175000),  # we11done 1000000203
    (we11done._won, "품절", 0),
])
def test_brand_prices(parser, raw, expected):
    assert parser(raw) == expected


def test_we11done_keeps_bullet_with_text():
    # we11done 1000000203 설명.
    raw = "<div>블랙 로고 캡<br><span>-</span> 곡선형 챙<br><!-- 이전 설명 -->- 크라운에 아일렛</div>"
    assert we11done._lines(soup(raw).div) == "블랙 로고 캡\n- 곡선형 챙\n- 크라운에 아일렛"
    assert we11done._lines(None) == ""


def test_similarity_hierarchy_and_unknown_item(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    parents = similar_items.load_hier()
    assert parents["반팔"] == parents["티셔츠"] == "티셔츠"
    assert "미확인" not in parents
