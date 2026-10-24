"""저장 크롤과 상품표에서 줄인 상품 구축 함수의 단위 예시."""

import json
import re
import sys

from bs4 import BeautifulSoup
import pytest

import build_styles as styles
import crawl_cafe24 as crawl
import export_app_data as export
import model_measurements as model
import name_tokens as names
import product_desc as desc
import size_from_ocr as size
import tag_items as tags
import verify_data as verify


@pytest.mark.parametrize(
    'option, is_size, is_color',
    [
        ('M', True, False),  # alyss 350
        ('BUTTER', False, True),  # generalidea 10596
        ('217bis(BEIGE)', False, False),  # grove 3976
        ('', False, False),
    ],
)
def test_app_option_kind(option, is_size, is_color):
    assert crawl._app_opt_is_size(option) is is_size
    assert crawl._app_opt_is_color(option) is is_color


def test_app_options_keep_sizes_and_numbered_colors():
    # generalidea 10596 · divein 592 · grove 3976
    assert crawl.app_options('BUTTER | S | M | L | M') == 'S | M | L'
    assert not crawl._app_opt_is_color('BLACK / 1')
    assert crawl.app_options('BLACK / 1 | BLACK / 2') == 'BLACK / 1 | BLACK / 2'
    assert crawl.app_options('217bis(BEIGE)') == '217bis(BEIGE)'
    assert crawl.app_options('COLOR-SIZE | SIZE') == ''


def test_app_options_keep_slash_color_size_as_a_purchase_choice():
    # divein 592의 결합 옵션은 단독 사이즈나 단독 색으로 읽지 않고 한 줄로 보존해요.
    assert not crawl._app_opt_is_size('BLACK / 1')
    assert not crawl._app_opt_is_color('BLACK / 1')
    assert crawl.app_options('BLACK / 1 | BLACK / 2 | M') == 'BLACK / 1 | BLACK / 2 | M'


@pytest.mark.parametrize(
    'raw, name, soldout',
    [('BLACK / 1', 'BLACK / 1', False), ('XXS [Sold out]', 'XXS', True), ('', '', False)],
)
def test_split_option_stock(raw, name, soldout):
    assert crawl.split_option(raw) == (name, soldout)


def test_option_signatures_ignore_color_and_stock():
    # generalidea 10596의 옵션과 품절·안내 변형.
    assert crawl.size_signature(['BUTTER', 'L', 'SIZE M', 'S [Sold out]', 'M']) == ('L', 'M', 'S')
    assert crawl.size_signature(['BUTTER']) is None
    assert crawl._size_option_set(['XXS [Sold out]', 'XXS', '- [필수] Choose your size -']) == {'XXS'}
    assert crawl._size_option_set([]) == set()


@pytest.mark.parametrize(
    'value, display, sale, want',
    [
        ('127,200', False, False, 127200),  # as-if-calie 542
        ('30,000 81% Sale', True, True, None),
        ('30,000 (81%)', True, True, 30000),  # kirsh 윈드브레이커 금액의 표시 형태
        ('30,000 (81%)', True, False, None),
        ('₩ 127,200원', True, False, 127200),
        ('USD 127,200', True, True, None),
        ('0', True, True, None),
    ],
)
def test_single_krw_amount(value, display, sale, want):
    assert crawl._krw_amount(value, display=display, sale=sale) == want


def test_cafe24_sale_price_prefers_public_discount():
    # kirsh 윈드브레이커의 금액을 할인 칸과 회원 칸으로 나눠 재현.
    html = ('<table><tr hidden style="display:none"><td id="span_product_price_sale">19,000</td></tr>'
            '<tr><td id="span_product_price_sale_text">30,000원 <b>(81%)</b></td></tr></table>')
    soup = BeautifulSoup(html, 'html.parser')
    assert crawl.cafe24_sale_price(html, soup, 159000) == 30000
    assert crawl.cafe24_sale_price(html, soup, 30000) is None
    member = ('<meta property="product:sale_price:amount" content="30000">'
              '<span id="span_optimum_discount_price">회원 30,000원</span>')
    assert crawl.cafe24_sale_price(member, BeautifulSoup(member, 'html.parser'), 159000) is None


