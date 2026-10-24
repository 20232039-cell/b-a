from verify_data import descending_sizes, wide_top_hem


def test_wide_top_hem_requires_matching_cell_and_source():
    sizes = {"가슴": [56, 60, 64, 68], "밑단": [56, 60, 64, 68]}
    assert wide_top_hem("tops", sizes.copy(), sizes)
    assert not wide_top_hem("bottoms", sizes, sizes)
    assert not wide_top_hem("outer", {"가슴": sizes["가슴"]}, sizes)
    assert not wide_top_hem("outer", {**sizes, "밑단": [56, 60, 64, 7]}, sizes)
    outlier = {**sizes, "밑단": [56, 60, 64, 77]}
    assert not wide_top_hem("outer", outlier, outlier)
    non_numeric = {**sizes, "가슴": [56, None, 64, 68]}
    assert not wide_top_hem("tops", non_numeric, non_numeric)


def test_descending_sizes_requires_aligned_unambiguous_labels():
    assert descending_sizes(["L(080)", "M(075)", "S(070)"], 3)
    assert descending_sizes(["77", "66", "55"], 3)
    assert descending_sizes(["XL", "L", "M"], 3)
    assert not descending_sizes(["S", "M", "L"], 3)
    assert not descending_sizes(["L(070)", "M(075)", "S(080)"], 3)
    assert not descending_sizes(["Long-L", "Long-M", "Short-S"], 3)
    assert not descending_sizes(["L", "M", "S"], 4)
    assert not descending_sizes(["TOP", "25", "26"], 3)


def test_color_measurements_compare_matching_named_sizes():
    from verify_data import color_measurement_pairs

    first = {"size_names": ["M", "L", "XL"], "sizes": {"가슴": [57.5, 60, 62.5]}}
    second = {"size_names": ["XS", "S", "M"], "sizes": {"가슴": [52.5, 55, 57.5]}}
    assert color_measurement_pairs(first, second, "가슴") == [(57.5, 57.5)]
    second["size_names"] = None
    first["sizes"]["가슴"] = [57.5, None, 62.5]
    second["sizes"]["가슴"] = [None, 60, 62.5]
    assert color_measurement_pairs(first, second, "가슴") == [(62.5, 62.5)]
