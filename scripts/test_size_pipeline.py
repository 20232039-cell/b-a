"""사이즈 행·라벨·단위 회귀 검사. data/에는 쓰지 않는다."""
import io
import unittest
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from bs4 import BeautifulSoup

import crawl_cafe24 as crawl
import size_from_ocr as size


class SizePipelineTest(unittest.TestCase):
    def test_grid_rows_keeps_number_and_letter_sizes(self):
        table = ["SIZE | 0(XS) | 1(S) | 2(M) | 3(L)",
                 "어깨-소매길이 (Raglan Sleeve) | 76 | 77.5 | 79 | 80.5",
                 "가슴단면 (Chest) | 58 | 60 | 62 | 64"]
        names, values = size.parse_grid_rows(table)
        self.assertEqual(names, ["0(XS)", "1(S)", "2(M)", "3(L)"])
        self.assertEqual(values, {"화장": [76, 77.5, 79, 80.5], "가슴": [58, 60, 62, 64]})

    def test_waist_range_repairs_shift_only_with_matching_guide_and_options(self):
        header = "SIZE WAIST THIGH HEM (f)RISE (b)RISE LENGTH"
        rows = "2 38-48 42 36 40 52 69\n3 40-50 43 37 41 53 71"
        guide = f"{header}\n{rows}"
        raw = {"_names": ["2", "40"], "waist": [42, 50], "thigh": [36, 43],
               "hem": [40, 37], "length": [3, 71]}
        repaired = size.repair_waist_range_table(raw, f"{guide}\n{guide}", guide, ["3", "2"])
        self.assertEqual(repaired, {"_names": ["2", "3"], "_ranges": {"허리": [[38, 48], [40, 50]]},
                                    "허벅지": [42, 43], "밑단": [36, 37], "밑위": [40, 41],
                                    "뒤밑위": [52, 53], "총장": [69, 71]})
        self.assertIs(size.repair_waist_range_table(raw, guide, guide, ["2"]), raw)
        self.assertIs(size.repair_waist_range_table(raw, guide, guide.replace("71", "72"), ["2", "3"]), raw)
        unshifted = {**raw, "length": [69, 71]}
        self.assertIs(size.repair_waist_range_table(unshifted, guide, guide, ["2", "3"]), unshifted)

    def test_flat_notice_protects_matching_hip(self):
        image_text = ("사이즈 허리 힙 허벅지 밑위 밑단 총길이\n"
                      "6 33 74 47 42 44 64\nM 35 76 48 43 45 66\nL 37 78 49 44 46 68\n"
                      "*사이즈는 단면 기준이며, 측정방법과 위치에 따라 오차가 발생할 수 있습니다.")
        st = {"허리": [33, 35, 37], "엉덩이": [74, 76, 78], "허벅지": [47, 48, 49],
              "밑위": [42, 43, 44], "밑단": [44, 45, 46], "총장": [64, 66, 68]}
        flat = size.corroborated_flat_values(st, image_text)
        self.assertEqual(flat, {"엉덩이": {74, 76, 78}})
        out = {"상품": {"source": "html", "sizes": st}}
        self.assertFalse(size.unit_guard(out, {"상품": flat}))
        self.assertEqual(size.corroborated_flat_values(st, image_text.replace("힙", "힙둘레")), {})
        self.assertEqual(size.corroborated_flat_values(st, "다른 제품의 사이즈는 단면 기준이며"), {})

    def test_inch_value_leaves_named_size_in_place(self):
        st = {"_names": ["S", "M", "L", "XL"], "밑위": [13, 32, 33, 34]}
        self.assertEqual(size.normalize_html(st)["밑위"], [None, 32, 33, 34])
        self.assertEqual(size.drop_inches({"가슴": [59.0, "23.2"]}), {"가슴": [59.0]})
        broken = {"_names": ["48", "6", "5"], "chest": [53, 50, 19.5]}
        self.assertEqual(size.drop_inches(broken)["chest"], [53, 50])

    def test_fill_gaps_requires_comparable_values(self):
        sizes = {"총장": [60, None], "가슴": [50, None]}
        candidate = {"총장": [None, 61], "가슴": [None, 51], "어깨": [45, 46]}
        self.assertEqual(size.fill_gaps(sizes, [candidate]), sizes)
        candidate["가슴"][0] = 50
        self.assertEqual(size.fill_gaps(sizes, [candidate]), {**sizes, "어깨": [45, 46]})

    def match_sizes(self, names, opts, cols=None, full_opts=None):
        cols = cols if cols is not None else len(names)
        out = {'u': {'size_names': names, 'sizes': {'총장': list(range(60, 60 + cols))}}}
        size.add_size_keys(out, {'u': {'options': ' | '.join(opts)}},
                           {'u': full_opts} if full_opts else {})
        return out['u']['size_keys'], out['u']['size_match']

    def test_explicit_size_labels_keep_columns_with_reversed_options(self):
        self.assertEqual(self.match_sizes(['SW (여성)', '• 2(M)', '\ufeff01 / SMALL', 'XL (105)', '2XL (110)'],
                                         ['2XL', 'XL', 'S', 'MEDIUM', 'SW (여성)']),
                         (['SW(여성)', 'M', 'S', 'XL', 'XXL'], '같음'))
        self.assertEqual(self.match_sizes(['Short.ver', 'O/S'], ['ONE SIZE', 'SHORT.ver']),
                         (['SHORT.VER', 'FREE'], '같음'))
        self.assertEqual(self.match_sizes(['1.5', '1'], ['1(S)', '1.5(M)']),
                         (['M', 'S'], '같음'))
        self.assertEqual(self.match_sizes(['III', 'II'], ['II (30)', 'III (32)']),
                         (['32', '30'], '같음'))
        self.assertEqual(self.match_sizes(['XS (여성)', 'SW (여성)', 'XL (105)', '2XL (110)'],
                                         ['XS (여성)', 'SW (여성)', 'XL', '2XL']),
                         (['XS', 'SW(여성)', 'XL', 'XXL'], '같음'))

    def test_distinct_number_and_length_options_block_order_matching(self):
        self.assertEqual(self.match_sizes(['44', '46'], ['BLACK', '46', '48']),
                         (['44', '46'], '모름'))
        self.assertEqual(self.match_sizes(['1', '2'], ['001', '003']),
                         (['1', '2'], '모름'))
        self.assertEqual(self.match_sizes([], ['Standard-S', 'Standard-M', 'Long-S', 'Long-M'], cols=2),
                         ([None, None], '모름'))

    def test_duplicate_number_requires_all_labels_in_store_note(self):
        names = ["1 size 95", "2 size 100", "3 size 105", "3 size 110"]
        rows = {"u": {"brand_slug": "rough-side", "options": "1 | 2 | 3 | 4"}}
        for suffix, expected in [("", "모름"), (" / 110(4사이즈)", "같음")]:
            out = {"u": {"size_names": names, "sizes": {"총장": [64, 66, 68, 70]}}}
            size.add_size_keys(out, rows, {}, {"u": "95(1사이즈) / 100(2사이즈) / 105(3사이즈)" + suffix})
            self.assertEqual(out["u"]["size_match"], expected)
            if expected == "같음":
                self.assertEqual(out["u"]["size_keys"], ["1", "2", "3", "4"])

    def test_size_system_mapping_requires_product_text_and_matching_measurements(self):
        def run(text):
            out = {'u': {'size_names': ['66', '55'], 'sizes': {'총장': [62, 60], '가슴': [52, 50]}}}
            size.add_size_keys(out, {'u': {'options': 'S | M'}}, {}, {'u': text})
            return out['u']['size_keys'], out['u']['size_match']
        text = 'S (55) 가슴 50 / 총장 60 M (66) 가슴 52 / 총장 62'
        self.assertEqual(run(text), (['M', 'S'], '같음'))
        self.assertNotEqual(run('S (55) 가슴 55 / 총장 61 M (66) 가슴 58 / 총장 68')[1], '같음')
        self.assertNotEqual(run('모델 착용 M (66) 그리고 S (55)')[1], '같음')
        self.assertNotEqual(run('')[1], '같음')

    def test_number_suffixes_and_uni(self):
        for opts in [['1번', '2번'], ['UNI 1', 'UNI 2'], ['1사이즈', '2사이즈']]:
            with self.subTest(opts=opts):
                self.assertEqual(self.match_sizes(['1', '2'], opts), (['1', '2'], '같음'))
        self.assertEqual(self.match_sizes(['1시이즈', '2사이즈'], ['1번', '2번']), (['1', '2'], '같음'))

    def test_color_number_size_and_typo(self):
        opts = ['black 1 size', 'black 2size', 'dust charcoal 1size', 'dust charcoal 2ize']
        self.assertEqual(self.match_sizes(['1', '2'], opts), (['1', '2'], '같음'))
        self.assertEqual(self.match_sizes(['1', '2'], ['빈티지 블랙 1size', '빈티지 블랙 2size']),
                         (['1', '2'], '같음'))
        self.assertEqual(self.match_sizes(['1', '2'], ['Black 1', 'black 2']), (['1', '2'], '같음'))

    def test_gender_keeps_same_number_separate(self):
        names = ['MAN SIZE 1', 'WOMAN SIZE 1']
        self.assertEqual(self.match_sizes(names, ['WOMEN 1SIZE', 'MEN 1SIZE']),
                         (['MEN-1', 'WOMEN-1'], '같음'))
        self.assertEqual(self.match_sizes(['1', '2'], ['WOMEN 1', 'UNISEX 2']),
                         (['WOMEN-1', 'UNISEX-2'], '같음'))
        self.assertEqual(self.match_sizes(['1번', '2번'], ['MEN 1SIZE', 'WOMEN 1SIZE'])[1], '모름')

    def test_length_variants_follow_table_order(self):
        names = ['S original', 'S long', 'M original', 'M long']
        opts = ['m_LONG', 'original-S', 'm-original', 'LONG_s']
        self.assertEqual(self.match_sizes(names, opts),
                         (['S-ORIGINAL', 'S-LONG', 'M-ORIGINAL', 'M-LONG'], '같음'))
        self.assertNotEqual(size.size_key('S original'), size.size_key('S long'))
        self.assertEqual(size.size_aliases('M_long'), ['M-LONG'])
        self.assertEqual(self.match_sizes(['original', 'long'], ['FREE_original', 'FREE_long', 'BLACK']),
                         (['FREE-ORIGINAL', 'FREE-LONG'], '같음'))

    def test_separate_waist_and_length_options(self):
        names = ['W28 / L30', 'W30 / L30', 'W28 / L32', 'W30 / L32']
        opts = ['W28', 'W30', 'L30 [10/30 예약 출고]', 'L32']
        self.assertEqual(self.match_sizes(names, opts),
                         (['W28/L30', 'W30/L30', 'W28/L32', 'W30/L32'], '같음'))
        self.assertNotIn('L30', size.size_aliases('W28 / L30'))
        self.assertEqual(self.match_sizes(names[:-1], opts)[1], '모름')
        self.assertEqual(self.match_sizes([names[0], names[0], *names[2:]], opts)[1], '모름')

    def test_parenthesized_color_codes_are_not_sizes(self):
        for color in ['(39)Ivory', '(85)Brown', '(88)Lavender', '(31)Light Yellow']:
            with self.subTest(color=color):
                self.assertEqual(size.size_aliases(color), [])
                self.assertEqual(size._opt_keys(color), set())
        self.assertEqual(size.size_aliases('S(085)'), ['S', '85'])
        self.assertEqual(self.match_sizes(['S(085)', 'M(088)'],
                                        ['S(085)', 'M(088)', '(39)Ivory', '(85)Brown']),
                         (['S', 'M'], '같음'))
        self.assertEqual(self.match_sizes(['64', '67', '70'], ['064', '067', '070', '(67)Brown']),
                         (['64', '67', '70'], '같음'))

    def test_spelled_sizes_with_body_ranges(self):
        self.assertEqual(size.size_key('MEDIUM(95-100)'), 'M')
        self.assertEqual(size.size_key('LARGE(105-110)'), 'L')
        self.assertEqual(self.match_sizes(['M', 'L'], ['MEDIUM(95-100)', 'LARGE(105-110)']),
                         (['M', 'L'], '같음'))

    def test_padded_numeric_codes_use_rank(self):
        self.assertEqual(self.match_sizes(['1', '2'], ['000', '001']), (['000', '001'], '차례로'))
        self.assertEqual(self.match_sizes(['1', '2'], ['001', '000'])[1], '모름')
        self.assertEqual(self.match_sizes(['1', '2'], ['000', '003', '004'])[1], '모름')
        self.assertEqual(size._opt_rank('000'), 100)
        self.assertEqual(size._opt_rank('001'), 101)

    def test_color_alpha_sizes_and_stock(self):
        for opts in [['BLUE-S', 'IVORY-M'], ['네이비 S', '베이지 M'],
                     ['SMALL - Only 2 left', 'MEDIUM - Only 1 left']]:
            with self.subTest(opts=opts):
                self.assertEqual(self.match_sizes(['S', 'M'], opts), (['S', 'M'], '같음'))
        self.assertEqual(size.size_key('CARDIGAN S'), None)
        self.assertIn('M', size._opt_keys('NAVY-M'))

    def test_large_sizes_and_zipper_options(self):
        names = ['M', 'L', 'XL', '2XL']
        self.assertEqual(self.match_sizes(names, ['M', 'L', 'XL', 'XXL']),
                         (['M', 'L', 'XL', 'XXL'], '같음'))
        self.assertEqual(size.size_key('2X-LARGE'), 'XXL')
        self.assertEqual(size.size_key('2XL 엔틱지퍼 (+KRW 50,000)'), 'XXL')

    def test_korean_length_and_color_length_variants(self):
        self.assertEqual(self.match_sizes(['SHORT', 'LONG'], ['숏', '롱', '블랙']),
                         (['SHORT', 'LONG'], '같음'))
        self.assertEqual(self.match_sizes(['S short', 'S long'], ['mustard-s-short', 'mustard-s-long']),
                         (['S-SHORT', 'S-LONG'], '같음'))

    def test_expansion_rejects_ambiguity_and_bad_names(self):
        self.assertEqual(self.match_sizes(['1번', '2번'], ['1(S)', '1(M)', '2(L)'])[1], '모름')
        self.assertEqual(self.match_sizes(['1번', '1size'], ['1(S)', '2(M)'])[1], '모름')
        self.assertEqual(self.match_sizes(None, ['1번', '2번'], cols=2)[1], '모름')
        self.assertEqual(self.match_sizes(['1번'], ['1번', '2번'], cols=2)[1], '모름')
        self.assertEqual(self.match_sizes(['1번', None], ['1번', '2번'])[1], '모름')
        self.assertEqual(self.match_sizes(['1번', '2번'], ['1번', '2번', '3번'], cols=3)[1], '모름')
        self.assertEqual(self.match_sizes(['0', '4', '2', '3'], ['0번', '1번', '2번', '3번'])[1], '모름')
        self.assertEqual(self.match_sizes(['XS', '68', 'M', 'L', 'XL', '2XL'],
                                        ['XS', 'S', 'M', 'L', 'XL', '2XL'])[1], '모름')

    def test_existing_matches_and_full_options_are_preserved(self):
        # 기존 키는 넓은 별칭의 정규화로 바꾸지 않는다.
        self.assertEqual(self.match_sizes(['S_original', 'M_original'], ['S_original', 'M_original']),
                         (['S', 'M'], '같음'))
        self.assertEqual(self.match_sizes(['A1', 'A2'], ['A1', 'A2']), (['A1', 'A2'], '같음'))
        self.assertEqual(self.match_sizes(['1', '2'], ['1번'], full_opts=['1번', '2번']),
                         (['1', '2'], '같음'))

    def test_dunst_zero_options_keep_all_rows(self):
        html = '''<div>XS_총장62 어깨46 가슴49 팔길이19<br>
        S_총장64 어깨48 가슴52 팔길이20.5<br>M_총장69 어깨50 가슴55 팔길이22<br>
        L_총장71 어깨52 가슴58 팔길이23.5<br>XL_총장73 어깨54 가슴61 팔길이25<br>
        XXL_총장75.5 어깨56.5 가슴64 팔길이26.5</div>'''
        raw = crawl.extract_size_any(html)
        names = ['XS', 'S', 'M', 'L', 'XL', 'XXL']
        self.assertEqual(raw['_names'], names)
        out = {'u': {'size_names': raw['_names'], 'sizes': size.normalize_html(raw)}}
        size.trim_unsold_sizes(out, {'u': {'brand_slug': 'dunst'}},
                               {'u': ['0XS', '00S', '00M', '00L', '0XL', 'XXL']})
        self.assertEqual(out['u']['size_names'], names)
        self.assertEqual(out['u']['sizes']['총장'], [62, 64, 69, 71, 73, 75.5])
        size.trim_unsold_sizes(out, {'u': {'brand_slug': 'dunst'}}, {'u': ['00M', '00L']})
        self.assertEqual(out['u']['size_names'], ['M', 'L'])
        self.assertEqual(size._opt_keys('30L'), {'30L'})

    def test_aeae_parenthesized_zero_and_breaks(self):
        html = '''<div>SHOULDER / CHEST / SLEEVE / LENGTH (cm)<br>
        (0) : 49 / 54 / 20 / 69<br>(1) : 51 / 57 / 21 / 71.5<br>
        (2) : 54 / 61 / 22 / 73<br></div><p>PAYMENT INFO</p>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['0', '1', '2'])
        self.assertEqual(raw['length'], [69, 71.5, 73])
        self.assertEqual(size.normalize_html(raw)['어깨'], [49, 51, 54])

    def test_badblood_size_guide_precedes_details(self):
        html = '''<ul><li><a>Details</a><ol class="tab_wrap">
        SIZE (총장 / 허리 단면 / 밑단)<br>XS l 102cm / 31cm / 33cm<br>
        S l 107cm / 34cm / 34cm</ol></li>
        <li><a>Size Guide</a><ol class="tab_wrap">SIZE (총장 / 허리 단면 / 밑단)<br>
        XXS l 100cm / 33cm / 30cm<br>XS l 105cm / 35cm / 31cm<br>
        S l 109cm / 38cm / 32cm<br>M l 112cm / 40cm / 33cm</ol></li></ul>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['XXS', 'XS', 'S', 'M'])
        self.assertEqual(raw['총장'], [100, 105, 109, 112])
        full = '<title>팬츠</title><script>var product_price = "100000";</script>' + html
        product = crawl.parse_detail(full, 'https://example.com/product/detail.html?product_no=34',
                                     crawl.Shop('badblood', 'https://example.com', ''))
        self.assertEqual(product['size_table'], raw)

    def test_badblood_decimal_space_keeps_last_row(self):
        html = '''<div>SIZE (총장 / 허리 / 힙 / 밑위 / 허벅지 / 밑단)<br>
        1 l 109 / 30 / 41 / 20 / 26.5 / 26<br>3 l 109 / 30.5 / 41.5 / 21 / 27 / 26.5<br>
        5 l 110 / 31 / 42 / 22 / 27.5 / 27<br>7 l 110 / 31.5 / 42 .5 / 22.5 / 28.5 / 28
        </div><p>MODEL INFO 9 l 180 / 70 / 90 / 30 / 40 / 20</p>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['1', '3', '5', '7'])
        self.assertEqual(raw['힙'], [41, 41.5, 42, 42.5])
        self.assertIsNone(crawl._table_number('42 5'))
        self.assertIsNone(crawl._table_number('42.5 / 43'))

    def test_badblood_glued_m_typo_keeps_row(self):
        txt = ('Size Guide SIZE (총장 / 어깨 너비 / 소매 길이 / 가슴 단면 / 밑단) S | 57 cm / 37cm / 62cm / 43cm / 39cm '
               'M | 63 cm / 44cm / 64cm / 50cm / 41cm L | 66 cm / 46cm / 65m / 53cm / 44cm SIZE TIP')
        raw = crawl.extract_size_any(txt)
        self.assertEqual(raw['_names'], ['S', 'M', 'L'])
        self.assertEqual(raw['소매길이'], [62, 64, 65])
        raw = crawl.extract_size_any(txt.replace('66 cm', '66 m'))
        self.assertEqual(raw['총장'], [57, 63, 66])
        txt = ('SIZE (총장 / 허리 단면 / 밑위) S l 109cm / 38cm / 35cm M l 112cm / 40cm / 36cmL l 113cm / 43cm / 37cm '
               '* 본 상품은')
        self.assertEqual(crawl.extract_size_any(txt)['_names'], ['S', 'M', 'L'])

    def test_badblood_split_number_and_missing_separator(self):
        html = '''<li><a>Size Guide</a><ol class="tab_wrap"><p>SIZE (총장 / 허리 단면 / 밑위)<br>
        XS l 104cm / 31cm / 20cm<br>S l 1<span style="color: red">05cm / 33cm / 21cm</span><br>
        M 106cm / 35cm / 22cm<br></p></ol></li>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['XS', 'S', 'M'])
        self.assertEqual(raw['총장'], [104, 105, 106])

    def test_badblood_rejected_hip_cell_keeps_size_position(self):
        html = '''SIZE (총장 / 허리 단면 / 엉덩이 단면 / 밑단)<br>
        XS l 21cm / 32cm / 28cm / 6cm<br>S l 22cm / 34cm / 30cm / 6cm<br>
        M l 23cm / 36cm / 32cm / 6cm'''
        raw = crawl.extract_size_any(html)
        cols = size.normalize_html(raw)
        self.assertEqual(raw['_names'], ['XS', 'S', 'M'])
        self.assertEqual(cols['허리'], [32, 34, 36])
        self.assertNotIn('엉덩이', cols)       # 범위 밖 칸이 있는 축은 통째로 뺀다 — M 행을 지킨다
        self.assertEqual(size.column_count(cols, len(raw['_names'])), 3)

    def test_anotheroffice_set_keeps_lower_part(self):
        html = '''<div data-name="size-guide"><table><tr><td>Size(자켓)</td>
        <td>총길이</td><td>어깨</td><td>가슴</td><td>소매</td></tr>
        <tr><td>01</td><td>74.5</td><td>46</td><td>56.5</td><td>61.5</td></tr>
        <tr><td>02</td><td>76</td><td>48</td><td>58.5</td><td>62.5</td></tr></table>
        <table><tr><td>Size(팬츠)</td><td>총길이</td><td>허리</td><td>허벅지</td><td>밑위</td></tr>
        <tr><td>00</td><td>104</td><td>38.5</td><td>35</td><td>32.5</td></tr>
        <tr><td>01</td><td>105.5</td><td>40.5</td><td>36</td><td>33</td></tr>
        <tr><td>02</td><td>107</td><td>42.5</td><td>37.5</td><td>33.5</td></tr></table></div>'''
        raw = crawl.extract_size_any(html + html)
        self.assertEqual(raw['_names'], ['01', '02'])
        self.assertEqual(len(raw['_parts']), 1)
        low = size.html_low_part(raw['_parts'], 'anotheroffice', None, None)
        self.assertEqual(low['part'], '하의')
        self.assertEqual(low['size_names'], ['00', '01', '02'])
        self.assertEqual(low['sizes']['총장'], [104, 105.5, 107])
        separated = html.replace('<table><tr><td>Size(팬츠)', '</div><div><table><tr><td>Size(팬츠)')
        self.assertNotIn('_parts', crawl.extract_size_any(separated))

    def test_suare_set_preserves_waist_ranges(self):
        html = '''<div><table><tr><td>사이즈</td><td>M</td><td>L</td><td>XL</td></tr>
        <tr><td>어깨</td><td>45</td><td>46</td><td>47</td></tr>
        <tr><td>가슴</td><td>53</td><td>55</td><td>58</td></tr>
        <tr><td>허리</td><td>-</td><td>-</td><td>-</td></tr></table>
        <table><tr><td>사이즈</td><td>S</td><td>M</td><td>L</td><td>XL</td></tr>
        <tr><td>허리</td><td>33-42</td><td>35.5-44.5</td><td>38.5-47</td><td>40.5-49.5</td></tr>
        <tr><td>허벅지</td><td>29.5</td><td>30</td><td>30.5</td><td>31</td></tr>
        <tr><td>밑위</td><td>25</td><td>26</td><td>27</td><td>28</td></tr>
        <tr><td>총기장</td><td>91</td><td>92</td><td>93</td><td>94</td></tr></table></div>'''
        raw = crawl.extract_size_any(html)
        low = size.html_low_part(raw['_parts'], 'suare', None, None)
        self.assertEqual(raw['_names'], ['M', 'L', 'XL'])
        self.assertEqual(low['size_names'], ['S', 'M', 'L', 'XL'])
        self.assertEqual(low['ranges']['허리'], [[33, 42], [35.5, 44.5], [38.5, 47], [40.5, 49.5]])
        self.assertNotIn('허리', low['sizes'])

    def test_gender_tables_keep_both_mediums(self):
        html = '''<div><div id="contents-size"><table>
        <tr><td>Women Size</td><td>XS</td><td>S</td><td>M</td></tr>
        <tr><td>총장</td><td>62.5</td><td>64.5</td><td>66</td></tr>
        <tr><td>가슴</td><td>53.5</td><td>56</td><td>58</td></tr></table></div>
        <div id="contents-size"><table><tr><td>Men Size</td><td>M</td><td>L</td><td>XL</td></tr>
        <tr><td>총장</td><td>66.5</td><td>68.5</td><td>70.5</td></tr>
        <tr><td>가슴</td><td>58.5</td><td>61</td><td>63.5</td></tr></table></div></div>'''
        raw = crawl.extract_size_any(html + html)
        self.assertEqual(raw['_names'], ['Women-XS', 'Women-S', 'Women-M', 'Men-M', 'Men-L', 'Men-XL'])
        self.assertEqual(size.normalize_html(raw)['총장'], [62.5, 64.5, 66, 66.5, 68.5, 70.5])

    def test_length_tables_keep_both_groups(self):
        html = '''<div><table><tr><td>Size(30L)</td><td>총길이</td><td>허리</td></tr>
        <tr><td>01</td><td>103</td><td>40.5</td></tr><tr><td>02</td><td>103</td><td>42.5</td></tr></table>
        <table><tr><td>Size(32L)</td><td>총길이</td><td>허리</td></tr>
        <tr><td>01</td><td>107</td><td>40.5</td></tr><tr><td>02</td><td>107</td><td>42.5</td></tr></table></div>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['30L-01', '30L-02', '32L-01', '32L-02'])
        self.assertEqual(raw['총길이'], [103, 103, 107, 107])
        self.assertEqual(size.normalize_html(raw)['허리'], [40.5, 42.5, 40.5, 42.5])
        plain = html.replace('Size(30L)', 'Size').replace('Size(32L)', 'Size')
        self.assertEqual(crawl.extract_size_any(plain)['_names'], ['01', '02'])

    def test_length_rows_keep_blank_position(self):
        html = '''<table><tr><td>Size</td><td>44(0)</td><td>55(1)</td><td>66(2)</td></tr>
        <tr><td>총장 (Short)</td><td>96.3</td><td>97.6</td><td>98.9</td></tr>
        <tr><td>총장 (Original)</td><td>100.3</td><td>101.6</td><td>102.9</td></tr>
        <tr><td>총장 (Long)</td><td>-</td><td>106.6</td><td>107.9</td></tr>
        <tr><td>허리단면</td><td>33.6</td><td>36.2</td><td>38.7</td></tr></table>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'][6:], ['Long-44(0)', 'Long-55(1)', 'Long-66(2)'])
        self.assertEqual(size.normalize_html(raw)['총장'],
                         [96.3, 97.6, 98.9, 100.3, 101.6, 102.9, None, 106.6, 107.9])
        self.assertEqual(size.normalize_html(raw)['허리'], [33.6, 36.2, 38.7] * 3)

        # 이전 파서는 빈 칸을 지웠고, 갱신 판정은 총장 세 행을 세 라벨로 셌다.
        old = crawl._extract_size_table_node(BeautifulSoup(html, 'lxml').table)
        old['총장long'] = [106.6, 107.9]
        self.assertTrue(crawl.table_is_better(raw, old))
        self.assertFalse(crawl.table_is_better(old, raw))

    def flexible_set_html(self, garment):
        # 실제 Size(팬츠-30L)/Size(슬랙스-30L) 머리와 서로 다른 행 수.
        html = '''<table><tr><td>Size(자켓)</td><td>총길이</td><td>어깨</td><td>가슴</td><td>소매</td></tr>
        <tr><td>01</td><td>74.5</td><td>46</td><td>56.5</td><td>61.5</td></tr>
        <tr><td>02</td><td>76</td><td>48</td><td>58.5</td><td>62.5</td></tr>
        <tr><td>03</td><td>77.5</td><td>50</td><td>60.5</td><td>63.5</td></tr></table>'''
        for length, values in [('30L', [103, 103, 104, 104]), ('32L', [107, 107, 108])]:
            html += f'''<table><tr><td>Size({garment}-{length})</td><td>총길이</td><td>허리</td>
            <td>엉덩이</td><td>허벅지</td><td>밑위</td><td>밑단</td></tr>'''
            for i, total in enumerate(values):
                html += (f'<tr><td>0{i + 1}</td><td>{total}</td><td>{40.5 + i * 2}</td>'
                         f'<td>{58.5 + i * 2}</td><td>{36 + i}</td><td>{33 + i * .5}</td>'
                         f'<td>{24.5 + i * .5}</td></tr>')
            html += '</table>'
        return f'<div data-name="size-guide">{html}</div>'

    def test_set_with_two_lower_lengths_survives_refetch(self):
        import refetch_sizes
        from weekly_update import load_rows

        for garment in ['팬츠', '슬랙스']:
            with self.subTest(garment=garment), tempfile.TemporaryDirectory() as tmp:
                html = self.flexible_set_html(garment)
                old = crawl._extract_size_table_node(BeautifulSoup(html, 'lxml').find_all('table')[1])
                raw = crawl.extract_size_any(html + html)
                self.assertEqual(raw['_names'], ['01', '02', '03'])
                low = size.html_low_part(raw['_parts'], 'anotheroffice', None, None)
                self.assertEqual(low['size_names'], ['30L-01', '30L-02', '30L-03', '30L-04',
                                                     '32L-01', '32L-02', '32L-03'])
                self.assertEqual(low['sizes']['총장'], [103, 103, 104, 104, 107, 107, 108])
                self.assertEqual(low['sizes']['허리'], [40.5, 42.5, 44.5, 46.5, 40.5, 42.5, 44.5])
                self.assertTrue(crawl.table_is_better(raw, old))
                self.assertFalse(crawl.table_is_better(old, raw))
                root = Path(tmp)
                path = root / 'anotheroffice.jsonl'
                url = 'https://example.com/product/detail.html?product_no=1950'
                http = Mock()
                http.get.return_value = SimpleNamespace(status_code=200, url=url, text=html + html)
                for out_dir in [None, root / 'parts']:
                    path.write_text(json.dumps({'product_no': 1950, 'price': 100000,
                                                'source_url': url, 'size_table': old}))
                    with patch.object(crawl, 'CRAWL_DIR', root), patch.object(crawl, 'load_robots'):
                        stats = refetch_sizes.refetch(http, crawl.Shop('anotheroffice', 'https://example.com', ''),
                                                     False, lambda _: None, select='all', out_dir=out_dir)
                    self.assertEqual(stats['got'], 1)
                    saved = load_rows(out_dir / 'anotheroffice.0.jsonl' if out_dir else path)[1950]
                    self.assertEqual(saved['size_table'], raw)
                    self.assertEqual(saved['size_source'], 'html')

    def test_table_quality_keeps_existing_protections(self):
        named = {'총장': [70, 72], '가슴': [50, 52], '_names': ['S', 'M']}
        self.assertFalse(crawl.table_is_better({}, named))
        self.assertFalse(crawl.table_is_better({'총장': [70, 72], '_names': ['S', 'M']}, named))
        self.assertFalse(crawl.table_is_better({'총장': [70, 72], '가슴': [50, 52], '어깨': [40, 42]}, named))
        self.assertTrue(crawl.table_is_better({**named, '총장': [71, 73]}, named))

    def test_transposed_trailing_space_is_not_a_size(self):
        for extra in ['', '<td></td>']:
            html = f'''<table><tr><td>SIZE</td><td>S</td><td>M</td>{extra}</tr>
            <tr><td>총장</td><td>67.5</td><td>69.5</td><td></td></tr>
            <tr><td>가슴</td><td>59</td><td>61.5</td></tr></table>'''
            raw = crawl.extract_size_any(html)
            self.assertEqual(raw['_names'], ['S', 'M'])
            self.assertEqual(raw['총장'], [67.5, 69.5])
        html = '''<table><tr><td>SIZE</td><td>1</td><td>2</td><td>3</td></tr>
        <tr><td>총장</td><td>102</td><td>103</td><td>-</td></tr>
        <tr><td>허리</td><td>34</td><td>36</td><td>-</td></tr></table>'''
        self.assertEqual(crawl.extract_size_any(html)['_names'], ['1', '2'])

    def test_conversion_ranges_do_not_hide_measurements(self):
        html = '''<table><tr><td>Clothing</td><td>XS</td><td>S</td><td>M</td></tr>
        <tr><td>Bust (inch)</td><td>22</td><td>23</td><td>32-33</td></tr>
        <tr><td>Waist (inch)</td><td>21</td><td>23</td><td>32-33</td></tr></table>
        <table><tr><td>Size</td><td>Length</td><td>Chest</td><td>Hem</td></tr>
        <tr><td>1</td><td>36</td><td>30.5</td><td>21</td></tr>
        <tr><td>2</td><td>37</td><td>33</td><td>23</td></tr></table>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['1', '2'])
        self.assertEqual(raw['length'], [36, 37])

    def test_goodlifeworks_broken_list_cell(self):
        html = '''<div class="detail_table"><ul><li>사이즈(cm)</li><li>어깨</li><li>가슴</li><li>소매</li><li>총길이</li></ul>
        <ul><li>S</li><li>54</li><li>60</li><li class="row"61</li><li>62</li></ul>
        <ul><li>M</li><li>55</li><li>63</li><li>62</li><li>63.5</li></ul>
        <ul><li>L</li><li>56</li><li>66</li><li>54</li><li>65</li></ul></div>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['S', 'M', 'L'])
        self.assertEqual(raw['소매'], [61, 62, 54])
        self.assertEqual(crawl._repair_size_html('<li class="other"61</li>'), '<li class="other"61</li>')

    def test_belier_decimal_typo_keeps_lengths(self):
        html = '''<table><tr><td>사이즈</td><td>총장</td><td>밑단</td></tr>
        <tr><td>W28 / L30</td><td>105cm</td><td>25.5cm</td></tr>
        <tr><td>W28 / L32</td><td>109cm</td><td>25..5cm</td></tr>
        <tr><td>W30 / L32</td><td>110cm</td><td>26.5cm</td></tr></table>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['W28 / L30', 'W28 / L32', 'W30 / L32'])
        self.assertEqual(raw['밑단'], [25.5, 25.5, 26.5])
        # 기장마다 작은 허리부터 다시 시작해도 각 묶음은 정상이다.
        raw = {'_names': ['W28 / L30', 'W30 / L30', 'W28 / L32', 'W30 / L32'],
               '총장': [105, 106, 109, 110], '허리': [38, 40, 38, 40], '밑단': [25.5, 26.5, 25.5, 26.5]}
        self.assertEqual(size.normalize_html(raw)['허리'], [38, 40, 38, 40])

    def test_etce_and_lie_tight_hyphen(self):
        html = '''<div>SIZE GUIDE<br>M- Length 70 Shoulder 48 Chest 52 Arm 65.5<br>
        L - Length 71 Shoulder 49.5 Chest 54.5 Arm 66.5<br>
        XL - Length 72 Shoulder 51 Chest 57 Arm 67.5</div>'''
        self.assertEqual(crawl.extract_size_any(html)['length'], [70, 71, 72])
        html = '''<div>Size Guide<br>SMALL- 총장:63.5 어깨단면:41 가슴단면:52<br>
        MEDIUM- 총장:64 어깨단면:42 가슴단면:53.5<br>LARGE- 총장:64.5 어깨단면:43 가슴단면:55</div>'''
        self.assertEqual(crawl.extract_size_any(html)['_names'], ['SMALL', 'MEDIUM', 'LARGE'])

    def test_le_split_small_keeps_original_values(self):
        html = '''<div><span>SMAL</span><span>L : 허리 32.5cm , 힙 42cm , 총기장 62.5cm</span><br>
        MEDIUM : 허리 34.5cm , 힙 44cm , 총기장 63.5cm<br>
        LARGE 허리 41cm , 힙 54.5cm , 총기장 103.5cm</div>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['SMALL', 'MEDIUM', 'LARGE'])
        self.assertEqual(raw['총기장'], [62.5, 63.5, 103.5])

    def test_far_grid_keeps_bilingual_cell_boundaries(self):
        html = '''<details><summary>Size &amp; Fit Guide (cm)</summary>
        <div style="display: grid; grid-template-columns: 15% repeat(2, 1fr)">
        <div>(cm)</div><div><span class="ko">허리</span><span class="en">Waist</span></div>
        <div><span class="ko">총장</span><span class="en">Length</span></div></div>
        <div style="display: grid; grid-template-columns: 15% repeat(2, 1fr)"><div>SIZE 2</div><div>32</div><div>108</div></div>
        <div style="display: grid; grid-template-columns: 15% repeat(2, 1fr)"><div>SIZE 3</div><div>33.25</div><div>110</div></div>
        </details>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['SIZE 2', 'SIZE 3'])
        self.assertEqual(raw['허리'], [32, 33.25])
        self.assertEqual(raw['총장'], [108, 110])

    def test_fourth_row_and_empty_shoulder_survive(self):
        html = '''<table><tr><td>Size/cm</td><td>Length</td><td>Shoulder</td><td>Chest</td><td>Arm</td></tr>
        <tr><td>1 Size</td><td>55</td><td></td><td>59</td><td>92</td></tr>
        <tr><td>2 Size</td><td>60</td><td></td><td>63</td><td>93.5</td></tr>
        <tr><td>3 Size</td><td>64</td><td></td><td>66</td><td>95</td></tr>
        <tr><td>4 Size</td><td>68</td><td></td><td>70</td><td>97</td></tr></table>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['1 Size', '2 Size', '3 Size', '4 Size'])
        self.assertNotIn('shoulder', raw)
        self.assertEqual(raw['arm'], [92, 93.5, 95, 97])
        cols = size.normalize_html(raw)
        self.assertEqual(size.column_count(cols, len(raw['_names'])), 4)
        self.assertEqual(size.sleeve_to_hwajang(cols)['화장'], [92, 93.5, 95, 97])

    def test_sansan_fourth_span_row_survives(self):
        html = '''<h2>SIZE GUIDE</h2><div class="sz__guide sg__"><div class="label">
        <span></span><span>Chest</span><span>Sleeve</span><span>Length</span></div>
        <ul class="sz__row"><li><span>1</span><span>56.5</span><span>89.5</span><span>65</span></li>
        <li><span>2</span><span>59</span><span>92</span><span>67.5</span></li>
        <li><span>3</span><span>61.5</span><span>94.5</span><span>70</span></li>
        <li><span>4</span><span>64</span><span>97</span><span>72.5</span></li></ul></div>'''
        raw = crawl.extract_size_any(html)
        self.assertEqual(raw['_names'], ['1', '2', '3', '4'])
        self.assertEqual(raw['sleeve'], [89.5, 92, 94.5, 97])
        cols = size.normalize_html(raw)
        self.assertEqual(cols['소매길이'], [89.5, 92, 94.5, 97])
        self.assertEqual(size.column_count(cols, len(raw['_names'])), 4)

    def test_named_invalid_cell_does_not_shift_sizes(self):
        html = '''<table><tr><td>Size</td><td>Length</td><td>Shoulder</td><td>Sleeve</td></tr>
        <tr><td>S</td><td>60</td><td>40</td><td>93</td></tr>
        <tr><td>M</td><td>62</td><td>42</td><td>95</td></tr>
        <tr><td>L</td><td>64</td><td>44</td><td>97</td></tr></table>'''
        raw = crawl.extract_size_any(html)
        cols = size.normalize_html(raw)
        # 범위 밖 숫자가 있는 축은 빼고 칸 수는 지킨다
        self.assertNotIn('소매길이', cols)
        self.assertEqual(size.column_count(cols, len(raw['_names'])), 3)

    def test_empty_and_partial_table_rows_keep_names(self):
        html = '''<table><tr><th>Size</th><th>Length</th><th>Waist</th></tr>
        <tr><td>-</td><td>-</td><td>-</td></tr>
        <tr><td>M (30)</td><td>105</td><td>40</td></tr>
        <tr><td>L (32)</td><td>107</td><td>-</td></tr>
        <tr><td>XL (34)</td><td>109</td><td>45</td></tr></table>'''
        got = crawl.extract_size_from_tables(BeautifulSoup(html, 'lxml'))
        self.assertEqual(got['_names'], ['M (30)', 'L (32)', 'XL (34)'])
        self.assertEqual(got['waist'], [40, None, 45])

    def test_comments_are_not_measurements(self):
        hidden = '<!-- <table><tr><th>어깨</th><th>가슴</th></tr><tr><td>53.5</td><td>60</td></tr></table> -->'
        self.assertEqual(crawl.extract_size_any(hidden), {})
        self.assertEqual(crawl.extract_size_table('<!-- 어깨 53.5 가슴 60 -->'), {})
        self.assertEqual(crawl.extract_size_any(hidden + '<p>총장 70 가슴 55</p>'), {'총장': [70], '가슴': [55]})
        self.assertNotIn('53.5', crawl._strip_tags(hidden))

    def test_sleeve_hem_is_not_body_hem(self):
        for cuff, hem in [(10, 39), (11.5, 33)]:
            text = f'총장 56.5 가슴 54 소매밑단 {cuff} 밑단 {hem}'
            fresh = crawl.extract_size_table(text)
            self.assertEqual(fresh['소매밑단'], [cuff])
            self.assertEqual(fresh['밑단'], [hem])
            old = {'총장': [56.5], '가슴': [54], '밑단': [cuff]}
            fixed = size.reparse_thin_table(old, text)
            self.assertEqual(size.normalize_html(fixed)['소매단'], [cuff])
            self.assertEqual(fixed['밑단'], [hem])
            self.assertEqual(old['밑단'], [cuff])

    def test_piece_headings_are_not_size_rows(self):
        text = ('CARDIGAN - 총장 55 가슴 51 소매밑단 9 밑단 40 '
                'SLEEVELESS - 총장 41 어깨 20.5 가슴 33 밑단 29')
        got = crawl.extract_size_table(text)
        self.assertEqual(got['총장'], [55])
        self.assertEqual(got['밑단'], [40])

    def test_last_inline_row_survives_note(self):
        text = ('SMALL 총장 103.5 허리단면 36.5 밑단 24 '
                'MEDIUM 총장 104.5 허리단면 38.4 밑단 24.7 '
                'LARGE 총장 105.5 허리단면 40.3 밑단 25.3 '
                '* 사이즈는 재는 방법과 신축성에 따라 오차가 있습니다.')
        names, cols = size.parse_inline_named_rows(text)
        self.assertEqual(names, ['S', 'M', 'L'])
        self.assertEqual(cols['총장'], [103.5, 104.5, 105.5])

    def test_inline_annotations_and_two_decimal_places(self):
        text = ('S 허리 35 허벅지 34.55 (Short) 총장 104 밑단 27.5 '
                'M 허리 37 허벅지 35.6 (Short) 총장 104.6 밑단 28.45 '
                'L 허리 39 허벅지 36.65 (Short) 총장 105.2 밑단 29.4 * 총장 오차 안내')
        names, cols = size.parse_inline_named_rows(text)
        self.assertEqual(names, ['S', 'M', 'L'])
        self.assertEqual(cols['밑단'], [27.5, 28.45, 29.4])  # 원문 소수 두 자리를 보존한다
        self.assertEqual(cols['총장'], [104, 104.6, 105.2])

    def test_unmeasurable_raglan_column_keeps_later_values(self):
        text = ('S 총장 60 어깨 레글런 가슴 50 밑단 40 '
                'M 총장 62 어깨 레글런 가슴 52 밑단 42 * 가슴 오차 안내')
        names, cols = size.parse_inline_named_rows(text)
        self.assertEqual(names, ['S', 'M'])
        self.assertEqual(cols['밑단'], [40, 42])

    def test_slash_rows_skip_description_and_trailing_slash(self):
        for sep in ['l', '|', 'ㅣ']:
            text = (f'SIZE (총장 / 허리 단면 / 밑단) XXS {sep} 100cm / 33cm / 30cm / '
                    f'부드러운 코튼 소재와 스티치 디테일. XS {sep} 105cm / 35cm / 31cm / '
                    f'S {sep} 109cm / 38cm / 32cm MODEL INFO L {sep} 180cm / 60cm / 90cm')
            names, cols = size.parse_paren_slash(text)
            self.assertEqual(names, ['XXS', 'XS', 'S'])
            self.assertEqual(cols['총장'], [100, 105, 109])

    def test_size_word_and_joined_korean_rows(self):
        names, cols = size.parse_size_rows('- S size 허리 34 힙 46.5 총장 105 - M size 허리 36 힙 49 총장 105 * 사이즈 오차 안내')
        self.assertEqual(names, ['S', 'M'])
        self.assertEqual(cols['엉덩이'], [46.5, 49])
        names, cols = size.parse_size_rows('SIZE DETAIL 1사이즈 어깨48 가슴52 밑단49 소매18 총장63 '
                                         '2사이즈어깨50 가슴54 밑단51 소매18.5 총장65 '
                                         '3사이즈어깨52 가슴56 밑딘53 소매19 총장67 (model - 1size 착용)')
        self.assertEqual(names, ['1', '2', '3'])
        self.assertEqual(cols['총장'], [63, 65, 67])
        self.assertEqual(cols['밑단'], [49, 51, None])

    def test_decimal_comma_and_value_list(self):
        text = '총장 53,7 55.2 어깨너비 46.5 48.1 가슴단면 57 60.2 소매길이 59.5 60.1'
        self.assertEqual(crawl.extract_size_table(text)['총장'], [53.7, 55.2])
        self.assertEqual(crawl.extract_size_table('총장 53, 55 가슴 57,60')['총장'], [53, 55])
        old = {'총장': [53, 7, 55.2], '어깨너비': [46.5, 48.1], '가슴단면': [57, 60.2], '소매길이': [59.5, 60.1]}
        self.assertEqual(size.reparse_thin_table(old, text)['총장'], [53.7, 55.2])

    def test_explicit_width_survives_all_halving_stages(self):
        for hips in [[69, 71], [74, 76, 78]]:
            raw = {'엉덩이단면': hips, '허리단면': [26] * len(hips)}
            cols = size.normalize_html(raw, 'massnoun', {('massnoun', '엉덩이'), ('massnoun', '허리')})
            self.assertEqual(cols['엉덩이'], hips)
            out = {'u': {'sizes': cols}}
            size.unit_guard(out, {'u': size.explicit_flat_values(raw)})
            self.assertEqual(out['u']['sizes']['엉덩이'], hips)
        out = {'u': {'sizes': {'엉덩이': [76]}}, 'v': {'sizes': {'엉덩이': [38]}}}
        rows = {u: {'brand_slug': 'test', 'item_type': '바지', 'name': '팬츠'} for u in out}
        size.halve_unit_outliers(out, rows, {'u': {'엉덩이': {76}}})
        self.assertEqual(out['u']['sizes']['엉덩이'], [76])
        size.unit_guard(out)
        self.assertEqual(out['u']['sizes']['엉덩이'], [38])
        self.assertEqual(size.normalize_html({'엉덩이둘레': [100]})['엉덩이'], [50])

    def test_model_measurements_end_at_product_section(self):
        product = 'Shoulder 42 Chest 56.5 Length 57'
        model = 'Model: Height 179 / Bust 79 / Waist 60 / Hips 87'
        for text in [product + ' ' + model, model + ' SIZE GUIDE ' + product]:
            got = crawl.extract_size_table(text)
            self.assertEqual(got, {'shoulder': [42], 'chest': [56.5], 'length': [57]})
        self.assertEqual(crawl.extract_size_table(model + ' SIZE GUIDE Waist 60 Length 100')['waist'], [60])


    def test_sizeguide_text_of_model_body_only_is_not_a_table(self):
        """창의 글이 모델 몸 치수뿐이면 표가 아니다(thevinylhouse 287 · 299 — sizefix4 2026-12-09)."""
        sg = ('Cotton 92%, Polyester 8%\nRobert: L size fitting\nHeight 177 / Chest 88 / Waist 71 / Hip 83\n'
              'An: M size fitting\nHeight 171 / Chest 82 / Waist 62 / Hip 87\nClose\n사이즈 가이드')
        lines = [x.strip() for x in size.halve_girth_lines(sg).splitlines() if x.strip()]
        got = size.parse_long_rows(lines) or size.parse_pair_rows(lines)
        # 지금의 창 갈래는 이 글을 두 사이즈짜리 표로 읽는다 — 그 표를 버리는 문이 model_only_table 이다
        self.assertTrue(got and set(got[1]) <= {'가슴', '허리', '엉덩이'})
        self.assertTrue(size.model_only_table(sg, size.clean_ocr(got[1])))
        # 둘레를 반으로 접은 값 · 빈 칸이 섞여도 같다(창고에 선 꼴 그대로)
        self.assertTrue(size.model_only_table(sg, {'가슴': [88.0, 82.0], '허리': [71.0, 62.0], '엉덩이': [41.5, None]}))
        self.assertTrue(size.model_only_table('Model\nHeight 176 Bust 81 Waist 62 Hip 88 (cm)', {'가슴': [81.0], '허리': [62.0]}))
        self.assertTrue(size.model_only_table('[MODEL] Height : 174 Chest : 31 Waist : 22.5 Hip : 33.5 Fitting size : Free',
                                              {'허리': [22.5, 22.5], '엉덩이': [33.5, 33.5]}))
        # 값이 하나라도 모델 줄 밖의 수이거나, 옷에만 있는 칸이 섞였거나, 모델 줄이 없으면 건드리지 않는다
        for text, cols in [
                (sg, {'가슴': [88.0, 60.0], '허리': [71.0, 62.0]}),
                (sg, {'가슴': [88.0, 82.0], '총장': [70.0, 72.0]}),
                (sg, {}),
                ('S 가슴 52 허리 40\nM 가슴 54 허리 42', {'가슴': [52.0, 54.0], '허리': [40.0, 42.0]}),
                # 키만 있고 몸 낱말이 하나뿐인 줄은 모델 줄로 안 본다
                ('Height 177 / Waist 71', {'허리': [71.0]}),
                # 옷 표와 모델 줄이 함께 실린 창 — 옷 표 값은 모델 줄에 없다
                ('SIZE S M\n가슴 50 52\n허리 38 40\nModel Height 176 Bust 81 Waist 62 Hip 88',
                 {'가슴': [50.0, 52.0], '허리': [38.0, 40.0]})]:
            with self.subTest(cols=cols):
                self.assertFalse(size.model_only_table(text, cols))

    def test_colon_name_rows(self):
        # surface-edition(2026-12-07) — 매장 틀 표를 걸러 낸 뒤 상세 글이 그 상품 값이다. 모델 줄은 읽지 않는다.
        got = size.parse_colon_name_rows(
            '소재 및 세탁 SHELL: COTTON 100% 사이즈 M : 총장 109cm 허리단면 40.5cm 밑위 29.5cm 허벅지 32.5cm 밑단 22.5cm '
            'L : 총장 111cm 허리단면 43cm 밑위 30cm 허벅지 34cm 밑단 23cm MODEL : HEIGHT 180cm / WAIST 30" L 사이즈 착용')
        self.assertEqual(got, (['M', 'L'], {'총장': [109, 111], '허리': [40.5, 43], '밑위': [29.5, 30],
                                            '허벅지': [32.5, 34], '밑단': [22.5, 23]}))
        # 「76m」(c 빠짐) · 붙여 쓴 값 · 한 사이즈에만 있는 칸
        got = size.parse_colon_name_rows('사이즈 M : 총장 76m 가슴 56.5cm 소매 64cm L : 총장77cm 가슴 59cm 어깨 46.5cm 소매 65cm MODEL : 183cm / 29” M사이즈 착용')
        self.assertEqual(got, (['M', 'L'], {'총장': [76, 77], '가슴': [56.5, 59], '소매길이': [64, 65], '어깨': [None, 46.5]}))
        # 한 사이즈는 라벨 셋 이상일 때만 · 모르는 라벨(폭 · 가로)뿐인 잡화는 안 읽는다 · 첫 값에 cm 가 없으면 안 읽는다
        self.assertEqual(size.parse_colon_name_rows('사이즈 OS : 총장 107cm 허리단면 43cm 밑위 30cm 허벅지 30cm 밑단 22cm MODEL : HEIGHT 178cm')[0], ['OS'])
        for text in ['사이즈 OS : 총장 106cm 폭 2.7cm', '사이즈 OS: 가로 61cm 세로 32cm 길이 70-105cm',
                     'MODEL : HEIGHT 180cm / WAIST 30" L 사이즈 착용', 'L : 총장 68 가슴 69 어깨 60']:
            with self.subTest(text=text):
                self.assertIsNone(size.parse_colon_name_rows(text))

    def test_head_value_run(self):
        # lyjel-service(2026-12-07) — 머리 뒤에 값만 N개씩. 이름이 없으면 값 수가 라벨 수의 배수일 때만.
        got = size.parse_head_value_run('확인된 경우 Waist Rise Hem Lehgth 41cm 30cm 17.5cm 106 cm 42.5cm 31.\ufeff5cm 18cm 107cm 29% : POLYESTER Color : Light khaki')
        self.assertEqual(got, (None, {'허리': [41, 42.5], '밑위': [30, 31.5], '밑단': [17.5, 18], '총장': [106, 107]}))
        got = size.parse_head_value_run('shoulder chest sleeve lengh 51 cm 58 cm 60 cm 73 cm 52.5 cm 63 cm 62 m 75 cm 2% : POLYURETHANE')
        self.assertEqual(got, (None, {'어깨': [51, 52.5], '가슴': [58, 63], '소매길이': [60, 62], '총장': [73, 75]}))
        self.assertEqual(size.parse_head_value_run('Waist Rise Hem Lehgth 39 cm 32 cm 20.5 cm 107 cm 22 % : POLYESTER')[1]['총장'], [107])
        # 이름 + 같은 머리 + 값이 사이즈마다 되풀이 — 수집기는 「총장 [56, 54.5, 61, 9.5, 58.5]」로 뭉갰다
        got = size.parse_head_value_run('MODEL SIZE 183CM / 2 SIZE SIZE (cm) 1 어깨 가슴 소매 길이 소매부리 총장 56 54.5 61 9.5 58.5 '
                                        '2 어깨 가슴 소매 길이 소매부리 총장 58.5 57.5 62 10 62 반품시 최초 포장된')
        self.assertEqual(got, (['1', '2'], {'어깨': [56, 58.5], '가슴': [54.5, 57.5], '소매길이': [61, 62], '소매단': [9.5, 10], '총장': [58.5, 62]}))
        got = size.parse_head_value_run('SIZE (cm) 1 SIZE 어깨 가슴 소매 기장 총장 43 48 33 68 2 SIZE 어깨 가슴 소매 기장 총장 45 49.5 34 70 (상세')
        self.assertEqual(got[0], ['1', '2'])
        # 뒷목에서 잰 소매기장은 화장이다
        got = size.parse_head_value_run('SIZE (cm) OS 가슴 소매기장 (뒷목점기준) 소매부리 밑단 총장 48 79 10 44 53')
        self.assertEqual(got, (['OS'], {'가슴': [48], '화장': [79], '소매단': [10], '밑단': [44], '총장': [53]}))
        # 값 수가 안 맞거나 · 범위 밖 값이 있거나 · 모르는 라벨이 끼거나 · 몸 치수뿐이면 통째로 버린다
        for text in ['Waist Rise Hem Length 41cm 30cm 17.5cm 106cm 42.5cm', 'SIZE (cm) OS 화장 가슴 밑단 소매부리 총장 103.5 70 54 11.5 68',
                     'SIZE (cm) OS 가로(입구) 높이 스트랩 길이 33 35 23', 'Bust Waist Hip 80 60 85', '어깨 가슴 50 55']:
            with self.subTest(text=text):
                self.assertIsNone(size.parse_head_value_run(text))

    def test_rejected_template_is_shop_wide(self):
        # 수집기가 「매장 틀」로 버린 표는 다시 받지 않은 기록에 남아 있어도 틀이다(surface-edition 가디건 두 벌 · 2026-12-07)
        table = {'chest': [57.5, 60.0], 'length': [75.5, 76.5], '_names': ['M', 'L']}
        with tempfile.TemporaryDirectory() as tmp:
            recs = [{'brand_slug': 't', 'product_no': 1, 'size_table': {}, 'size_reject': {'why': '매장 틀 — 같은 표가 18벌 · 품목 4가지', 'table': table}},
                    {'brand_slug': 't', 'product_no': 2, 'size_table': table},
                    {'brand_slug': 't', 'product_no': 3, 'size_table': {}, 'size_reject': {'why': '남의 표', 'table': {'waist': [40.0]}}}]
            (Path(tmp) / 't.jsonl').write_text('\n'.join(json.dumps(r, ensure_ascii=False) for r in recs), encoding='utf-8')
            shared = size.shop_wide_tables(Path(tmp), {})
        self.assertEqual(shared, {('t', json.dumps(table, sort_keys=True, ensure_ascii=False))})

    def test_letter_legend(self):
        # rise-and-below(2026-12-08) — 글자 머리 표 + 풀이. 「둘레」라 적힌 칸만 반으로 접는다.
        got = size.parse_letter_legend(
            '드라이클리닝 가능 사이즈 가이드 SIZE A B C D E F 29 78 103.5 65.4 39 29.3 105 30 80.5 106 66.6 40 29.6 105 '
            'A 허리 둘레 / B 엉덩이 둘레 / C 허벅지 둘레 / D 밑단 둘레 / E 앞 밑위 / F 총장 *사이즈는 측정 방법에 따라 1cm 정도 차이')
        self.assertEqual(got, (['29', '30'], {'허리': [39, 40.25], '엉덩이': [51.75, 53], '허벅지': [32.7, 33.3],
                                              '밑단': [19.5, 20], '밑위': [29.3, 29.6], '총장': [105, 105]}))
        # 상의 — 「둘레」가 안 적힌 폭 칸(밑단 125 · 소매 통 51 · 소매 부리 29)은 둘레인지 단면인지 못 가려 비운다
        got = size.parse_letter_legend('사이즈 가이드 SIZE A B C D E F G L 53 123 125 60 51 29 73.5 XL 54.5 127 129 61 52.4 30 74.5 '
                                       'A 어깨 / B 가슴 둘레 / C 밑단 / D 소매 길이 / E 소매 통 / F 소매 부리 / G 총장 How to measure')
        self.assertEqual(got, (['L', 'XL'], {'어깨': [53, 54.5], '가슴': [61.5, 63.5], '소매길이': [60, 61], '총장': [73.5, 74.5]}))
        # 없는 칸은 머리도 값도 「-」
        got = size.parse_letter_legend('SIZE A B - D E F G M 46.5 111 - 23.5 17.5 13 65 L 48.5 117 - 24.5 18.5 14 67 '
                                       'A 어깨 / B 가슴 둘레 / C 밑단 / D 소매 길이 / E 소매 통 / F 소매 부리 / G 총장 *사이즈는')
        self.assertEqual(got, (['M', 'L'], {'어깨': [46.5, 48.5], '가슴': [55.5, 58.5], '소매길이': [23.5, 24.5], '총장': [65, 67]}))
        # 범위 밖 값(801.5 — 81.5 의 오타)이 낀 축만 뺀다
        got = size.parse_letter_legend('SIZE A B C D E F 30 79 103 66.6 45 29.6 103.5 31 801.5 105.5 67.8 46 29.9 103.5 '
                                       'A 허리 둘레 / B 엉덩이 둘레 / C 허벅지 둘레 / D 밑단 둘레 / E 앞 밑위 / F 총장')
        self.assertEqual(list(got[1]), ['엉덩이', '허벅지', '밑단', '밑위', '총장'])
        # 「가슴 둘레」 칸에 단면 값(58 · 61)이 적힌 니트 — 둘레다운 값이 없으면 접지 않고 그 칸을 비운다
        got = size.parse_letter_legend('SIZE A B C D E F G M 46.5 58 45 62 21 8 65 L 49 61 48 63 22 8 66 '
                                       'A 어깨 / B 가슴 둘레 / C 밑단 / D 소매 길이 / E 소매 통 / F 소매 부리 / G 총장')
        self.assertEqual(got, (['M', 'L'], {'어깨': [46.5, 49], '소매길이': [62, 63], '총장': [65, 66]}))
        # 풀이에 「둘레」가 하나도 없으면 단면 그대로
        got = size.parse_letter_legend('SIZE A B C S 45 52 68 M 47 54 70 A 어깨 / B 가슴 / C 총장')
        self.assertEqual(got, (['S', 'M'], {'어깨': [45, 47], '가슴': [52, 54], '총장': [68, 70]}))
        # 풀이가 없거나 · 모르는 라벨이 끼거나(벨트) · 값 수가 안 맞거나 · 머리 글자 차례가 어긋나면 읽지 않는다
        for text in ['SIZE A B C S 45 52 68 M 47 54 70 배송 안내',
                     'SIZE A B C D M 95 3 4 3.5 L 102.5 3 4 3.5 A 길이(버클 제외) / B 폭(넓이) / C 버클가로 / D 버클세로',
                     'SIZE A B C S 45 52 68 M 47 54 A 어깨 / B 가슴 / C 총장',
                     'SIZE A C D S 45 52 68 M 47 54 70 A 어깨 / B 가슴 / C 총장',
                     'SIZE A B C S 45 52 68 M 47 54 70 A 어깨 / B 가슴 / C 가슴단면']:
            with self.subTest(text=text):
                self.assertIsNone(size.parse_letter_legend(text))

    def test_one_row_review_fix_patches_machine_table(self):
        # mango-many-please(2026-12-08) — 한 줄짜리 「검수」 줄은 기계 표의 한 칸만 고친다. 그림 판독 한 줄은 그대로 한 칸이다.
        text = ('브랜드,링크,사이즈이름,항목,값,왜,부위,품목\n'
                'b,fix,FREE,밑단,56,매장 본문 몸판 밑단 복원: 소매밑단을 밑단으로 오인 (코덱스 검수 2026-10-18),,재킷\n'
                'b,read,free,총장,54,Claude 그림 판독(2026-10-08),,\n'
                'b,two,S·M,총장,60·62,매장 총장 복원 (코덱스 검수 2026-10-18),,\n'
                'b,two,S·M,가슴,50·52,매장 가슴 복원 (코덱스 검수 2026-10-18),,\n'
                'b,part,S,총장,40,매장 하의 총장 복원 (코덱스 검수 2026-10-18),하의,\n')
        with patch.object(size, 'MANUAL') as manual:
            manual.exists.return_value = True
            manual.open.return_value = io.StringIO(text)
            self.assertEqual(size.manual_axis_fixes(), {'fix'})
        machine = {'총장': [60.0], '어깨': [47.0], '가슴': [56.0], '소매길이': [59.0], '소매단': [16.0], '밑단': [16.0]}
        got = size.patch_axis({'밑단': [56.0]}, machine, 'outer')
        self.assertEqual(got, {**machine, '밑단': [56.0]})
        self.assertEqual(list(got), list(machine))                # 칸 차례는 기계 표 그대로
        # 기계 표에 없던 칸은 끝에 · 옷 갈래에 없는 칸(하의의 소매단)과 빈 칸이 섞인 축은 붙이지 않는다
        got = size.patch_axis({'밑단': [21.0, 22.0]}, {'총장': [102.0, 104.0], '소매단': [21.0, 22.0], '허리': [None, 40.0]}, 'bottoms')
        self.assertEqual(got, {'총장': [102.0, 104.0], '밑단': [21.0, 22.0]})
        # 줄 수가 다르거나 붙일 칸이 없으면 사람 값 그대로
        for prev in [{'총장': [60.0, 62.0], '가슴': [50.0, 52.0]}, {'밑단': [16.0]}, {}]:
            with self.subTest(prev=prev):
                self.assertEqual(size.patch_axis({'밑단': [56.0]}, prev, 'tops'), {'밑단': [56.0]})

    def test_english_sleeve_hem_is_cuff_not_body_hem(self):
        # lingseoul · kindersalmon(2026-12-08) — 「sleeve hem」은 소매단이다. 수집기는 긴 이름부터 읽는다.
        coat = ('SIZE : Free length(총장) 113.5cm chest width(가슴) 53cm sleeve length(소매) 60.5cm '
                'sleeve hem(소맷단) 15.5cm MODEL 170cm/24"(F size fitting)')
        fresh = crawl.extract_size_table(coat)
        self.assertEqual(fresh, {'length': [113.5], 'chestwidth': [53.0], 'sleevelength': [60.5], 'sleevehem': [15.5]})
        self.assertEqual(crawl.extract_size_table('Length 60 cm Sleeve bottom 9 cm')['sleevebottom'], [9.0])
        # 다시 수확하기 전의 저장 표 — 소매부리 값이 hem 칸에 서 있다. 원문 값과 똑같을 때만 소매단으로 옮긴다
        old = {'length': [113.5], 'chestwidth': [53.0], 'sleevelength': [60.5], 'hem': [15.5]}
        fixed = size.reparse_thin_table(old, coat)
        self.assertEqual(size.normalize_html(fixed, 'lingseoul'),
                         {'총장': [113.5], '가슴': [53.0], '소매길이': [60.5], '소매단': [15.5]})
        self.assertEqual(old['hem'], [15.5])                      # 받은 표는 고치지 않는다
        # 몸판 밑단이 따로 있는 글: 바르게 읽은 밑단은 그대로 두고 소매단만 붙인다(kindersalmon)
        dress = 'Length: 126 cm Bust : 38 cm Hem : 80 cm Sleeve length : 30.5 cm Sleeve hem : 21 cm'
        got = size.reparse_thin_table({'length': [126.0], 'bust': [38.0], 'hem': [80.0], 'sleevelength': [30.5]}, dress)
        self.assertEqual((got['hem'], got['sleevehem']), ([80.0], [21.0]))
        self.assertEqual(list(got), ['length', 'bust', 'hem', 'sleevelength', 'sleevehem'])
        # 소매단이 먼저 적힌 글에서 소매단 값을 밑단으로 읽은 저장 표: 밑단은 원문의 몸판 밑단으로 돌린다
        got = size.reparse_thin_table({'length': [60.0], 'hem': [10.0]}, 'Length 60 cm Sleeve hem 10 cm Hem 52 cm')
        self.assertEqual((got['hem'], got['sleevehem']), ([52.0], [10.0]))
        # 저장 표가 원문과 다른 표면(겹치는 칸의 값이 다르다) 건드리지 않는다 · 하의의 밑단도 그대로다
        other = {'length': [70.0], 'hem': [50.0]}
        self.assertEqual(size.restore_late_labels(other, crawl.extract_size_table('Length 60 cm Sleeve hem 10 cm')), other)
        pants = {'length': [100.0], 'waist': [38.0], 'hem': [22.0]}
        self.assertEqual(size.reparse_thin_table(pants, 'Length 100 cm Waist 38 cm Hem 22 cm'), pants)
        # 글 갈래 — sleeve hem · sleeve opening · cuff 는 소매단, 홀로 선 hem 만 밑단
        for label in ['Sleeve hem', 'SLEEVE HEM', 'Sleeve opening', 'Cuff']:
            with self.subTest(label=label):
                got = size.parse_rows(f'Length 60 62\nChest 52 54\n{label} 10 10.5\nHem 50 52\n')
                self.assertEqual((got['소매단'], got['밑단']), ([10, 10.5], [50, 52]))
        # OCR 이 sleeve 를 깬 줄(lartisan 「sieeve hem 13000」)도 밑단이 아니다 · 몸판 밑단 줄은 그대로다
        got = size.parse_rows('Shoulder 32cm\nChest 39cm\nSleeve Hem 13cm\nLength 49cm\nsieeve hem 13000\n')
        self.assertEqual(got, {'어깨': [32], '가슴': [39], '소매단': [13], '총장': [49]})
        self.assertEqual(size.parse_rows('Chest 39cm\nBody hem 45cm\n')['밑단'], [45])
        self.assertEqual(size.from_ocr('(cm) Length Shoulder Chest Sleeve Length Sleeve Hem\nS 60 45 52 60 10\nM 62 47 54 61 10.5\n')[1],
                         {'총장': [60, 62], '어깨': [45, 47], '가슴': [52, 54], '소매길이': [60, 61], '소매단': [10, 10.5]})
        # 수집기 갈래 — 소매부리 계열 영문 라벨은 모두 소매단이고 몸판 밑단과 섞이지 않는다
        for label in ['Sleeve hem', 'Sleeve bottom', 'Sleeve opening', 'Cuff']:
            with self.subTest(html=label):
                st = crawl.extract_size_table(f'Length 60 cm Chest 52 cm {label} 10 cm Hem 50 cm')
                self.assertEqual(size.normalize_html(st, 'b'),
                                 {'총장': [60.0], '가슴': [52.0], '소매단': [10.0], '밑단': [50.0]})
        # 설명 글의 「label at sleeve hem 100% COTTON」(tuomio 1067 · 1068) — 치수가 아닌 100 은 어느 칸에도 서지 않고,
        # 그 100 을 hem 으로 읽어 둔 저장 표는 원문의 진짜 표로 돌아온다
        prose = ('TUOMIO symbol label at sleeve hem 100% COTTON SIZE GUIDE 1(S) Length: 54.0 Shoulder width: 36.0 '
                 'Chest: 40.0 Hem: 38.0 Sleeve Length: 44.0 2(M) Length: 55.0 Shoulder width: 37.3 Chest: 42.5 '
                 'Hem: 40.5 Sleeve Length: 44.6')
        want = {'총장': [54.0, 55.0], '어깨': [36.0, 37.3], '가슴': [40.0, 42.5], '밑단': [38.0, 40.5], '소매길이': [44.0, 44.6]}
        stored = {'length': [54.0, 55.0], 'shoulderwidth': [36.0, 37.3], 'chest': [40.0, 42.5], 'hem': [38.0, 40.5],
                  'sleevelength': [44.0, 44.6]}
        self.assertEqual(size.normalize_html(size.reparse_thin_table(stored, prose), 'tuomio'), want)
        self.assertEqual(size.normalize_html(size.reparse_thin_table({'hem': [100.0]}, prose), 'tuomio'), want)

    def test_english_part_width_is_flat_measure(self):
        # lingseoul · salty-pebble(2026-12-08) — 「waist width」 「hip width」 「thigh width」는 그 부위의 단면이다.
        pants = ('SIZE : S / M length(총장) 99.5cm / 100.5cm waist width(허리 단면) 37cm / 39.5cm '
                 'hip width(엉덩이 단면) 43.5cm / 46.5cm thigh width(허벅지 단면) 27cm / 27.5cm '
                 'bottom width(밑단 단면) 24cm / 25.5cm front rise(밑위 길이) 29cm / 29cm MODEL 174cm/23"(S size fitting)')
        fresh = crawl.extract_size_table(pants)
        self.assertEqual(list(fresh), ['length', 'waistwidth', 'hipwidth', 'thighwidth', 'bottomwidth', 'frontrise'])
        want = {'총장': [99.5, 100.5], '허리': [37.0, 39.5], '엉덩이': [43.5, 46.5], '허벅지': [27.0, 27.5],
                '밑단': [24.0, 25.5], '밑위': [29.0, 29.0]}
        self.assertEqual(size.normalize_html(fresh, 'lingseoul'), want)
        # 다시 수확하기 전의 저장 표에는 그 세 칸이 없다 — 겹치는 칸이 원문과 같을 때만 원문 차례로 붙인다
        old = {'length': [99.5, 100.5], 'bottomwidth': [24.0, 25.5], 'frontrise': [29.0, 29.0]}
        fixed = size.reparse_thin_table(old, pants)
        self.assertEqual(size.normalize_html(fixed, 'lingseoul'), want)
        self.assertEqual(list(size.normalize_html(fixed, 'lingseoul')), list(want))
        # 겹치는 칸의 값이 다르거나 · 줄 수가 다르거나 · 그 칸이 이미 있으면 붙이지 않는다
        for st in [{'length': [98.0, 99.0], 'bottomwidth': [24.0, 25.5]},
                   {'length': [99.5], 'bottomwidth': [24.0]},
                   {'length': [99.5, 100.5], '허리단면': [36.0, 38.0], 'hip': [44.0, 47.0], '허벅지': [26.0, 27.0]}]:
            with self.subTest(st=st):
                self.assertEqual(size.restore_late_labels(st, fresh), st)
        # 둘레로 재는 매장이어도 width 칸은 접지 않는다
        self.assertEqual(size.normalize_html({'length': [100.0], 'waistwidth': [38.0]}, 'b', {('b', '허리')}),
                         {'총장': [100.0], '허리': [38.0]})
        # 글 갈래 — 라벨 뒤 값(쌍점 · 괄호 풀이) 꼴
        self.assertEqual(size.parse_rows('Total Length: 105cm\nWaist Width: 36cm\nHip Width: 50.5cm\nThigh Width: 33cm\nHem Width: 28cm\n'),
                         {'총장': [105], '허리': [36], '엉덩이': [50.5], '허벅지': [33], '밑단': [28]})
        self.assertEqual(size.parse_rows('length(총장) 83cm\nwaist width(허리 단면) 32.5cm\nhip width(엉덩이 단면) 56cm\n'),
                         {'총장': [83], '허리': [32.5], '엉덩이': [56]})
        self.assertEqual(size.from_ocr('SIZE\n(cm) Length Waist Width Hip Width Thigh Width Hem Width\n'
                                       'S 100 35 45 28.5 22.5\nM 102 37.5 47.5 29.5 23\n')[1],
                         {'총장': [100, 102], '허리': [35, 37.5], '엉덩이': [45, 47.5], '허벅지': [28.5, 29.5], '밑단': [22.5, 23]})
        for alias, canon in [('waist width', '허리'), ('Hip Width', '엉덩이'), ('THIGH WIDTH', '허벅지')]:
            self.assertEqual(size.canon_label(alias), canon)

    def test_late_english_labels_found_by_frequency_survey(self):
        # 2026-12-09 원문 전수 빈도 조사에서 나온, 값과 함께 적혔는데 표에 칸이 없던 라벨들(size_from_ocr ALIAS 주석).
        # salty-pebble 1411 — bust 뒤의 width 가 값 앞을 막아 가슴 칸이 빠졌다
        top = 'Total Length: 59 Shoulder Width: 41 Bust Width: 43 Hem Width: 45 Armhole: 19 Sleeve Length: 61.5 MODEL 1 SIZE : 172cm (F size)'
        fresh = crawl.extract_size_table(top)
        self.assertEqual(fresh.get('bustwidth'), [43.0])
        old = {'totallength': [59.0], 'shoulderwidth': [41.0], 'hemwidth': [45.0], 'armhole': [19.0], 'sleevelength': [61.5]}
        self.assertEqual(size.normalize_html(size.reparse_thin_table(old, top), 'salty-pebble', set()),
                         {'총장': [59.0], '어깨': [41.0], '가슴': [43.0], '밑단': [45.0], '암홀': [19.0], '소매길이': [61.5]})
        # 둘레로 재는 매장이어도 width 칸은 접지 않는다
        self.assertEqual(size.normalize_html({'totallength': [59.0], 'bustwidth': [43.0]}, 'b', {('b', '가슴')}),
                         {'총장': [59.0], '가슴': [43.0]})
        # oddpresent 16 — arm 은 수집기 라벨이 아니라 소매통 칸이 통째로 빠졌다(사전에는 arm width 가 이미 있었다)
        blazer = ('Measurements(S) Total Length: 77.5cm Shoulder Width: 45cm Chest Width: 53cm Sleeve Length: 59.5cm Armhole: 27cm '
                  'Arm Width: 18.5cm Hem Width: 59cm Measurements(M) Total Length: 78cm Shoulder Width: 47.5cm Chest Width: 55.5cm '
                  'Sleeve Length: 60cm Armhole: 27.5cm Arm Width: 19.5cm Hem Width: 59.5cm')
        old = {'totallength': [77.5, 78.0], 'shoulderwidth': [45.0, 47.5], 'chestwidth': [53.0, 55.5], 'sleevelength': [59.5, 60.0],
               'armhole': [27.0, 27.5], 'hemwidth': [59.0, 59.5], '_names': ['S', 'M']}
        got = size.normalize_html(size.reparse_thin_table(old, blazer), 'oddpresent', set())
        self.assertEqual(got.get('소매통'), [18.5, 19.5])
        self.assertEqual(got.get('암홀'), [27.0, 27.5])
        # lingseoul 1239 · unalloyed 698 — 「shoulder length」는 어깨다. shoulder 가 버려진 뒤 length 로 읽혀 어깨 칸이 없었다
        blouse = 'SIZE : Free length(총장) 54cm shoulder length(어깨) 36cm chest width(가슴) 63cm sleeve length(소매) 29.5cm MODEL 170cm/24"(F size fitting)'
        old = {'length': [54.0], 'chestwidth': [63.0], 'sleevelength': [29.5]}
        self.assertEqual(size.normalize_html(size.reparse_thin_table(old, blouse), 'lingseoul', set()),
                         {'총장': [54.0], '어깨': [36.0], '가슴': [63.0], '소매길이': [29.5]})
        jacket = ('SIZE INFO S : Length 70cm / Chest 52cm / Shoulder Length 44cm / Sleeve Length 62cm '
                  'FREE(L) : Length 74cm / Chest 56cm / Shoulder Length 48cm / Sleeve Length 65cm WOOL CHECK JACKET')
        self.assertEqual(crawl.collapse_repeated_columns(crawl.extract_size_table(jacket)).get('shoulderlength'), [44.0, 48.0])
        # 총장은 여전히 첫 length 다 — shoulder length 의 값이 총장으로 새지 않는다
        self.assertEqual(crawl.extract_size_table(blouse).get('length'), [54.0])
        # 어깨끈 길이(nothingeverything 161 「SHOULDER LENGTH 8」)는 어깨 범위 밖이라 어느 칸에도 서지 않는다
        self.assertEqual(size.normalize_html({'length': [37.5], 'shoulderlength': [8.0]}, 'b', set()), {'총장': [37.5]})
        # 저장 표가 원문과 다른 표면(겹치는 칸의 값이 다르다) 붙이지 않는다
        other = {'length': [60.0], 'chestwidth': [50.0]}
        self.assertEqual(size.restore_late_labels(dict(other), crawl.extract_size_table(blouse)), other)
        # 한글 — 「소맷단」(as-if-calie 1538)은 소매단, 「밑단넓이」(le 1632)는 밑단
        self.assertEqual(crawl.extract_size_table('총장 70cm 어깨너비 47cm 가슴단면 60cm 밑단단면 45cm 소매기장 65cm 소맷단 11cm').get('소맷단'), [11.0])
        self.assertEqual(size.canon_label('소맷단'), '소매단')
        # 빗금으로 묶은 라벨(as-if-calie 1997 「소매통/소맷단 25cm/21.5cm」)의 뒤쪽은 받지 않는다 — 25 는 소매통 값이다
        pair = '총기장 71cm, 어깨너비 54cm, 가슴단면 60.5cm, 소매기장 21.5cm, 암홀 26cm, 소매통/소맷단 25cm/21.5cm 사이즈 실측은'
        self.assertNotIn('소맷단', crawl.extract_size_table(pair))
        self.assertNotIn('소매단', size.normalize_html(size.reparse_thin_table(
            {'총기장': [71.0], '어깨너비': [54.0], '가슴단면': [60.5], '소매기장': [21.5], '암홀': [26.0]}, pair), 'as-if-calie', set()))
        coat = 'FREE 어깨 포함 팔기장 89cm , 가슴 59cm , 밑단넓이 57cm , 총기장 57cm MODEL 176cm / free size'
        self.assertEqual(crawl.extract_size_table(coat).get('밑단넓이'), [57.0])
        self.assertEqual(size.reparse_thin_table({'팔기장': [89.0], '가슴': [59.0], '총기장': [57.0]}, coat).get('밑단넓이'), [57.0])
        # 글(OCR) 갈래 — lartisan 「Hem Wide 25cm」 · siyazu 「Sleeve Lenght 20cm」(lenght 만 읽혀 총장 자리를 넘보던 줄)
        self.assertEqual(size.parse_rows('Waist 47cm\nRise Length 28cm\nTight 32cm\nHem Wide 25cm\nLength 105cm\n'),
                         {'허리': [47], '밑위': [28], '허벅지': [32], '밑단': [25], '총장': [105]})
        self.assertEqual(size.parse_rows('Length 55cm\nShoulder 39cm\nChest 47cm\nSleeve Lenght 20cm\nSleeve Width 17.5cm\n'),
                         {'총장': [55], '어깨': [39], '가슴': [47], '소매길이': [20], '소매통': [17.5]})
        # rssc 793 — shoulder wide(어깨 58)가 먼저 서야 뒤의 shoulder length(79.5, 화장 쪽 치수)가 어깨 칸에 못 선다
        self.assertEqual(size.parse_rows('total length : 77.5cm\nshoulder wide : 58cm\nshoulder length : 79.5cm\n'),
                         {'총장': [77.5], '어깨': [58]})
        for alias, canon in [('Bust Width', '가슴'), ('arm width', '소매통'), ('Shoulder Length', '어깨'), ('hem wide', '밑단'),
                             ('sleeve lenght', '소매길이'), ('밑단넓이', '밑단'), ('소맷단', '소매단')]:
            self.assertEqual(size.canon_label(alias), canon)
        # 정식 항목이 없는 것은 여전히 라벨이 아니다
        for label in ['neck width', '목너비', '넥너비']:
            self.assertIsNone(size.canon_label(label))

    @staticmethod
    def _impossible_case(extra=()):
        """drop_impossible 에 넣을 작은 창고 — (out, rows). extra 는 (매장, 품목, 표) 로 덧붙일 남의 옷."""
        items = {
            # 코트 밑단 자리에 선 소매부리 값(kiimuir 발마칸 코트) — 비운다
            'coat': ('kiimuir', 'Outerwear', '발마칸 코트', {'어깨': [58.0], '가슴': [64.0], '소매길이': [58.5], '밑단': [11.3]}),
            # 멀쩡한 재킷 — 그대로
            'jacket': ('a', 'Outerwear', '울 재킷', {'총장': [70.0], '어깨': [48.0], '가슴': [56.0], '밑단': [54.0]}),
            # 크롭 재킷(hyein-seo Slashed Zip Jacket) — 작지만 맞는 밑단
            'crop': ('hyein-seo', 'Outerwear', 'Slashed Zip Jacket', {'총장': [36.5, 38.0], '화장': [80.0, 82.0], '가슴': [40.5, 43.0], '밑단': [23.5, 26.0]}),
        }
        for n, (brand, cat, sizes) in enumerate(extra):
            items[f'x{n}'] = (brand, cat, f'남의 옷 {n}', sizes)
        out = {u: {'brand_slug': b, 'source': 'html', 'size_names': None, 'sizes': {k: list(v) for k, v in s.items()}}
               for u, (b, c, nm, s) in items.items()}
        rows = {u: {'category': c, 'name': nm, 'brand_slug': b} for u, (b, c, nm, s) in items.items()}
        return out, rows

    def test_drop_impossible_does_not_move_with_other_stores(self):
        # 2026-12-09 — 문턱은 고정 표다. 예전에는 실행 때마다 창고 값의 0.5 백분위에서 다시 냈고, lingseoul 의 소매부리 값
        # 220여 개가 밑단 칸에서 빠지자 Outerwear 밑단 하한이 11.6 → 25.1 로 뛰어 무관한 14개 매장 44벌의 밑단이 비워졌다.
        out, rows = self._impossible_case()
        self.assertEqual(size.drop_impossible(out, rows), 1)
        self.assertNotIn('밑단', out['coat']['sizes'])
        self.assertEqual(out['coat']['sizes']['가슴'], [64.0])
        self.assertEqual(out['jacket']['sizes']['밑단'], [54.0])
        self.assertEqual(out['crop']['sizes']['밑단'], [23.5, 26.0])
        base = {u: e['sizes'] for u, e in out.items()}
        # 한 매장이 밑단 칸에 소매부리 값 300개를 들고 들어와도(= sizefix3 이전의 창고), 큰 값 300개를 들고 들어와도
        # 다른 매장 옷의 판정은 같다
        for brand, hem in [('lingseoul', 13.0), ('wide', 95.0)]:
            with self.subTest(brand=brand):
                extra = [(brand, 'Outerwear', {'총장': [80.0], '가슴': [55.0], '소매길이': [60.0], '밑단': [hem]})] * 300
                out2, rows2 = self._impossible_case(extra)
                size.drop_impossible(out2, rows2)
                self.assertEqual({u: out2[u]['sizes'] for u in base}, base)

    def test_drop_impossible_small_hem_vouched_by_chest(self):
        # 밑단이 하한보다 작아도 같은 줄 가슴의 0.48배 이상이면 옷이 통째로 작은 것이다(sizefix3 간접 44벌의 원문 대조)
        def run(cat, name, sizes, source='html'):
            out = {'u': {'brand_slug': 'b', 'source': source, 'size_names': None, 'sizes': {k: list(v) for k, v in sizes.items()}}}
            size.drop_impossible(out, {'u': {'category': cat, 'name': name, 'brand_slug': 'b'}})
            return out['u']['sizes']
        # glowny 비키니 탑 — 가슴 31.5 · 밑단 15.5(0.49). 가슴이 나란히 커지지 않는 줄(34 · 34)도 제 줄의 가슴으로 본다
        bikini = {'가슴': [31.5, 34.0, 34.0], '어깨': [30.5, 32.0, 33.5], '밑단': [15.5, 17.0, 18.5]}
        self.assertEqual(run('Tops', 'TRIANGLE BIKINI TOP', bikini), bikini)
        # diagonal 민소매 니트 — 가슴 33 · 밑단 17.5(0.53)
        knit = {'총장': [59.0], '가슴': [33.0], '밑단': [17.5], '암홀': [21.0]}
        self.assertEqual(run('Tops', 'SLIT KNIT SLEEVELESS', knit), knit)
        # hyein-seo 크롭 재킷 — 첫 사이즈의 밑단 23.5 는 Outerwear 하한(23.6) 아래지만 가슴 40.5 의 0.58배다
        crop = {'총장': [36.5, 38.0], '화장': [80.0, 82.0], '가슴': [40.5, 43.0], '밑단': [23.5, 26.0]}
        self.assertEqual(run('Outerwear', 'Slashed Zip Jacket', crop), crop)
        # 가슴 칸이 없으면 보증인이 없다 — etmon 재킷의 밀린 표(암홀 값 23.5 가 밑단에)는 가슴 61 의 0.39배라 비운다
        self.assertNotIn('밑단', run('Outerwear', 'Faux Leather Half Jacket', {'총장': [82.0], '어깨': [55.5], '가슴': [61.0], '암홀': [16.0], '밑단': [23.5]}))
        # 틀린 밑단은 그대로 비운다 — insane-garage 셔츠(목넓이 19 가 밑단에, 0.28) · nothingeverything 티(0.28) · 스웨터 14 ·
        # raive 셔츠(OCR 이 87.4 를 8.74 로) · amfeast 티(가슴 60 에 밑단 17)
        for cat, name, sizes in [
                ('Shirts', 'PINTUCKED HALF SLV SHIRT', {'총장': [53.0], '어깨': [68.3], '가슴': [67.2], '암홀': [31.0], '밑단': [19.0]}),
                ('Tops', 'TEE IN MUTSUKI', {'총장': [73.0], '어깨': [50.0], '가슴': [54.0], '소매길이': [23.0], '밑단': [15.0]}),
                ('Knitwear', 'OVERSIZED KID MOHAIR SWEATER', {'총장': [74.0], '어깨': [54.0], '가슴': [54.0], '소매길이': [64.0], '밑단': [14.0]}),
                ('Shirts', 'String Wrinkle Shirts', {'총장': [71.4], '가슴': [71.5], '어깨': [52.2], '소매길이': [56.9], '밑단': [8.74]}),
                ('Tops', 'HALF SLEEVES T SHIRTS', {'총장': [68.0], '어깨': [55.5], '가슴': [60.0], '밑단': [17.0]})]:
            with self.subTest(name=name):
                self.assertNotIn('밑단', run(cat, name, sizes))
        # ronron 의 한 칸씩 밀린 OCR 표(가슴 33 · 밑단 15 — 진짜 밑단은 33)는 0.45배라 살리지 않는다
        self.assertNotIn('밑단', run('Tops', 'HEART BUTTON SLEEVELESS', {'어깨': [32.0], '가슴': [33.0], '밑단': [15.0], '총장': [46.0]}))
        # ronron 2355 — OCR 이 「38cm 32cm 33.50170」을 나누면서 밑단 칸에 17 이 섰다.
        shifted = {'어깨': [32.0], '가슴': [33.5], '밑단': [17.0], '총장': [58.0]}
        self.assertNotIn('밑단', run('Tops', 'WRAP LONG SLEEVE', shifted, source='ocr'))
        self.assertNotIn('밑단', run('Tops', 'WRAP LONG SLEEVE', shifted, source='sibling'))
        # 가슴 칸이 제자리에 없으면 보증인이 못 된다 — 가슴도 밑단도 비운다
        got = run('Tops', '이상한 표', {'총장': [60.0], '어깨': [45.0], '소매길이': [60.0], '가슴': [20.0], '밑단': [12.0]})
        self.assertEqual(sorted(got), ['소매길이', '어깨', '총장'])
        # 기존 약속은 그대로 — 사람이 적은 표 · 제자리 라벨이 둘이 안 되는 표 · 반팔의 소매길이 · 표에 없는 품목은 건드리지 않는다
        coat = {'어깨': [58.0], '가슴': [64.0], '소매길이': [58.5], '밑단': [11.3]}
        self.assertEqual(run('Outerwear', '코트', coat, source='manual'), coat)
        self.assertEqual(run('Outerwear', '코트', {'가슴': [64.0], '밑단': [11.3]}), {'가슴': [64.0], '밑단': [11.3]})
        short = {'총장': [66.0], '어깨': [49.0], '가슴': [60.5], '소매길이': [11.0], '밑단': [11.3]}
        self.assertEqual(run('Outerwear', '유틸리티 숏슬리브 자켓', short), {k: v for k, v in short.items() if k != '밑단'})
        self.assertNotIn('소매길이', run('Outerwear', '플라이트 자켓', {'총장': [66.0], '어깨': [49.0], '가슴': [60.5], '소매길이': [8.0]}))
        self.assertEqual(run('Shoes', '부츠', {'총장': [5.0], '가슴': [5.0], '어깨': [5.0]}), {'총장': [5.0], '가슴': [5.0], '어깨': [5.0]})

    def test_drop_impossible_keeps_plac_short_denim_lengths(self):
        chart = {'_names': ['24', '25', '26', '27', '28'],
                 '허리': [31.5, 32.8, 34.0, 35.3, 36.5],
                 '밑단': [18.1, 18.8, 19.5, 20.2, 20.9],
                 '총장': [49.5, 50.0, 50.5, 51.0, 52.5]}
        out = {'u': {'source': 'html', 'sizes': size.normalize_html(chart, 'plac')}}
        rows = {'u': {'category': 'Denim', 'name': '마리 T29 블랙'}}
        self.assertEqual(size.drop_impossible(out, rows), 0)
        self.assertEqual(out['u']['sizes']['총장'], chart['총장'])

    def test_drop_impossible_keeps_five_cm_knit_cuff(self):
        # PLAC 썸데이즈 플러피 가디건 두 색의 HTML 표.
        chart = {'총장': [64.0], '어깨': [59.0], '가슴': [57.5], '밑단': [51.0],
                 '소매길이': [56.0], '소매단': [5.0]}
        out = {'u': {'source': 'html', 'sizes': size.normalize_html(chart, 'plac')}}
        rows = {'u': {'category': 'Knitwear', 'name': '썸데이즈 플러피 가디건'}}
        self.assertEqual(size.drop_impossible(out, rows), 0)
        self.assertEqual(out['u']['sizes'], chart)

    def test_drop_impossible_table_is_sane(self):
        # 표의 모든 칸은 (하한 < 상한)이고 품목은 상품표의 category 값이다
        for cat, lim in size._DI_LIMITS.items():
            for lab, (lo, hi) in lim.items():
                with self.subTest(cat=cat, lab=lab):
                    self.assertLess(0, lo)
                    self.assertLess(lo, hi)
        self.assertLessEqual(size.GARMENT_LABELS, set(size._DI_LIMITS))


if __name__ == '__main__':
    unittest.main()