def test_category_number_and_label():
    # divein 592의 상품·분류 번호, aakam 40의 분류, 매장 안내 분류.
    assert crawl.cate_no_of('/product/detail.html?product_no=592&cate_no=88') == 88
    assert crawl.cate_no_of('/category/88/') == 88
    assert crawl.cate_no_of('/product/detail.html?product_no=592') is None
    assert crawl.category_code_of(['LOOKBOOK', 'BOTTOMS']) == 'bottoms'
    assert crawl.category_code_of(['Book']) == 'lifestyle'
    assert crawl.category_code_of(['LOOKBOOK']) is None


def test_clean_description_keeps_measurement_boundaries():
    # big-union OCR의 소수점과 as-if-calie 542의 쉼표 구분 실측을 조합.
    assert crawl.decimal_commas('10,5 54, 55 127,200') == '10.5 54, 55 127,200'
    assert crawl.strip_html_comments('총장 63cm<!--\n안내\n-->어깨너비 54cm') == '총장 63cm 어깨너비 54cm'
    assert crawl.strip_html_comments(None) == ''
    d = {'description': 'Cotton 100%', 'detail_text': '총장 63cm'}
    assert crawl.refinement_description(d) == 'Cotton 100%\n총장 63cm'
    assert crawl.refinement_description({'description': 'x' * 2401}) == 'x' * 2400 + '\n'


def test_length_options_require_explicit_choices():
    # arend 829에는 기장 선택과 short/long 실측 옵션이 따로 있어요.
    name = '[기장선택]Judy boots cut pants_mid blue'
    assert not crawl.has_length_options(name)
    assert crawl.has_length_options(name + ' (short/long)')
    assert not crawl.has_length_options(name + ' (long)')
    assert crawl.has_unmapped_length('Knee Length Skirt', '스커트')
    assert not crawl.has_unmapped_length('Silling pants skirt set', '스커트')


def test_length_placeholder_threshold():
    # saintpain에 반복 저장된 총장 50을 최소 집계 수 전후에서 견줘요.
    row = {'size_table': {'length': [50.0]}}
    assert not crawl.length_is_placeholder([row] * 19 + [{}])
    assert crawl.length_is_placeholder([row] * 20)
    assert not crawl.length_is_placeholder([row] * 20 + [{'size_table': {'length': [51.0]}}])
    assert not crawl.length_is_placeholder([{}] * 20)


def test_bundle_and_component_labels():
    # foeto 583·63, generalidea 12269의 세트 이름과 표 머리.
    assert crawl.is_item_bundle('Silling pants skirt set - charcoal [2nd]', {})
    assert not crawl.is_item_bundle('plat cotton pants/belt set - beige', {})
    assert crawl.is_item_bundle('', {'size_parts': [{'part': '스커트'}]})
    assert crawl._table_part('(SKIRT)') == 'skirt'
    assert crawl._table_part('TOP') == 'tops'
    assert crawl._table_part('L') == ''
    assert crawl._table_part(None) == ''
    assert crawl._part_matches('lower', 'skirt', False)
    assert not crawl._part_matches('lower', 'skirt', True)
    assert not crawl._part_matches('tops', 'skirt', False)


def test_component_table_values_require_matching_evidence():
    # 상의 60·61은 generalidea 12269, 치마 32·33은 foeto 583.
    row = {'size_names': ['TOP', 'SKIRT'], 'sizes': {'총장': [60, 32]}}
    assert crawl._base_measure_values(row, {}, 'skirt', '총장', True) == [32]
    assert crawl._base_measure_values({'sizes': {'총장': [60, 61]}}, {}, 'skirt', '총장', True) is None
    raw = {'_names': ['TOP', 'SKIRT'], '총장': [60, 60]}
    assert crawl._base_measure_values({'sizes': {'총장': [60]}}, raw, 'skirt', '총장', True) == []
    text = 'TOP 총장 60\nSKIRT 총장 32'
    assert crawl._description_measure_values(text, [60, 32], 'skirt', '총장', True) == [32]
    assert crawl._description_measure_values(text, [60, 32], 'outer', '총장', True) == []
    assert crawl._description_measure_values('총장 32', [32], 'skirt', '총장', True) is None
    assert crawl._description_measure_values(text, [], 'skirt', '총장', True) is None


