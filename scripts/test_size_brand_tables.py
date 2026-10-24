import json

from size_from_ocr import _merge_verified_table, _verified_table
from stores.doucan import _direct


def verify(brand, category, raw, *, name="", options="", detail="", texts=(), shared=()):
    return _verified_table(
        {"size_table": raw, "detail_text": detail},
        {"brand_slug": brand, "category": category, "name": name, "options": options},
        list(texts), set(shared),
    )


def test_glowny_preserves_product_specific_axes():
    raw = {"length": [5.5, 6], "hem": [29, 31.5], "_names": ["S (cm)", "M (cm)"]}
    table = "FRONT LENGTH | 5.5 | 6\nFRONT HEM | 29 | 31.5\nHeight 171 / Bust 88 / Waist 60"
    got = verify("glowny", "Tops", raw, name="Waffle Bikini Top", texts=[table])
    assert got["size_names"] == ["S", "M"]
    assert got["sizes"] == {"앞길이": [5.5, 6], "앞밑단": [29, 31.5]}
    assert verify("glowny", "Tops", raw, name="Waffle Bikini Top", texts=["FRONT WAIST | 21 | 23"]) is None


def test_badblood_keeps_short_thong_length_with_waist():
    raw = {"총장": [19, 19], "허리단면": [31, 33], "_names": ["S", "M"]}
    text = "SIZE (총장 / 허리 단면) S l 19cm / 31cm M l 19cm / 33cm MODEL INFO"
    got = verify("badblood", "Pants", raw, name="레이스 티팬티", detail=text)
    assert got["sizes"] == {"총장": [19, 19], "허리": [31, 33]}
    assert verify("badblood", "Pants", raw, name="울 슬랙스", detail=text) is None


def test_doucan_slash_rows_keep_range_and_ignore_dashes():
    text = "F\nShoulder - / Bust - / Waist 32~44 / Sleeve - / Length 84"
    assert _direct(text) == {"총장": [84], "_ranges": {"허리": [[32, 44]]}, "_names": ["F"]}
    got = verify("doucan", "Skirts", {}, detail=text)
    assert got["sizes"] == {"총장": [84]}
    assert got["ranges"] == {"허리": [[32, 44]]}


def test_lmood_checks_numeric_size_names_and_rejects_shared_table():
    raw = {"총장": [20, 21], "가슴단면": [41, 43]}
    text = "사이즈 가이드 36 38 총장 20 21 가슴단면 41 43 *단위 : cm"
    args = {"name": "(W) 슬리브리스 탑", "options": "36 | 38", "detail": text}
    assert verify("lmood", "Tops", raw, **args)["size_names"] == ["36", "38"]
    shared = {("lmood", json.dumps(raw, sort_keys=True, ensure_ascii=False))}
    assert verify("lmood", "Tops", raw, shared=shared, **args) is None
    assert verify("lmood", "Pants", raw, **args) is None


def test_anotheroffice_restores_length_from_product_rows():
    raw = {"어깨": [50.5, 52.5], "가슴": [64.5, 66.5], "_names": ["01SIZE 총길이 7", "02SIZE 총길이 7"]}
    text = "01SIZE 총길이 71 / 어깨 50.5 / 가슴 64.5\n02SIZE 총길이 73 / 어깨 52.5 / 가슴 66.5"
    got = verify("anotheroffice", "Tops", raw, options="01 | 02", texts=[text])
    assert got["sizes"]["총장"] == [71, 73]
    assert got["size_names"] == ["01", "02"]
    assert verify("anotheroffice", "Tops", raw, options="01 | 02", texts=[text.replace("66.5", "65")]) is None
    current = {"source": "html", "size_names": raw["_names"], "sizes": {"어깨": [50.5, 52.5], "가슴": [64.5, 66.5]}}
    assert _merge_verified_table(current, got)["sizes"] == got["sizes"]
    manual = {**current, "source": "manual"}
    assert _merge_verified_table(manual, got)["sizes"] == current["sizes"]


def test_foeto_distinguishes_strap_length_from_short_garment_length():
    raw = {"가슴": [30], "총길이": [23]}
    text = "SIZE (CM) 가슴 30 총길이 23 끈길이 87 ITEM SIZE: ONE SIZE"
    got = verify("foeto", "Tops", raw, detail=text)
    assert got["sizes"] == {"가슴": [30], "총장": [23], "끈길이": [87]}


def test_sinoon_preserves_garment_hem_ignoring_model_and_open_range():
    raw = {"총장": [35], "밑단": [154], "_names": ["FREE"]}
    guide = "총장 | 35\n허리 | 33~\n밑단 | 154\nHeight 174 / Bust 83 / Waist 58 / Hips 88"
    assert verify("sinoon", "Skirts", raw, texts=[guide])["sizes"] == {"총장": [35], "밑단": [154]}
    model = {"bust": [83], "waist": [58], "hips": [88], "_names": ["Height 174"]}
    assert verify("sinoon", "Skirts", model, texts=[guide]) is None

def test_verified_table_fills_missing_manual_axes_without_overwriting():
    old = {"source": "manual", "size_names": ["S", "M"], "sizes": {"밑단": [29, 31.5]}}
    new = {"brand_slug": "glowny", "source": "sizeguide", "size_names": ["S", "M"],
           "sizes": {"앞밑단": [29, 31.5], "앞길이": [5.5, 6]}}
    got = _merge_verified_table(old, new)
    assert got["source"] == "manual"
    assert got["sizes"] == {"밑단": [29, 31.5], "앞길이": [5.5, 6]}
    old["sizes"]["앞길이"] = [None, 6]
    assert _merge_verified_table(old, new) == old


def test_verified_values_fill_a_partial_machine_axis_without_changing_it():
    old = {"source": "html", "size_names": ["S", "M"], "sizes": {"총장": [None, 24], "허리": [29, 31]}}
    new = {"brand_slug": "glowny", "source": "sizeguide", "size_names": ["S", "M"],
           "sizes": {"총장": [23.5, 24], "허리": [29, 31]}}
    assert _merge_verified_table(old, new)["sizes"] == new["sizes"]
    assert _merge_verified_table(old, {**new, "sizes": {"총장": [23.5, 23.9], "허리": [29, 31]}}) == old
