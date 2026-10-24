from bs4 import BeautifulSoup

import crawl_cafe24 as crawl
from crawl_shopify import _height_is_length
import size_from_ocr as size


def test_model_and_free_measurements_share_a_line():
    body = ("JULIA : Height 178cm Bust 83cm Waist 61cm Hips 89cm "
            "BRIGITTE : Heigh 173cm Bust 79cm Waist 58cm Hips 91cm "
            "One size Waist 32cm Length 104cm Thigh 37cm Hem 30cm")
    saved = {"waist": [61.0], "length": [104.0], "thigh": [37.0], "hem": [30.0]}
    cleaned = size._without_model_cells(saved, body)
    assert "waist" not in cleaned
    candidate = size.normalize_html(size.reparse_thin_table(cleaned, body), "as-if-calie",
                                    {("as-if-calie", "허리")})
    assert candidate == {"허리": [32.0], "총장": [104.0], "허벅지": [37.0], "밑단": [30.0]}


def test_fill_gaps_reads_only_garment_measurements():
    body = ("FREE Length 48 Shoulder 39 Chest 46 Hem 43 "
            "Height 172.5 / Bust 75 / Waist 58 / Hips 90 Model is wearing a Free size.")
    current = {"총장": [48.0], "어깨": [39.0]}
    candidate = size.normalize_html(crawl.extract_size_table(body))
    assert size.fill_gaps(current, [candidate]) == {
        "총장": [48.0], "어깨": [39.0], "가슴": [46.0], "밑단": [43.0],
    }


def test_saved_cell_blanking_keeps_position_and_genuine_equal_measurement():
    body = ("SIZE S M\n총장 50 52\nChest 44 45\nWaist 30 34\n"
            "Height 170 Bust 88 Waist 60 Hip 90")
    saved = {"_names": ["S", "M"], "총장": [50, 52], "가슴": [44, 45], "허리": [60, 34]}
    assert size._without_model_cells(saved, body)["허리"] == [None, 34]
    assert size._without_model_cells(saved, body, folded=True)["가슴"] == [44, 45]
    assert not size.model_only_table(body, {"가슴": [44], "허리": [30]})


def test_paired_cm_and_inch_model_text_stops_before_waist():
    text = ('MODEL SIZE: HEIGHT 170CM / BUST 72CM(28") / WAIST 57CM(22.5") / HIPS 88CM(34.5") '
            'FREE WAIST 32 LENGTH 100 HEM 44')
    assert crawl.extract_size_table(text) == {"waist": [32.0], "length": [100.0], "hem": [44.0]}


def test_ocr_keeps_real_measurements_on_same_line():
    text = ("HEIGHT 170 / BUST 80 / WAIST 60 / HIPS 86  "
            "FREE: 총장 101 / 허리 32 / 엉덩이 45 / 밑단 50")
    cleaned = size.blank_model_lines(text)
    assert "WAIST 60" not in cleaned
    assert "FREE: 총장 101 / 허리 32 / 엉덩이 45 / 밑단 50" in cleaned


def test_structured_model_table_does_not_mask_garment_table():
    model = ("<table><tr><th>Model</th><th>Height</th><th>Chest</th><th>Waist</th><th>Hip</th></tr>"
             "<tr><td>A</td><td>173</td><td>81</td><td>59</td><td>85</td></tr></table>")
    garment = ("<table><tr><th>Size</th><th>Length</th><th>Waist</th></tr>"
               "<tr><td>S</td><td>91</td><td>32</td></tr></table>")
    soup = BeautifulSoup(model + garment, "lxml")
    assert crawl._extract_size_soup(soup) == {"length": [91.0], "waist": [32.0], "_names": ["S"]}
    assert len(soup.find_all("table")) == 2
    assert crawl.extract_size_any(_height_is_length(model)) == {}


def test_cached_structured_measurements_survive_numeric_coincidence():
    body = "MODEL SIZE Height 171cm / Chest 39.5cm / Waist 30cm"
    old = {"_names": ["S", "M"], "총장": [52, 53], "가슴": [39.5, 42], "밑단": [55, 58]}
    assert size.clean_html_table(old, body) == old


def test_recover_hip_width_from_korean_garment_line():
    body = ("Size (one size) 허리 단면 38 / 힙 단면 49 / 허벅지 단면 32 / 총장 108 "
            "모델사이즈 (cm) 키 173 / 가슴 76 / 허리 59 / 힙 84")
    assert crawl.extract_size_table(body)["힙단면"] == [49.0]


def test_two_fitting_models_do_not_become_two_garment_sizes():
    body = ("SIZE(CM) M 어깨 47 가슴 53 소매 18.5 총장 68 L 어깨 49 가슴 55 소매 19.5 총장 69 "
            "MODEL FEMAIL 172CM BUST 82 WAIST 60 HIP 89 M SIZE MALE 182CM BUST 85 WAIST 72 HIP 91 L SIZE")
    found = crawl.extract_size_table(body)
    assert "waist" not in found and "hip" not in found
    assert found["가슴"] == [53.0, 55.0]


