from size_from_ocr import canon_label, fix_value, parse_grid_cols


def test_point_to_hem_does_not_become_hem_width():
    table = [
        "size(cm) | 어깨 | 가슴단면 | 허리 | 힙 | 앞옆목~밑단 | 밑단단면",
        "34size | 32.5 | 40 | 37.5 | 50.5 | 119.5 | 59",
        "36size | 34 | 42.5 | 40 | 53 | 121 | 60",
    ]
    assert parse_grid_cols(table) == (
        ["34size", "36size"],
        {"어깨": [32.5, 34], "가슴": [40, 42.5], "허리": [37.5, 40],
         "엉덩이": [50.5, 53], "밑단": [59, 60]},
    )
    assert "밑단" not in parse_grid_cols([row.rsplit("|", 1)[0] for row in table])[1]


def test_distance_labels_keep_true_hem_widths():
    assert canon_label("앞옆목에서 밑단") is None
    assert canon_label("front neck to hem") is None
    assert canon_label("밑단단면") == "밑단"
    assert canon_label("hem width") == "밑단"
    assert fix_value("밑단", "590") == 59