def test_previous_measurements_are_cached_and_unknown_stays_empty(tmp_path, monkeypatch):
    # arend 126의 수기 표에서 총장만 사용해요.
    url = '/product/detail.html?product_no=126'
    table = {'sizes': {'총장': [54]}}
    stored = tmp_path / 'product_sizes.json'
    stored.write_text(json.dumps({url: table}), encoding='utf-8')
    monkeypatch.setattr(crawl, 'CRAWL_DIR', tmp_path / 'crawl')
    monkeypatch.setattr(crawl, '_PREV_SZ', None)
    assert crawl._prev_size(url) == table
    stored.unlink()
    assert crawl._prev_labels(url) == {'총장'}
    assert crawl._prev_labels('/missing') == set()
    monkeypatch.setattr(crawl, '_PREV_SZ', None)
    assert crawl._prev_size(url) == {}


def test_measure_agreement_uses_shared_cells():
    # alyss 350의 M/L/XL 표와 일부 판매 옵션만 남긴 변형.
    table = {'총장': [62, 64, 66], '가슴': [61.5, 64, 66.5]}
    assert crawl._middle_measure({'총장': [66, None, 62, 64]}, '총장') == 64
    assert crawl._middle_measure({'총장': [None]}, '총장') is None
    assert crawl._label_agrees(table['총장'], [64, 66]) is True
    assert crawl._label_agrees(table['총장'], [None]) is None
    assert crawl._label_agrees(table['총장'], [32, 33]) is False
    assert not crawl._measures_conflict(table, {'총장': [64, 66], '가슴': [64, 66.5]})
    assert not crawl._measures_conflict(table, {'총장': [32, 33]})
    assert crawl._measures_conflict(table, {'총장': [32, 33], '가슴': [43, 44]})
    assert not crawl._measures_conflict(table, None)


def test_measurement_table_shape_and_growth():
    # alyss 350 실측에서 빈 가슴 칸이 있는 경우와 한 사이즈만 읽은 경우.
    cols = {'총장': [62, 64, 66], '가슴': [61.5, None, 66.5]}
    assert size._width(cols) == 3
    assert size._width({'source': 'ocr'}) == 0
    assert size._rows_of(cols) == 3
    assert size._rows_of({}) == 0
    assert size._filled(cols) == 5
    assert size._filled({'총장': [None]}) == 0
    assert size._axes_rise({'sizes': cols}, ['M', 'L', 'XL'])
    assert not size._axes_rise({'sizes': {'가슴': cols['가슴']}}, ['M', 'L', 'XL'])
    assert not size._axes_rise({'sizes': {'총장': [62, 62, 63]}}, ['M', 'L', 'XL'])
    assert size._monotone([62, 64, 66])
    assert size._monotone([66, 64, 62])
    assert not size._monotone([62, 66, 64])


def test_guide_must_add_columns_without_moving_values():
    # loeil 6356 가이드의 총장·가슴·소매.
    old = {'총장': [59.5], '가슴': [48.5]}
    new = {**old, '소매길이': [18.5]}
    assert size._sg_adds(new, old)
    assert not size._sg_adds(old, old)
    assert size._sg_adds(old, old, same_ok=True)
    assert size._sg_adds({**new, '총장': [60.5]}, old)
    assert not size._sg_adds({**new, '총장': [60.6]}, old)
    assert not size._sg_adds({**new, '총장': [None]}, old)
    assert not size._sg_adds({**new, '총장': [59.5, 61]}, old)
    assert size._within([None, 48.5], [46, 49.5])
    assert not size._within([49, 46], [46, 49])
    assert not size._within([59.5], [60.6])


def test_size_matching_refuses_unnamed_or_ambiguous_columns():
    # generalidea 10596의 S/M/L과 arend 829의 기장 조합.
    assert size._expanded_size_keys(['S', 'M', 'L'], 3, ['S', 'M', 'L']) == (['S', 'M', 'L'], '같음')
    assert size._expanded_size_keys(['S', '', 'L'], 3, ['S', 'M', 'L']) is None
    assert size._expanded_size_keys(['S', 'M'], 3, ['S', 'M', 'L']) is None
    assert size._expanded_size_keys(['S SHORT', 'S LONG'], 2, ['S SHORT', 'S LONG']) == (
        ['S-SHORT', 'S-LONG'], '같음',
    )
    assert size._expanded_size_keys(['S SHORT', 'S SHORT'], 2, ['S SHORT', 'S LONG']) is None


