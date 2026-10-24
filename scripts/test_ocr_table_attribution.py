from size_from_ocr import _etmon_positioned, _lartisan_ocr, from_ocr


def test_free_size_holds_unreadable_header_slot():
    text = """| (CM) 총장 어깨 가슴 소매길이 소매부리 ore 밑단
FREE SIZE 51 39 45 62 9 22 36"""
    names = ["FREE"]
    prior = {"총장": [51], "어깨": [39], "가슴": [45], "소매길이": [62],
             "소매단": [9], "밑단": [22]}
    assert _etmon_positioned(text, names, prior) == (names, {**prior, "밑단": [36]})


def test_positioned_table_keeps_length_and_decimal_colon():
    text = """(CM) 총장 어깨 가슴 허리 밑단 Se 소매길이 소매부리
FREE SIZE 107 38.5 39:5 34 50 18 60 9.5"""
    prior = {"총장": [38.5], "어깨": [39.5], "가슴": [34], "허리": [50],
             "밑단": [18], "소매길이": [60], "소매단": [9.5]}
    assert _etmon_positioned(text, ["FREE"], prior) == (
        ["FREE"], {"총장": [107], "어깨": [38.5], "가슴": [39.5], "허리": [34],
                   "밑단": [50], "소매길이": [60], "소매단": [9.5]})


def test_positioned_table_rejects_unpaired_width_and_conflicting_tables():
    head = "(CM) 총장 어깨 가슴 소매길이 소매부리 ore 밑단"
    prior = {"총장": [51], "어깨": [39], "가슴": [45], "밑단": [22]}
    row = "FREE SIZE 51 39 45 62 9 22 36"
    assert _etmon_positioned(f"{head}\n{row} 10", ["FREE"], prior) is None
    assert _etmon_positioned(f"{head}\n{row}\n{head}\n{row[:-2]}38", ["FREE"], prior) is None


def test_lartisan_distinguishes_hip_garment_and_bare_model_inches():
    text = """SIZE GUIDE (cm) FREE
WAIST 33cm
HIPS 57cm
RISE LENGTH 31cm
LENGTH 106.5cm
* 사이즈 측정은 위치에 따라 오차가 생길 수 있습니다.
Heigt 173
Bust 28
Woist 22
Hip 33
Shoes 250"""
    corrected = _lartisan_ocr(text)
    _, sizes = from_ocr(corrected)
    assert sizes["엉덩이"] == [57]
    assert sizes["허리"] == [33]
    assert "가슴" not in sizes


def test_lartisan_preserves_size_guide_without_model_block():
    text = """SIZE GUIDE (cm) FREE
WAIST 33cm
HIP 39cm
LENGTH 68cm
Heigt 173
Hips 39"""
    assert _lartisan_ocr(text) == text


def test_separate_cm_heading_keeps_only_aligned_labels():
    from size_from_ocr import parse_ocr_cm_table

    text = """SIZE
(CM)
SIZE 총 기장 Qa#0| 가슴 둘레 ee Sell
XS 65 23.5 75 201
S 67 25 80 204
M 69 26.5 85 209
*측정 방법과 위치에 따라 약간의 실측 오차가 생길 수 있습니다."""
    assert parse_ocr_cm_table(text, ["S"]) == (["S"], {"총장": [67], "가슴": [40]})
    assert parse_ocr_cm_table(text, ["S", "L"]) is None
    assert parse_ocr_cm_table(text.replace("Qa#0|", "Qa d0 |"), ["S"]) is None
    assert parse_ocr_cm_table(text + "\n" + text.replace("80 204", "82 204"), ["S"]) is None


def test_separate_cm_heading_does_not_shift_or_guess_a_value():
    from size_from_ocr import parse_ocr_cm_table

    text = """(CM)
SIZE 총장 MeO] AS 둘레 소매 길이
XS
S 81 68 152 54
M 83 69.5 157 56
*측정 방법에 따라 오차가 생길 수 있습니다."""
    assert parse_ocr_cm_table(text, ["S", "M"]) == (
        ["S", "M"], {"총장": [81, 83], "소매길이": [54, 56]})
    assert parse_ocr_cm_table(text.replace("152 54", "54"), ["S", "M"]) is None
    assert parse_ocr_cm_table(text.replace("S 81", "6 81"), ["S", "M"]) is None
    assert parse_ocr_cm_table(text.replace("54", "540"), ["S", "M"]) == (
        ["S", "M"], {"총장": [81, 83], "소매길이": [None, 56]})
