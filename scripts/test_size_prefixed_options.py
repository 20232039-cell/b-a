import pytest

from size_from_ocr import explicit_single_size_name, matching_ocr_size_header, names_from_options


@pytest.mark.parametrize(("options", "names"), [
    ("SIZE 0 | SIZE 1 | SIZE 2", ["0", "1", "2"]),
    ("SIZE M | size L | Size XL", ["M", "L", "XL"]),
])
def test_explicit_prefixed_html_size_options(options, names):
    table = {"source": "html", "sizes": {"총장": [60, 62, 64], "가슴": [48, 50, 52]}}
    assert names_from_options({"상품": table}, {"상품": {"options": options}}) == 1
    assert table["size_names"] == names
    assert table["sizes"] == {"총장": [60, 62, 64], "가슴": [48, 50, 52]}


@pytest.mark.parametrize(("options", "table"), [
    ("SIZE 2 | SIZE 1", {"source": "html", "sizes": {"총장": [64, 66]}}),
    ("SIZE 1 | SIZE 2 | BLACK", {"source": "html", "sizes": {"총장": [64, 66]}}),
    ("SIZE 1 | SIZE 2", {"source": "ocr", "sizes": {"총장": [64, 66]}}),
    ("SIZE 1 | SIZE 2", {"source": "html", "size_names": ["M", "L"], "sizes": {"총장": [64, 66]}}),
    ("SIZE 1 | SIZE 2", {"source": "html", "sizes": {"총장": [64, 66], "어깨": [50, 48], "가슴": [50, 52]}}),
])
def test_prefixed_options_preserve_other_tables(options, table):
    from copy import deepcopy

    original = deepcopy(table)
    assert names_from_options({"상품": table}, {"상품": {"options": options}}) == 0
    assert table == original


@pytest.mark.parametrize("header, options", [
    ("(CM) M L XL", ["M", "L", "XL"]),
    ("SIZE M SIZE L SIZE XL", ["SIZE M", "SIZE L", "SIZE XL"]),
    ("SIZE (CM) Size(2) Size(3) Size(4)", ["2", "3", "4"]),
    ("(CM) ONE", ["ONE"]),
    ("SIZE FREE", ["FREE"]),
])
def test_ocr_header_preserves_values_and_requires_full_option_order(header, options):
    names = [o.removeprefix("SIZE ") for o in options]
    count = len(options)
    table = {"총장": [60, 62, 64][:count], "가슴": [48, 50, 52][:count]}
    text = header + "\n총장 " + " ".join(map(str, table["총장"])) + "\n가슴 " + " ".join(map(str, table["가슴"]))
    assert matching_ocr_size_header(text, table, options) == names
    assert matching_ocr_size_header(text, table, options + ["BONUS"]) is None
    assert matching_ocr_size_header(text + "\n가슴 " + " ".join(["80"] * count), table, options) is None
    if count > 1:
        assert matching_ocr_size_header(text, table, options[::-1]) is None


def test_explicit_one_requires_one_html_column_and_one_option():
    table = {"source": "html", "sizes": {"총장": [64], "가슴": [48]}}
    raw = table["sizes"]
    assert explicit_single_size_name(table, ["ONE"], raw) == ["ONE"]
    assert explicit_single_size_name(table, [" free "], raw) is None
    assert explicit_single_size_name(table, ["XS", "FREE"], raw) is None
    assert explicit_single_size_name({**table, "source": "ocr"}, ["ONE"], raw) is None
    assert explicit_single_size_name(table, ["ONE"], {**raw, "가슴": [48, 52]}) is None
    assert explicit_single_size_name(table, ["ONE"], {**raw, "_names": ["M"]}) is None