@pytest.mark.parametrize(
    'value, band',
    [(1, 0), (9, 0), (19, 3), (20, 1), (52, 1), (53, 4), (79, 4), (80, 2), (125, 2), (126, 3)],
)
def test_numeric_size_band_boundaries(value, band):
    # divein 592의 1호부터 숫자 호수 구간의 경계를 확인해요.
    assert size._num_band(value) == band


def test_front_column_requires_diagram_markers():
    # crump 4699의 손상된 SIZE 제목은 도식 번호가 아니에요.
    assert size._missing_side('SIZE SAS 어깨넓이 가슴단면 총장') is None
    assert size._missing_side('Size 0) ad @ 엉덩이 @ 밑단 @ 총기장') == 'front'
    assert size._missing_side('Size 0) ad @ 엉덩이') is None


def test_ocr_prefix_stops_before_damaged_copy():
    # big-union 18013 OCR 앞쪽 두 줄.
    head = 'Length) Shoulder) Chest Half) Sleeve)'
    good = head + '\nS 66 49.5 61 63\nM 67.3 50.8 63.5 64.1'
    assert size.clean_ocr_prefix(good + '\nSIZE GUIDE') == (
        ['S', 'M'], {'총장': [66, 67.3], '어깨': [49.5, 50.8], '가슴': [61, 63.5], '소매길이': [63, 64.1]},
    )
    assert size.clean_ocr_prefix(good.rsplit('\n', 1)[0]) is None
    assert size.clean_ocr_prefix(good.replace('64.1', '?')) is None


def test_transposed_table_without_size_names():
    # areuban 1081 OCR. 두 줄만 남기거나 한 라벨의 첫 칸을 잃은 경우.
    lines = ['어깨 54 56 58', '가슴 59 61 63']
    assert size.parse_transposed(lines) == (None, {'어깨': [54, 56, 58], '가슴': [59, 61, 63]})
    assert size.parse_transposed(lines[:1]) is None
    assert size.parse_transposed([lines[0], '가슴 61 63']) is None
    assert size.parse_transposed([lines[0], '가슴 23in 24in 25in']) is None


def test_single_row_widens_only_when_existing_labels_survive(monkeypatch):
    # alyss 350을 한 행만 읽은 경우를 만들고 다른 표로 교체되지 않는지 확인해요.
    original = {'총장': [62], '가슴': [61.5], '어깨': [52]}
    whole = {'총장': [62, 64, 66], '가슴': [61.5, 64, 66.5], '어깨': [52, 54, 56]}
    monkeypatch.setattr(size, '_from_ocr', lambda text, gap: (['M', 'L', 'XL'], whole))
    assert size._widen_single('', ['M'], original) == (['M', 'L', 'XL'], whole)
    del whole['어깨']
    assert size._widen_single('', ['M'], original) == (['M'], original)


def test_slash_table_keeps_column_order_and_deduplicates_rows():
    # aeae 168 OCR의 머리줄과 OS 값 줄.
    head = 'SHOULDER / CHEST / SLEEVE / LENGTH'
    row = 'OS :36 / 43 / 17 / 46'
    assert size.parse_slash_table(f'{head}\n{row}\n{row}') == (
        ['OS'], {'어깨': [36], '가슴': [43], '소매길이': [17], '총장': [46]},
    )
    assert size.parse_slash_table(f'{head}\nOS :36 / 43 / 17') is None
    assert size.parse_slash_table(f'{head.replace("LENGTH", "CHEST")}\n{row}') is None


def test_fiber_aliases_and_unknown_words():
    # ader-error 1842의 Duck down과 foeto 583의 COTTON / SPAN.
    assert desc._fiber('Duck down') in {'덕다운', '다운', '오리털'}
    assert desc._fiber('Silling') is None
    assert desc._canon_fiber('COTTON') == '코튼'
    assert desc._canon_fiber('SPAN') == '스판덱스'
    assert desc._canon_fiber('') is None
    assert desc._mix_exact_fiber(['COTTON']) == '코튼'
    assert desc._mix_exact_fiber(['Silling']) is None
    assert desc.canon_pairs('COTTON 96% SPAN 4%') == {('코튼', 96), ('스판덱스', 4)}
    assert desc.canon_pairs('폴리 혼방 소재') == set()


