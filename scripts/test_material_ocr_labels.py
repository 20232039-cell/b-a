import unittest
from unittest.mock import patch

import product_desc as desc


class MaterialOcrLabelTest(unittest.TestCase):
    def test_label_and_line_breaks(self):
        text = '섬유의 조성\n겉감 폴리에스터\n65%\n면\n35%\n안감 나일론\n100%\n세탁방법: 단독 손세탁'
        expected = [{'p': '겉감', 'v': [['폴리에스터', 65], ['코튼', 35]]},
                    {'p': '안감', 'v': [['나일론', 100]]}]
        material, state, span = desc.mix(text, ocr=True)
        self.assertEqual((material, state), (expected, 'ok'))
        self.assertIn('폴리에스터\n65%', text[slice(*span)])
        self.assertEqual(desc.mix('겉감 폴리에스터 65% 면 35%', ocr=True)[0], expected[:1])

    def test_exact_checked_ocr_only(self):
        text = 'FABRIC\nCOTTON 28% TENCLE 67% SPAN 5%\nMODEL\n176CM'
        expected = [{'p': '', 'v': [['코튼', 28], ['텐셀', 67], ['스판덱스', 5]]}]
        # 기존 경로가 읽은 후보가 없을 때에만 새 라벨 경로를 사용한다.
        with patch.object(desc, '_mix_candidates', return_value=([], 0, {'parts': set(), 'ev': []})):
            self.assertEqual(desc.mix(text, ocr=True)[0], expected)
            self.assertEqual(desc.mix(text, ocr=False)[0], [])
        for bad in ('TENCLE 66%', 'TENCLE 6O%', 'TENCLE 6/%', 'UNKNOWN 67%'):
            self.assertEqual(desc._ocr_label_candidate(text.replace('TENCLE 67%', bad)), [])

    def test_bilingual_and_multiple_named_parts(self):
        text = ('Fabric\nOUTER FABRIC 겉감 : POLYESTER 플리에스터 100%\n'
                'POCKET FABRIC 주머니감 : NYLON 나일론 100%\nSize')
        expected = [{'p': '겉감', 'v': [['폴리에스터', 100]]},
                    {'p': '포켓감', 'v': [['나일론', 100]]}]
        self.assertEqual(desc.mix(text, ocr=True)[0], expected)
        for bad in (text.replace('NYLON 나일론', 'NYLON 면'), text.replace('나일론 100%', '나일론 90%'),
                    text.replace('주머니감', '안감')):
            self.assertEqual(desc._ocr_label_candidate(bad), [])

    def test_care_and_reversed_cells(self):
        text = 'FABRIC\nDRY CLEAN ONLY\n[BODY] 95% Polyester 5% Spandex\n[SLEEVE] 100% Cotton\nSIZE'
        expected = [{'p': '겉감', 'v': [['폴리에스터', 95], ['스판덱스', 5]]},
                    {'p': '소매', 'v': [['코튼', 100]]}]
        self.assertEqual(desc._ocr_label_candidate(text)[0]['m'], expected)

    def test_shell_and_lining_caption_noise(self):
        text = ('COMPOSITION\n- COLOR IVORY / BLACK\n- FABRIC SHELL(2#2!)\n'
                'WOOL 75%, NYLON 13%, RAYON 12%\nLINING(2E24) : POLYESTER 100%\n- DETAIL INFO')
        material, state, _ = desc.mix(text, ocr=True)
        self.assertEqual(state, 'ok')
        self.assertEqual(material, [
            {'p': '겉감', 'v': [['울', 75], ['나일론', 13], ['레이온', 12]]},
            {'p': '안감', 'v': [['폴리에스터', 100]]},
        ])

    def test_unidentified_rows_and_alternative_blends(self):
        for text in (
            'FABRIC\nCOTTON 100%\nPOLYESTER 100%\nCARE',
            'FABRIC\n[BLACK] COTTON 100%\n[WHITE] POLYESTER 100%\nSIZE',
            '겉감 면 100%\n안감 나일론 0O%\n세탁방법',
            'FABRIC\nCOTTON 100% 소재인 경우 손세탁\nCARE',
            'FABRIC\nWOOL 50% POLYETER 50%\nCARE',
            'LINING: Nylon 100%\nSIZE',
        ):
            self.assertEqual(desc._ocr_label_candidate(text), [], text)
