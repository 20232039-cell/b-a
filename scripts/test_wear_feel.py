import unittest

import wear_feel


class SeasonOfTest(unittest.TestCase):
    def test_store_text(self):
        self.assertEqual(wear_feel.season_of("간절기에 활용하기 좋은 간절기 아이템입니다."), ["봄", "가을"])
        self.assertEqual(wear_feel.season_of("겨울 시즌 깊이 있는 스타일을 완성해 줄 자켓"), ["겨울"])

    def test_review_is_not_store_value(self):
        # steady-everywear-1557 — 상세 글에 섞인 후기
        txt = ("리뷰 0 김**** 2026-09-20 조회 0 0 6 얇은 롱슬 [1] 키: 172 몸무게: 73 사이즈: 1 평소 사이즈:95 or 100"
               "얇고 사진보다 찐한 올리브색이고 간절기에 아주 잘어울리고단품으로 추천 리뷰 0 김****")
        self.assertEqual(wear_feel.season_of(txt), [])

    def test_range(self):
        self.assertEqual(wear_feel.season_of("봄부터 여름까지 착용 가능한 시원한 소재"), ["봄", "여름"])
        self.assertEqual(wear_feel.season_of("가을~겨울 시즌 아우터"), ["가을", "겨울"])
        self.assertEqual(wear_feel.season_of("가을부터 봄까지 입기 좋은 니트"), ["봄", "가을", "겨울"])

    def test_release_collection_is_separate_from_wearing_season(self):
        self.assertEqual(wear_feel.season_of("2024 가을-겨울 시즌 컬렉션 요소를 적용한 진스."), [])
        self.assertEqual(wear_feel.season_of("2024 가을-겨울 컬렉션의 진스. 여름철에도 편한 소재."), ["여름"])

    def test_feel_skips_body_weight(self):
        self.assertNotIn("무게", wear_feel.feel_of("키: 175 몸무게: 68 사이즈: 2 가볍고 좋아요"))
        self.assertEqual(wear_feel.feel_of("1808의 가벼운 중량감이 느껴지며").get("무게"), "가벼움")