def test_ocr_percentage_needs_evidence():
    # concepts1one 15709 OCR에서 %가 96으로 깨진 토막.
    assert desc._mix_values('6796', False, False, True) == ([67], True)
    assert desc._mix_values('6796', False, False, False) == ([], False)
    assert desc._mix_values('6796', True, False, True) == ([], False)
    assert desc._mix_values('100', True, False, True) == ([100], False)
    assert desc._mix_values('0', True, False, True) == ([], False)


def test_shell_and_lining_material_keep_separate_roles():
    # as-if-calie 542 상세 상의 겉감과 안감 표기.
    body = '겉감 폴리우레탄 100%\n안감 폴리에스터 100%'
    got = desc.material_parts(body)
    assert got == {'겉감': '폴리우레탄 100%', '안감': '폴리에스터 100%'}
    assert desc.material_parts('폴리 혼방 소재로 체형 보완 가능') == {}
    outer = {'p': '겉감', 'v': [['폴리우레탄', 100]]}
    lining = {'p': '안감', 'v': [['폴리에스터', 100]]}
    assert desc._part_role('겉감 1') == '겉감'
    assert desc._part_role(' 안감 ') == '안감'
    # foeto 1274의 첫 겉감과 안감은 서로 다른 섬유예요.
    assert desc._mat_sets([{'p': '겉감 1', 'v': [['폴리에스터', 100]]},
                           {'p': '안감', 'v': [['레이온', 100]]}]) == {
        '겉감': [[('폴리에스터', 100)]], '안감': [[('레이온', 100)]],
    }
    assert desc.mix_has_main([lining, outer])
    assert not desc.mix_has_main([lining])
    assert desc._mix_key([outer, lining]) == desc._mix_key([lining, {**outer, 'p': ''}])
    assert desc._mix_key([outer]) != desc._mix_key([lining])
    assert desc._join_parts(got) == f"{got['겉감']} 안감 {got['안감']}"
    assert desc.mat_line([outer, lining]) == '겉감 폴리우레탄 100% / 안감 폴리에스터 100%'
    assert desc.mat_line([outer]) == '폴리우레탄 100%'
    assert desc.mat_line([]) == ''
    assert desc.head_of(got, None) == '폴리우레탄 100% 안감 폴리에스터 100%'
    assert desc.head_of(got, [outer, lining]) == '폴리우레탄 100% / 안감 폴리에스터 100%'
    assert desc.head_of({}, [outer, lining]) == ''
    assert desc.head_of(got, []) == ''
    assert desc.head_of(got, [lining]) == '안감 폴리에스터 100%'


def test_material_parts_reads_labelled_english_shell_and_lining():
    # as-if-calie 542 저장 상세의 연속된 두 부위.
    body = 'SHELL : POLYURETHANE 100% LINING : POLYESTER 100%'
    parts = desc.material_parts(body)
    assert set(parts) == {'겉감', '안감'}
    assert desc.canon_pairs(parts['겉감']) == desc.canon_pairs('POLYURETHANE 100%')
    assert desc.canon_pairs(parts['안감']) == {('폴리에스터', 100)}
    assert desc.material_parts(body + ' SHELL : COTTON 100%') == {}
    mat = [{'p': '겉감', 'v': [['폴리우레탄', 100]]}, {'p': '안감', 'v': [['폴리에스터', 100]]}]
    assert desc.clean(body, mat=mat) == 'POLYURETHANE 100% / 안감 POLYESTER 100%'
    assert desc.clean(body, mat=[]) == body
    assert desc.material_parts(body, mat=mat[:1]) == {}


def test_trim_and_fake_leather_rewrite_only_the_evidence():
    # ader-error 1097의 넥 끝단과 2222의 인조 가죽.
    assert tags.rib_trim_to_ribbing('넥 골지') == '넥 리브'
    assert tags.rib_trim_to_ribbing('골지 니트') == '골지 니트'
    assert tags.fake_to_faux('인조 가죽') == '인조레더 '
    assert tags.fake_to_faux('가죽') == '가죽'
    assert tags.alias_lit('Fake Leather') == 'leather'
    assert tags.alias_lit('인조 가죽') == '인조 가죽'


