import unittest

from product_desc import mix


class MaterialFormatsTest(unittest.TestCase):
    def assert_material(self, text, *groups):
        self.assertEqual(mix(text)[0], [{"p": part, "v": [list(pair) for pair in values]}
                                        for part, values in groups])

    def test_only_parts_totaling_exactly_100_are_returned(self):
        self.assert_material("겉감: 면 100% 안감: 폴리에스터 66% 면 35%",
                             ("겉감", (("코튼", 100),)))
        self.assert_material("겉감: 면 88% 안감: 폴리에스터 100%",
                             ("안감", (("폴리에스터", 100),)))
        self.assert_material("소재: Cotton 58.9% Polyester 41.19%")
        self.assert_material("소재: Wool 16.5% Wool 25.85% Cotton 57.65%",
                             ("", (("울", 42.35), ("코튼", 57.65))))

    def test_unambiguous_fiber_names(self):
        self.assert_material("FABRIC TASMANIA WOOL 68% CASHLIKE NYLON 22% CASHMERE 10%",
                             ("", (("울", 68), ("나일론", 22), ("캐시미어", 10))))
        self.assertEqual(mix("RAYON 레이온 72% POLYBUTYLENE TEREPHTHALATE 폴리부틸렌 테레프탈레이트 28%",
                             ocr=True)[0], [{"p": "", "v": [["레이온", 72], ["폴리에스터", 28]]}])
        self.assert_material("SHELL: COTTON 89%, POLYESTER 6%, Regenerated cellulose fiber 5%")

    def test_care_after_material(self):
        self.assert_material("Fabric 겉감: 면 100% 이 제품은 반드시 뒤집어서 손세탁하십시오.",
                             ("겉감", (("코튼", 100),)))
        self.assert_material("Fabric 겉감: 면 99% 이 제품은 반드시 뒤집어서 손세탁하십시오.")
        self.assert_material("Fabric 겉감: 면 100% 이 제품은 반드시 뒤집어서 손세탁하십시오라는 문구만 예시입니다.")
        self.assert_material("Fabric 겉감: 면 100%인 경우 반드시 뒤집어서 손세탁하십시오.")

    def test_short_part_names(self):
        self.assert_material("겉 : TENCEL 81% WOOL 9% SPAN 10% 속 : RAYON 94% SPAN 6%",
                             ("겉감", (("텐셀", 81), ("울", 9), ("스판덱스", 10))),
                             ("안감", (("레이온", 94), ("스판덱스", 6))))
        self.assert_material("겉: Cotton 100% 속: Rayon 98%")
        self.assert_material("겉: Cottn 100% 속: Rayon 100%")
        self.assert_material("소재 앞판: 레이온 60%, 울 40% 뒷판: 폴리에스터 100%",
                             ("겉감 앞판", (("레이온", 60), ("울", 40))),
                             ("겉감 뒷판", (("폴리에스터", 100),)))
        self.assert_material("FABRIC OUTSHELL: NYLON 100% COLOR COMBINATION: COTTON 100%",
                             ("겉감", (("나일론", 100),)), ("배색", (("코튼", 100),)))

    def test_shared_material_with_middle_dot(self):
        self.assert_material("소재 겉감·안감: 나일론 100% / 충전재: 폴리에스터 100%",
                             ("겉감", (("나일론", 100),)), ("안감", (("나일론", 100),)),
                             ("충전재", (("폴리에스터", 100),)))
        self.assert_material("소재 겉감·안감: 나일론 98%")

    def test_number_first_groups(self):
        self.assert_material(
            "Details\nMaterial : 65% Cotton 30% Polyester 5% Spandex, 55% Linen 45% Rayon, 100% Cotton\nSize guide",
            ("원단 1", (("코튼", 65), ("폴리에스터", 30), ("스판덱스", 5))),
            ("원단 2", (("린넨", 55), ("레이온", 45))), ("원단 3", (("코튼", 100),)))
        self.assert_material(
            "Details\nMaterial : 67% Cupro 33% Nylon, 100% Polyester, 81% Cotton 19% Polyester [100% Polyester]",
            ("원단 1", (("큐프라", 67), ("나일론", 33))), ("원단 2", (("폴리에스터", 100),)),
            ("원단 3", (("코튼", 81), ("폴리에스터", 19))), ("원단 4", (("폴리에스터", 100),)))

    def test_incomplete_or_ambiguous_groups(self):
        for body in ("100% Cotton, 98% Rayon", "100% Cotton, 100% Rayonnn",
                     "100% Cotton 100% Rayon", "100% Cotton, 100% Rayon [100% Polyester",
                     "100% Cotton, 100% Rayon [100% Polyester] [100% Silk]",
                     "100% Cotton, Red: 100% Rayon", "100% Cotton / Wool / 100% Rayon"):
            with self.subTest(body=body):
                self.assert_material("Material: " + body)