def test_height_typos_and_explicit_garment_band_width():
    body = ("SIZE 총장 53 밑위 30 허리밴딩 폭 33 (cm) "
            "MODEL EIGHT 174 / BUST 30.2 / WAIST 24 / HIPS 35.5")
    raw = crawl.extract_size_table(body)
    assert size.normalize_html(raw)["허리"] == [33.0]
    assert "waist" not in raw
    assert crawl.extract_size_table("Model : HEIGH T 173 BUST 30 WAIST 24 HIPS 34") == {}


def test_old_mixed_table_stays_clean_when_chest_is_a_garment_anchor():
    body = ("SIZE FREE 가슴 42 총길이 39 끈 98 "
            "MODEL(SHORT HAIR) 174CM BUST 76 WAIST 57 HIP 87 FREE/M SIZE "
            "MODEL(MID HAIR) 168CM BUST 72 WAIST 57 HIP 84 FREE/M SIZE "
            "MODEL(LONG HAIR) 169CM BUST 76 WAIST 58 HIP 87 FREE/M SIZE")
    old = {"가슴": [42.0], "총길이": [39.0], "waist": [57.0, 57.0, 58.0], "hip": [87.0, 84.0, 87.0]}
    assert size.clean_html_table(old, body) == {"가슴": [42.0], "총길이": [39.0]}


def test_one_garment_measurement_survives_in_old_unnamed_table():
    body = ("SIZE FREE 버클가로 6.5 버클세로 3 벨트 폭 2.3 총길이 101 "
            "MODEL(BROWN HAIR) 170CM BUST 81 WAIST 62 HIP 90 FREE/M SIZE")
    old = {"총길이": [101.0], "waist": [62.0], "hip": [90.0]}
    assert size.clean_html_table(old, body) == {"총길이": [101.0]}


def test_height_named_cached_model_table_yields_to_garment_rows():
    body = ("SIZE S 총장 113 허리 32 밑위 29.5 힙 44 밑단 20(cm) "
            "M 총장 113 허리 36 밑위 30 힙 48 밑단 21.5(cm) "
            "MODEL HEIGHT 174 / BUST 30.2 / WAIST 24 / HIPS 35.5 "
            "HEIGHT 163 / BUST 32 / WAIST 24 / HIPS 36")
    old = {"bust": [30.2, 32], "waist": [24, 24], "hips": [35.5, 36],
           "_names": ["HEIGHT 174", "HEIGHT 163"]}
    assert size.clean_html_table(old, body) == {}
    normalized = size.normalize_html(size.reparse_thin_table({}, size.blank_model_runs(body)))
    assert normalized["총장"] == [113, 113]
    assert normalized["허리"] == [32, 36]
    assert normalized["엉덩이"] == [44, 48]


def test_clean_model_only_cached_table_with_no_garment_size():
    body = ("Robert: M size fitting Height 177 / Chest 88 / Waist 71 / Hip 83 "
            "Seungmin: S size fitting Height 166 / Chest 77 / Waist 58 / Hip 85")
    old = {"chest": [88, 77], "waist": [71, 58], "hip": [83, 85],
           "_names": ["Height 177", "Height 166"]}
    assert size.clean_html_table(old, body) == {}
    assert not crawl.extract_size_table(body)


def test_joined_fitting_and_height_in_duplicate_crawl_text():
    body = ("Wearing sizeBuktop: L size fittingHeight 182 / Chest 88 / Waist 74 / Hip 85"
            "An: M size fittingHeight 171 / Chest 82 / Waist 62 / Hip 87"
            " Wearing size Buktop: L size fitting Height 182 / Chest 88 / Waist 74 / Hip 85")
    assert crawl.extract_size_table(body) == {}


def test_ocr_two_model_heights_and_merged_body_rows():
    body = ("SIZE FREE\nSHOULDER CHEST LENGTH\n49CM 50.5CM 55CM\n"
            "HEIGHT 175¢M HEIGHT 175¢M\n"
            "BUST 75CM / WAIST 60CM / HIP 88CM 0087 77CM / WAIST 61CM / HIP 88CM\n"
            "CAUTION")
    assert size.from_ocr(body) == (["FREE"], {"어깨": [49.0], "가슴": [50.5], "총장": [55.0]})


def test_single_body_value_before_shoe_size_is_a_person():
    import model_measurements as m
    text = "키: 187CM / Waist : 281 / 신발 : 275MM\n총장 77.8 어깨 51"
    out = m.blank_model_runs(text)
    assert "Waist" not in out and "총장 77.8 어깨 51" in out
    keep = "키: 187CM / Waist : 28\n총장 77.8"
    assert m.blank_model_runs(keep) == keep