def test_damage_warnings_and_axis_specific_masking():
    # deutero 270의 세탁 경고와 ader-error 6의 일반 안내.
    warning = '건조기 사용은 제품의 변형 및 프린트의 데미지를 높일 수 있으니'
    expected = warning.replace('데미지', '   ')
    text = warning + '.\n데미지 워싱.'
    assert tags.mask_damage_warnings(text) == expected + '.\n데미지 워싱.'
    assert tags.mask_axis_noise('finish_wash', text) == expected + '.\n데미지 워싱.'
    assert tags.mask_axis_noise('material', text) == text
    assert tags.mask_axis_noise('hardware', '조절 가능한 탈착식 크로스 스트랩') == '   가능한 탈착식 크로스 스트랩'


def test_pattern_choices_and_negative_stretch_are_not_positive_evidence():
    # art-if-acts 1627 판매색 목록과 anglan 3897의 Camo 단독 표기.
    assert tags.mask_pattern_choices('Color : Black / Khaki') == 'Color : Black / Khaki'
    assert tags.mask_pattern_choices('Color : Camo') == 'Color : Camo'
    choices = 'Color : Black / Camo'
    assert tags.mask_pattern_choices(choices) == ' ' * len(choices)
    # badblood 10091의 상세. 영문 안내도 같은 길이로 가려요.
    assert '신축성' not in tags.strip_negated('신축성 없음')
    assert tags.strip_negated('Non-stretch') == ' ' * len('Non-stretch')
    assert tags.strip_negated('신축성 있음') == '신축성 있음'


def test_tag_fibers_and_coating_threshold():
    # as-if-calie 542는 겉감 폴리우레탄 100%인 가죽 표기 재킷이에요.
    assert tags._fiber_name(desc, 'Fake Leather') == '인조가죽'
    assert tags._fiber_name(desc, '아일렛') is None
    assert tags._manual_fiber('면') == '코튼'
    assert tags._manual_fiber('면+스판') == '기타'
    assert tags._manual_fiber('VISCOSE') == '레이온'
    assert tags.is_coating_pu('POLYURETHANE', 100, 'Fake Leather Jacket')
    assert tags.is_coating_pu('POLYURETHANE', 20, 'Fake Leather Jacket')
    assert not tags.is_coating_pu('POLYURETHANE', 19.9, 'Fake Leather Jacket')
    assert not tags.is_coating_pu('SPANDEX', 20, 'Fake Leather Jacket')
    assert not tags.is_coating_pu('POLYURETHANE', 100, 'TASSEL JACKET BLACK')


def test_color_specific_material_requires_one_matching_color():
    # waviness 673의 검정 스트라이프와 네이비의 혼용률.
    body = 'Navy Stripe : Cotton 98% Poly 2%\nBlack Stripe : Cotton 76% Nylon 21% Span 3%'
    assert tags.color_blend(body, 'Horizon Stripe Shirts - Black Stripe').strip() == 'Cotton 76% Nylon 21% Span 3%'
    assert tags.color_blend(body, 'Horizon Stripe Shirts - Navy Stripe').strip() == 'Cotton 98% Poly 2%'
    assert tags.color_blend(body, 'Horizon Stripe Shirts - Ivory') == ''
    assert tags.color_blend(body, 'Horizon Stripe Shirts - Black Stripe / Navy Stripe') == ''
    assert tags.color_blend('Black Stripe : Cotton 76%', 'Black Stripe') == ''


def test_style_color_suffix_keeps_design_words():
    # aakam 574의 복합 끝 색과 loeil 7726의 Burgundy.
    assert styles._match_color('burgundy') == '버건디'
    assert styles._match_color('Silling') == ''
    assert styles._suffix_color('L/PURPLE') == '퍼플'
    assert styles._suffix_color('MT') == '민트'
    assert styles._is_color('Black&White') == '블랙'
    assert styles._is_color('Camouflage Pattern Socks') == ''
    assert styles.option_colors('purple | dry pink | cream beige | purple | XL') == ['퍼플', '핑크', '크림']
    assert styles.option_colors('XL') == []