class FeelOfTest(unittest.TestCase):
    """2026-11-09 코덱스 검수 300벌에서 나온 틀린 꼴."""
    f = staticmethod(wear_feel.feel_of)

    def test_pre_word_must_touch_key(self):
        # 「좋은」이 몇 자 앞 다른 말을 꾸미면 신축성 값이 아니다(PRE 괄호 버그)
        self.assertEqual(self.f("활용하기 좋은 셔츠 신축성 없음 비침 중간 두께감 얇음").get("신축성"), "없음")
        self.assertEqual(self.f("신축성 중간 비침 중간 두께감 얇음").get("두께"), "얇음")
        self.assertEqual(self.f("은은한 광택감이 매력적인 원단").get("광택"), "약간")

    def test_stretch_of_a_part(self):
        self.assertNotIn("신축성", self.f("신축성 있는 이밴드가 내장되어 있는 소매 커프스 사양"))
        self.assertNotIn("신축성", self.f("피부에 편안한 원단과 신축성있는 죠거밴딩"))
        self.assertNotIn("신축성", self.f("소매와 밑단을 신축성이 뛰어난 커버 스티치 봉제 방식으로 마감"))
        self.assertEqual(self.f("신축성 좋음 / 두께 보통").get("신축성"), "좋음")

    def test_stretch_of_lace_tape(self):
        trim = "신축성 있는 레이스 테이프를 네크라인에 덧댔습니다."
        self.assertNotIn("신축성", self.f(trim))
        self.assertEqual(self.f(trim + "\n신축성이 우수한 원단입니다.").get("신축성"), "좋음")

    def test_lining_of_a_size_or_original_design(self):
        self.assertNotIn("안감", self.f("XS(F) 사이즈는 메쉬 안감이 없습니다."))
        self.assertNotIn("안감", self.f("안감 없음 (L 사이즈만 안감 있음)"))
        original = "안감이 없는 오리지널과 다르게 원단을 바꿨습니다."
        self.assertNotIn("안감", self.f(original))
        self.assertEqual(self.f(original + "\n안감: 폴리에스터 100%").get("안감"), "있음")
        self.assertEqual(self.f("안감이 없는 오리지널과 다르게 코튼 혼방의 안감을 배치하였습니다.").get("안감"), "있음")
        self.assertNotIn("안감", self.f("안감이 없는 오리지널과 다르게 주머니에만 안감을 배치하였습니다."))
        self.assertEqual(self.f("안감이 없습니다.").get("안감"), "없음")

    def test_broken_thickness_choices(self):
        self.assertNotIn("두께", self.f("두께 ae 적당 FAs"))
        self.assertNotIn("두께", self.f("두께 ee 적당 ene"))
        self.assertEqual(self.f("두께: 적당").get("두께"), "보통")

    def test_stretch_presence_and_degree_in_separate_statements(self):
        row = "신축성-있음｜계절감-봄/여름｜촉감-적당함"
        self.assertNotIn("신축성", self.f(row))
        self.assertEqual(self.f("적당한 신축성으로 조이지 않고 편안합니다.\n" + row).get("신축성"), "약간")
        self.assertNotIn("신축성", self.f("신축성이 느껴져 군살은 적당히 잡아주면서 편안합니다.\n" + row))

    def test_sheer_degree(self):
        self.assertEqual(self.f("약간의 비침이 있는 밀도의 소재").get("비침"), "약간")
        self.assertNotIn("비침", self.f("퓨어 화이트 덕 다운으로 비침 현상을 최소화하였으며"))
        self.assertNotIn("비침", self.f("밝은 컬러감으로 비침이 없지 않아 속바지를 권장"))

    def test_purpose_and_conditional_sheerness_do_not_state_degree(self):
        self.assertNotIn("비침", self.f("비침방지용 이너 원피스 세트"))
        self.assertNotIn("비침", self.f("비치지않도록 컬러 매칭 안감이 덧대어져"))
        self.assertNotIn("비침", self.f("비침이 약간 있을 수 있습니다."))
        self.assertEqual(self.f("비치지 않습니다").get("비침"), "없음")
        self.assertEqual(self.f("비침 없음").get("비침"), "없음")
        self.assertEqual(
            self.f("변형이나 수축이 되지 않도록, 2중 봉제와 덤블 워싱 가공 처리 - 두께감 보통 / 비침 없음 / 신축성 없음").get("비침"),
            "없음",
        )

    def test_partial_sheerness_does_not_describe_the_whole_garment(self):
        self.assertNotIn("비침", self.f(
            "몸판은 원단을 두 겹으로 구성해 비침 없이 착용할 수 있습니다. "
            "소매는 한 겹으로 구성해 메쉬 벨벳 특유의 은은한 시스루 텍스처를 살렸습니다."))
        self.assertNotIn("비침", self.f("비침: 부분있음 (안감 없는 부분은 비침 약간 있습니다)"))
        self.assertEqual(self.f("비침 없이 편안하게 착용할 수 있습니다.").get("비침"), "없음")

    def test_light_color_sheerness_on_a_dark_product(self):
        row = "두께감 보통 / 비침 약간 있음(밝은 컬러 기준) / 신축성 좋음"
        self.assertNotIn("비침", self.f(row, color="블랙"))
        self.assertEqual(self.f(row, color="화이트").get("비침"), "약간")
        self.assertEqual(self.f(row).get("비침"), "약간")
        self.assertEqual(self.f(row + "\n비침 없음", color="차콜").get("비침"), "없음")

    def test_shared_size_variance_is_not_stretch(self):
        self.assertNotIn("신축성", self.f("니트 및 신축성이 있는 제품은 2~5cm 오차가 발생할 수 있습니다."))
        self.assertEqual(self.f("신축성이 좋은 원단으로 제작했습니다. 실측 오차가 생길 수 있습니다.").get("신축성"), "좋음")
        self.assertEqual(self.f("고밀도 신축성 좋은 원단 · 후가공 바이오워싱 *측정 방법에 따라 오차 발생").get("신축성"), "좋음")
        self.assertNotIn("신축성", self.f("신축성 있는 소재로 통건조가 불가합니다."))

    def test_unlined_finish_is_a_whole_garment_statement(self):
        self.assertTrue(wear_feel.has_unlined_finish("밀도있는 소재감으로 안감없이 가볍게 마감"))
        self.assertFalse(wear_feel.has_unlined_finish("앞판 제외 안감 없이 제작했습니다."))

    def test_other_context(self):
        self.assertNotIn("신축성", self.f("모공이 작아 촉감이 곱고 탄성과 내구성이 뛰어납니다"))
        self.assertNotIn("무게", self.f("안감으로는 겉감보다 조금 더 무게감이 있는 소재로"))
        self.assertNotIn("광택", self.f("버튼을 사용해 은은한 광택과 고급스러운 디테일"))
        self.assertEqual(self.f("신축성 낮음 / 두께 보통").get("신축성"), "약간")

    def test_thread_and_tassel_properties_are_not_garment_properties(self):
        self.assertNotIn("신축성", self.f("단추 기둥감기 실은 탄성이 있음으로 느슨하게 풀렸을 경우"))
        self.assertNotIn("두께", self.f("다양한 컬러와 두께감 있는 수술 장식으로 연출"))
        self.assertEqual(self.f("두께감 있는 면 원단을 사용했습니다").get("두께"), "두꺼움")

    def test_stretch_degree_before_the_label_and_reduced_weight(self):
        self.assertEqual(self.f("살짝 신축성이 있어 활동하기 좋음").get("신축성"), "약간")
        self.assertNotIn("무게", self.f("일반적인 무스탕의 묵직한 무게감을 덜어내고"))
        self.assertEqual(self.f("가벼운 무게감으로 부담을 덜어줍니다.").get("무게"), "가벼움")


    def test_qualified_lining_material(self):
        for row in (
            "안감(몸판) : 면 (COTTON) 100%",
            "안감 (소매) : 면 (COTTON) 50% 폴리에스터 (POLYESTER) 50%",
        ):
            with self.subTest(row=row):
                self.assertEqual(self.f(row).get("안감"), "있음")

    def test_qualified_lining_without_proof(self):
        for row in (
            "안감(주머니) : 면 (COTTON) 100%",
            "포켓 안감: 면 100%",
            "안감(몸판) : 폴리에스터 (POLYESTER) 40%",
            "안감(소매) : 없음 있음",
        ):
            with self.subTest(row=row):
                self.assertNotIn("안감", self.f(row))
        self.assertNotEqual(self.f("안감(몸판): 면 (COTTON) 100%\n안감: 없음").get("안감"), "있음")


if __name__ == "__main__":
    unittest.main()


def test_lining_mark_in_written_size_rows():
    from wear_feel import has_lined_size_rows

    positive = "S : 총기장 38 / 밑단 49 / 안감 O M : 총기장 40 / 밑단 51 / 안감 O MODEL INFO"
    assert has_lined_size_rows(positive)
    assert not has_lined_size_rows(positive.replace("밑단 51 / 안감 O", "밑단 51 / 안감 X"))
    assert not has_lined_size_rows(positive + " 안감 : 없음")
    assert not has_lined_size_rows("안감 O / 비침 X")
    assert not has_lined_size_rows("밑단 49 / 안감 O X")
