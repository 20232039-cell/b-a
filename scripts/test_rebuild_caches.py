from concurrent.futures import ThreadPoolExecutor
from threading import Event, current_thread

import crawl_cafe24
import model_measurements
import product_desc
import size_from_ocr
import tag_items


def test_fiber_typos_and_words_keep_their_own_results():
    for _ in range(2):
        assert product_desc._mix_fuzzy("POLYESIER") == "폴리에스터"
        assert product_desc._mix_fuzzy_long("POLYESTSER") == "폴리에스터"
        assert product_desc._mix_fuzzy("model") is None
        assert product_desc._mix_fuzzy_long("lining") is None


def test_value_cache_keeps_label_and_girth_separate():
    for _ in range(2):
        assert size_from_ocr.fix_value("허리", " 72 ") == 72
        assert size_from_ocr.fix_value("허리", 72, True) == 36
        assert size_from_ocr.fix_value("허리", "76") is None
        assert size_from_ocr.fix_value("어깨", "76") == 76
        assert size_from_ocr.fix_value("허리", "33~40") == 36.5


def test_model_run_cache_preserves_original_line_endings():
    body = "Height 175 Bust 81 Waist 62 Hip 89"
    text = body + "\r\n총장 60"
    for _ in range(2):
        assert model_measurements.blank_model_runs(text) == " " * len(body) + "\r\n총장 60"
        assert model_measurements.blank_model_runs("총장 60") == "총장 60"


def test_color_cache_keeps_context_and_compound_separate():
    for _ in range(2):
        assert crawl_cafe24.match_color("SILVER BLACK") == "실버"
        assert crawl_cafe24.match_color("SILVER BLACK", context="벨트") == "블랙"
        assert crawl_cafe24.match_color("NAVY CREAM") == "네이비"
        assert crawl_cafe24.match_color("NAVY CREAM", compound=False) == "크림"


def test_tag_scan_only_masks_axes_with_candidate_words(monkeypatch):
    masked = []
    original = tag_items.mask_axis_noise

    def record(axis, text):
        masked.append(axis)
        return original(axis, text)

    monkeypatch.setattr(tag_items, "mask_axis_noise", record)
    rules = [
        (5, "color", "블랙", tag_items.compile_alias("black"), "black"),
        (6, "material", "코튼", tag_items.compile_alias("cotton"), "cotton"),
    ]
    assert tag_items.Tagger._scan(rules, "BLACK jacket") == {"color": {"블랙"}}
    assert masked == ["color"]


def test_color_cache_does_not_reuse_partial_patterns(monkeypatch):
    caller = current_thread()
    paused = Event()
    resume = Event()
    compile_rx = crawl_cafe24.re.compile

    def compile_with_pause(pattern, *args, **kwargs):
        if current_thread() is not caller and pattern == r"(?<![a-z])white(?![a-z])":
            paused.set()
            assert resume.wait(5)
        return compile_rx(pattern, *args, **kwargs)

    crawl_cafe24._color_patterns.cache_clear()
    crawl_cafe24._match_color_cached.cache_clear()
    monkeypatch.setattr(crawl_cafe24.re, "compile", compile_with_pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(crawl_cafe24.match_color, "BLACK")
        try:
            assert paused.wait(5)
            assert crawl_cafe24.match_color("WHITE") == "화이트"
        finally:
            resume.set()
        assert first.result() == "블랙"
    assert crawl_cafe24.match_color("WHITE") == "화이트"