def test_style_bracket_and_base_name_cleanup():
    # aakam 574의 [2PACK]은 구성, 맨 끝 (Black&White)는 판매색이에요.
    text = '[2PACK] Fitted Half Top (Black&White)'
    color = names.BRACKET.search('Fitted Half Top (Black&White)')
    assert styles._bracket_drop(color) == ' '
    assert styles._identity_marks(text) == {('set', '2pack')}
    assert styles._identity_marks('Boni fleece half zip-up (W)') == {('gender', 'women')}
    assert styles._identity_marks('Boni fleece half zip-up (W)', cap=True) == set()
    assert styles.norm('Boni fleece half zip-up_ dry pink') == 'boni fleece half zip up dry pink'
    assert styles.norm(' _ ') == ''


def test_style_loose_name_drops_pack_but_build_separates_single_item():
    # 비교용 이름은 짧게 만들고, 원문에서 읽은 구성 표지로 낱장과 묶음의 병합을 막아요.
    pack_name = '[2PACK] Fitted Half Top (Black&White)'
    assert styles._bracket_drop(names.BRACKET.match(pack_name)) == ' '
    assert styles.loose(pack_name) == styles.loose('Fitted Half Top (Black)')
    common = {'brand_slug': 'aakam', 'category': 'Tops', 'price': '50000'}
    rows = [
        dict(common, name=pack_name, product_no='574', source_url='pack'),
        dict(common, name='Fitted Half Top (Black)', product_no='single', source_url='single'),
    ]
    records, _, _ = styles.build(rows)
    assert records[0]['style_id'] != records[1]['style_id']


def test_name_tokens_handle_whole_markers_and_outer_edges():
    # arend 932의 [2차]와 aakam 574의 [2PACK].
    assert names.token_text('  ＢＬＡＣＫ　 Ｍ ') == 'black m'
    assert names.token_text('  ') == ''
    assert names.token_class('2차') == 'status'
    assert names.token_class('2PACK') == 'set'
    assert names.token_class('Black&White') == ''
    assert names.strip_noise('[2차]Boni fleece half zip-up_purple') == 'Boni fleece half zip-up_purple'
    assert names.strip_noise('[2PACK] Fitted Half Top (Black&White)') == '[2PACK] Fitted Half Top (Black&White)'
    assert names.strip_noise('[2차]') == '[2차]'
    assert names.strip_noise(None) == ''


def test_model_body_is_separate_from_the_garment_table():
    # as-if-calie 1961의 모델 몸 치수와 One size 실측 일부.
    body = 'Height 178cm Bust 83cm Waist 61cm Hips 89cm'
    garment = 'One size Waist 32cm'
    text = body + '\n' + garment
    assert [pairs for _, _, _, pairs in model.model_runs(text)] == [
        [('가슴', 83), ('허리', 61), ('엉덩이', 89)],
    ]
    assert list(model.model_runs('Height 174cm\nBust 31inch')) == []  # artid 933 부분 OCR
    assert list(model.model_runs(garment)) == []
    assert model.blank_model_runs(text) == ' ' * len(body) + '\n' + garment
    assert model.blank_model_runs(garment) == garment
    assert model.model_grid_header(['Model', 'Height', 'Bust', 'Waist', 'Hips'])
    assert not model.model_grid_header(['Size', 'Height', 'Bust', 'Waist', 'Hips'])
    assert not model.model_grid_header(['Model', 'Height', 'Bust', 'Chest'])


def test_export_price_fallbacks():
    # kirsh 윈드브레이커의 실제 할인가와 as-if-calie 542 실판매 기록.
    discounted = {'price': '159000', 'sale_price': '30000', 'list_price': '159000'}
    assert export.sale_ok(discounted)
    assert export.sell_price(discounted) == 30000
    assert export.list_ok(discounted)
    assert export._num('127200.0') == 127200
    assert export._num('USD 127,200') == 0
    assert not export.sale_ok({'sale_price': '0'})
    assert export.sell_price({}) == 0
    bad_list = {'price': '590000', 'list_price': '899016453'}  # thug-club 검수 사례
    assert export.sell_price(bad_list) == 590000
    assert not export.list_ok(bad_list)
    assert export.list_ok({'price': '590000', 'list_price': '2950000'})
    assert not export.list_ok({'price': '590000', 'list_price': '2950001'})


def test_export_size_rank_and_order_tolerance():
    # alyss 350의 M/L/XL과 arend 932의 색만 있는 옵션.
    assert export._size_rank('M') < export._size_rank('L') < export._size_rank('XL')
    assert export._size_rank('purple') is None
    assert export._ascending([62, 64, 66])
    assert export._ascending([64, 63])
    assert not export._ascending([64, 62.9])


def test_export_material_axes_and_main_shell():
    # loeil 5353의 아크릴 니트, supaik 113의 나일론/코튼, as-if-calie 542의 안감.
    acrylic = [{'p': '', 'v': [['아크릴', 100]]}]
    assert export.split_material({'material': ['니트']}, {'name': '미니멀 썸머 반팔 니트'}, acrylic) == {
        'material': ['니트'], 'fabric': ['니트'], 'fiber': ['아크릴'],
    }
    assert export.split_material({'material': ['데님', '기모']}, {}, None) == {
        'material': ['데님', '기모'], 'fabric': ['데님'], 'finish': ['기모'],
    }
    assert export.split_material({}, {}, None) == {}
    lining = {'p': '안감', 'v': [['폴리에스터', 100]]}
    main = {'p': '', 'v': [['나일론', 55], ['코튼', 45]]}
    assert export.shell_top([lining, main]) == '나일론'
    assert export.shell_top([lining]) == ''


def test_verify_latest_rows_ignores_logs_and_unreadable_lines(tmp_path, monkeypatch):
    # arend 932·933 저장 행에서 상품명과 번호만 남겨 중복 저장을 재현해요.
    monkeypatch.setattr(verify, 'DATA', tmp_path)
    crawl_dir = tmp_path / 'crawl'
    crawl_dir.mkdir()
    first = {'product_no': 932, 'name': 'Boni fleece half zip-up_purple'}
    latest = {**first, 'name': '[2차]Boni fleece half zip-up_purple'}
    sibling = {'product_no': 933, 'name': 'Boni fleece half zip-up_ dry pink'}
    lines = [json.dumps(first), '{', json.dumps(sibling), json.dumps(latest)]
    (crawl_dir / 'arend.jsonl').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (crawl_dir / '_failures_arend.jsonl').write_text(json.dumps(first) + '\n', encoding='utf-8')
    assert list(verify.latest_rows()) == [('arend', latest), ('arend', sibling)]


def test_verify_reports_implausible_measures_and_ignores_soldout(tmp_path, monkeypatch, capsys):
    # foeto 583의 치마 표를 줄여 쓰고 총장 한 칸만 범위 밖으로 바꿔요.
    monkeypatch.setattr(verify, 'DATA', tmp_path)
    monkeypatch.setattr(sys, 'argv', ['verify_data.py', '--show', '0'])
    row = {'product_no': 583, 'source_url': '/583', 'name': 'Silling pants skirt set - charcoal [2nd]',
           'category_names': ['SKIRT'], 'image_url': 'photo.jpg', 'price': 147000}
    sold = {**row, 'product_no': 584, 'source_url': '/584', 'soldout': True, 'image_url': ''}
    crawl_dir = tmp_path / 'crawl'
    crawl_dir.mkdir()
    (crawl_dir / 'foeto.jsonl').write_text(json.dumps(row) + '\n' + json.dumps(sold) + '\n', encoding='utf-8')
    (tmp_path / 'product_tags_full.json').write_text('{}', encoding='utf-8')
    target = tmp_path / 'product_sizes.json'
    sizes = {'총장': [32, 33, 34], '허리': [34, 36, 38]}
    target.write_text(json.dumps({'/583': {'sizes': sizes}}), encoding='utf-8')
    verify.main()
    out = capsys.readouterr().out
    assert '판매중 1건 검사' in out
    assert '합계 0건' in out
    sizes['총장'][-1] = 176
    target.write_text(json.dumps({'/583': {'sizes': sizes}}), encoding='utf-8')
    verify.main()
    out = capsys.readouterr().out
    assert '사이즈 값이 범위 밖: 1건' in out
    assert '한 라벨 안에서 값이 1.6배 넘게 벌어짐: 1건' in out
    assert '합계 2건' in out
