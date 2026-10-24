import json
import sys

from bs4 import BeautifulSoup

import tag_items
import test_cafe24_description
import wear_feel


def test_plain_rows_require_a_single_position():
    rows = """두께감: □ 얇음 / ● 보통 / □ 두꺼움
비침: 없음 [x] / 약간 [ ] / 있음 [ ]
신축성: ■ 좋음 / □ 약간 / □ 없음
무게: 가벼움 / 보통 / 무거움
광택: 없음 ● 약간 있음
안감: ● 없음 / ■ 있음"""
    assert wear_feel.fill_marked_options([(rows, "")]) == {
        "두께": "보통", "비침": "없음", "신축성": "좋음",
    }
    assert wear_feel.fill_marked_options([("두께감: □ 얇음 / ● 보통 / □ 두꺼움", ""),
                                        ("두께감: ■ 얇음 / □ 보통 / □ 두꺼움", "")]) == {}


def test_ocr_mark_needs_agreement_and_exact_shape(monkeypatch):
    marks = ("<>", "@", "<>")
    key = ("till-i-die", "신축성", marks)
    row = "신축성 <> 신축성 있음 @ 약간 있음 <> 신축성 없음"
    read = lambda text, brand="till-i-die": wear_feel.fill_marked_options([(text, brand)])
    assert read(row) == {}
    with monkeypatch.context() as m:
        for counts in ((7, 7), (18, 19)):
            m.setitem(wear_feel._OCR_MARK_ALLOWLIST, key, counts)
            assert read(row) == {}
        m.setitem(wear_feel._OCR_MARK_ALLOWLIST, key, (19, 20))
        assert read(row) == {"신축성": "약간"}
        assert read(row, "known-better") == {}
        assert read(row.replace("<>", "O", 1)) == {}
        assert read(row.replace("<>", "", 1)) == {}
        assert read(row.replace("<>", "@", 1)) == {}
        assert read(row.replace("약간 있음", "약간 있을")) == {}
        assert read(row.replace("신축성 <> 신축성 있음", "두께감 <> 두꺼운 편")) == {}


def test_html_rows_distinguish_style_marks_and_images():
    soup = BeautifulSoup("""
    <table>
      <tr><th>두께</th><td>얇음</td><td><strong>보통</strong></td><td>두꺼움</td></tr>
      <tr><th>비침</th><td>없음</td><td>약간</td><td class="is-selected red">있음</td></tr>
      <tr><th>무게</th><td>가벼움</td><td class="red">보통</td><td>무거움</td></tr>
      <tr><th>신축성</th><td class="selected">좋음</td><td><b>약간</b></td><td>없음</td></tr>
      <tr><th>광택</th><td><img src="dot.png">없음</td><td>있음</td></tr>
      <tr><th>안감</th><td>있음</td><td>없음</td></tr>
    </table>
    """, "html.parser")
    rows = "\n".join(wear_feel.html_option_rows(soup.select("tr"), ".red { color: red; }"))
    assert wear_feel.fill_marked_options([(rows, "")]) == {
        "두께": "보통", "비침": "있음", "무게": "보통",
    }


def test_prepare_brand_reads_raw_marks(tmp_path, monkeypatch):
    brand = "till-i-die"
    ocr = tmp_path / "ocr"
    ocr.mkdir()
    (ocr / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1,
        "ocr_text": "두께감 (> 두꺼운 편 @ 적당한 편 oven",
    }) + "\n", encoding="utf-8")
    (tmp_path / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1,
        "feel_option_rows": ["안감: □ 있음 / ✔ 없음"],
    }) + "\n", encoding="utf-8")
    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    monkeypatch.setattr(tag_items, "OCR", ocr)
    monkeypatch.setattr(tag_items, "BROWSER", tmp_path / "browser")
    monkeypatch.setattr(tag_items, "SIZEGUIDE", tmp_path / "sizeguide")
    options = {}
    tag_items.prepare_brand(brand, [{"product_no": 1, "source_url": "p", "category": "Tops", "name": "셔츠"}],
                            feel_options=options)
    assert options == {"p": {"안감": "없음"}}
    existing = {"안감": "있음"}
    assert options["p"] | existing == {"안감": "있음"}
    detail = tmp_path / "detail"
    detail.mkdir()
    (detail / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1, "material": {"안감": "면 100%"},
    }) + "\n", encoding="utf-8")
    options.clear()
    tag_items.prepare_brand(brand, [{"product_no": 1, "source_url": "p", "category": "Tops", "name": "셔츠"}],
                            feel_options=options)
    assert options == {}


def test_cafe24_stores_marks_before_flattening_tables():
    got = test_cafe24_description.Cafe24DescriptionTest().parse("코튼으로 만든 재킷입니다.", """
        <table><tr><th>안감</th><td>있음</td><td class="selected">없음</td></tr></table>
        <div id="prdReview"><table>
          <tr><th>신축성</th><td><b>좋음</b></td><td>없음</td></tr>
        </table></div>
    """)
    assert got["feel_option_rows"] == ["안감: □ 있음 / ✔ 없음"]


def test_stored_lining_requires_the_same_explicit_row_in_source():
    from tag_items import stored_lining_row

    assert stored_lining_row("POLYESTER 100%", "SHELL : WOOL 100%\n안감 : Polyester100%")
    assert stored_lining_row("COTTON", "LINING : COTTON")
    assert not stored_lining_row("POLYESTER 100%", "안감 @ 없음 ( ) 있음\nPOLYESTER 100%")
    assert not stored_lining_row("POLYESTER 100%", "POCKET LINING : POLYESTER 100%")
    assert not stored_lining_row("POLYESTER 100%", "안감 : NYLON 100%")


def test_composition_conflicts_require_lining_or_shell_evidence():
    feel = {"안감": "없음", "신축성": "없음"}
    shell = {"p": "겉감", "v": [["코튼", 96], ["스판덱스", 4]]}
    assert tag_items.conflicting_feel(feel, [shell], "Cotton 96% Elastane 4%", lining=True) == {"안감", "신축성"}
    assert tag_items.conflicting_feel(feel, [shell], "Cotton 96% PU 4%", lining=False) == set()
    assert tag_items.conflicting_feel(feel, [shell], "Shell: Cotton 96% PU 4% / Lining: Elastane 100%", lining=False) == set()
    lining = dict(shell, p="안감")
    assert tag_items.conflicting_feel(feel, [lining], "Cotton 96% Elastane 4%", lining=True) == {"안감"}


def test_product_guide_needs_same_address_and_clear_spec_rows():
    guide = {"source_url": "p", "size_text": "두께감 얇음 / 비침 있음 / 신축성 살짝있음 / 안감 없음"}
    assert tag_items.product_guide_feel(guide, "p") == {
        "두께": "얇음", "비침": "있음", "신축성": "약간", "안감": "없음",
    }
    assert tag_items.product_guide_feel(guide, "other") == {}
    assert tag_items.product_guide_feel({"source_url": "p", "size_text": "안감 없음"}, "p") == {}


def test_only_non_ocr_mark_removes_conflicting_automatic_tag(tmp_path, monkeypatch):
    brand = "till-i-die"
    urls = ["https://a.example/1", "https://a.example/2"]
    crawl = tmp_path / "crawl"
    ocr = crawl / "ocr"
    ocr.mkdir(parents=True)
    (crawl / f"{brand}.jsonl").write_text("\n".join(
        json.dumps({"product_no": i, "description": "부드러운 터치와 신축성을 더한 원단",
                    "feel_option_rows": rows})
        for i, rows in enumerate((["신축성: □ 있음 / ✔ 없음"], []), 1)
    ), encoding="utf-8")
    (ocr / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 2, "ocr_text": "신축성 (> 신축성 있음 (> 약간 있음 @ 신축성 없음",
    }), encoding="utf-8")
    (tmp_path / "products_full.csv").write_text(
        "brand_slug,product_no,source_url,category,name\n" + "".join(
            f"{brand},{i},{url},Tops,베이직 티셔츠\n" for i, url in enumerate(urls, 1)
        ), encoding="utf-8")
    vocab = tmp_path / "vocab.json"
    vocab.write_text(json.dumps({ax: {"신축성": []} if ax == "function" else {} for ax in tag_items.AXES}),
                     encoding="utf-8")
    output = tmp_path / "tags.json"
    for name, path in {"DATA": tmp_path, "CRAWL": crawl, "OCR": ocr, "BROWSER": crawl / "browser",
                       "SIZEGUIDE": crawl / "sizeguide", "VOCAB": vocab,
                       "MANUAL_MAT": tmp_path / "manual_mat.csv"}.items():
        monkeypatch.setattr(tag_items, name, path)
    monkeypatch.setattr(tag_items, "_LEX", None)
    monkeypatch.setattr(sys, "argv", ["tag_items.py", "--out", str(output)])
    tag_items.main()
    html, image = (json.loads(output.read_text(encoding="utf-8"))[url] for url in urls)
    assert html["feel"]["신축성"] == "없음"
    assert "신축성" not in html["tags"].get("function", [])
    assert "신축성" in image["tags"]["function"]
    assert "신축성" not in image.get("feel", {})


def test_explicit_rows_require_complete_attributed_values():
    text = """두께감 도톰 / 신축성 좋은 편 / 안감 없음
비침이 없습니다.
도톰한 두께감의 울 혼방 소재
봄과 가을에 입기 좋습니다.
비침이 없지 않습니다.
두께감이 두껍지 않습니다.
밴드의 신축성이 좋습니다.
비침이 있을 수 있습니다.
안감: 없음 / 있음
신축성 있음
신축성 보통
무게 무게감 있음
착용 계절: 간절기
포켓 안감: Polyester 100%
모델 착용 정보
신축성이 좋습니다.
세탁 안내
광택이 없습니다.
상품 설명
착용 계절: 여름
"""
    records = list(wear_feel.explicit_rows(text))
    assert [(axis, value, kind) for axis, value, _, kind in records] == [
        ("두께", "두꺼움", "표"), ("신축성", "좋음", "표"), ("안감", "없음", "표"),
        ("비침", "없음", "명시"), ("두께", "두꺼움", "명시"),
        ("계절", ("봄", "가을"), "명시"), ("계절", ("여름",), "표"),
    ]


def test_explicit_recovery_checks_per_image_and_keeps_notice_and_previous_values(tmp_path, monkeypatch):
    brand = "example"
    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    for source, attr in (("ocr", "OCR"), ("sizeguide", "SIZEGUIDE"), ("browser", "BROWSER")):
        path = tmp_path / source
        path.mkdir()
        monkeypatch.setattr(tag_items, attr, path)
    (tmp_path / "ocr" / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1, "ocr_text": "생략", "images": [{"text": "두께감 도톰"}],
    }, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "sizeguide" / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1, "size_text": "비침 없음\n추천 계절: 겨울",
    }, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "detail").mkdir()
    (tmp_path / "detail" / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1, "description": ["광택 없음"], "source": "ocr",
    }, ensure_ascii=False), encoding="utf-8")
    (tmp_path / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1, "spec": {"소재": "[Main] 모 100 [Lining] 면 100", "사용후기": "예시\n무게 무거움"},
    }, ensure_ascii=False), encoding="utf-8")
    recovered = {}
    tag_items.prepare_brand(brand, [{"product_no": 1, "source_url": "p", "category": "Outerwear", "name": "재킷"}],
                            feel_explicit=recovered)
    assert recovered == {"p": {"비침": "없음", "계절": ("겨울",), "안감": "있음"}}
    options = {}
    tag_items.prepare_brand(brand, [{"product_no": 1, "source_url": "p", "category": "Outerwear", "name": "재킷"}],
                            feel_options=options)
    assert options == {}
    actual = tag_items.fill_explicit_feel({"두께": "보통", "안감": "없음"}, ["가을"], recovered["p"])
    assert actual == ({"두께": "보통", "안감": "없음", "비침": "없음"}, ["가을"])


def test_common_and_conflicting_rows_cannot_add_values(tmp_path, monkeypatch):
    brand = "example"
    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    for source, attr in (("ocr", "OCR"), ("sizeguide", "SIZEGUIDE"), ("browser", "BROWSER")):
        monkeypatch.setattr(tag_items, attr, tmp_path / source)
    products = [{"product_no": no, "description": "안감 없음",
                 "spec": {"소재": "[Main] 모 100 [Lining] 면 100"} if no == 1 else {}}
                for no in range(1, 31)]
    (tmp_path / f"{brand}.jsonl").write_text(
        "\n".join(json.dumps(p, ensure_ascii=False) for p in products), encoding="utf-8")
    rows = [{"product_no": p["product_no"], "source_url": str(p["product_no"]), "category": "Tops", "name": "셔츠"}
            for p in products]
    recovered = {}
    tag_items.prepare_brand(brand, rows, feel_explicit=recovered)
    assert recovered == {}



def test_parenthetical_lining_composition_blocks_missing_lining_addition():
    absent = {"안감": "없음", "비침": "없음"}
    stated = {"description": "안감 없음\nWool 90% Nylon 10% (Lining : Cupro 100%)"}
    assert tag_items.without_lining_conflict(absent, stated, {}, "", {}) == {"비침": "없음"}
    assert tag_items.without_lining_conflict({}, stated, {}, "", {}) == {}


def test_ocr_circle_gate_needs_two_empty_marks_and_agreement(monkeypatch):
    rows = """비침 @ 없음 (〉) 조금 비침 O 비침
무게 O 가벼움 @ 적당함 O FAs
두께감 O 얇음 @ Adz O 두꺼움
신축성 @ 없음 @ 적당함 O 좋음
신축성 @ 없음 적당함 O 좋음
비침 @ 없음 O 비침 O 조금 비침"""
    assert list(wear_feel.ocr_circle_rows(rows, "bmuette")) == []
    for axis, marks in (("비침", ("@", "(〉)", "O")), ("무게", ("O", "@", "O"))):
        monkeypatch.setitem(wear_feel._OCR_MARK_ALLOWLIST, ("bmuette", axis, marks), (8, 8))
    assert [(axis, value) for axis, value, _ in wear_feel.ocr_circle_rows(rows, "bmuette")] == [
        ("비침", "없음"), ("무게", "보통"),
    ]


def test_ocr_circle_values_abstain_when_other_sources_disagree(monkeypatch):
    text = "신축성 O 없음 @ 적당함 O 좋음"
    monkeypatch.setitem(wear_feel._OCR_MARK_ALLOWLIST, ("bmuette", "신축성", ("O", "@", "O")), (8, 8))
    assert tag_items.circle_feel_values([("ocr", text, True)], [], "bmuette") == {"신축성": "약간"}
    assert tag_items.circle_feel_values([("browser", text, False)], [], "bmuette") == {}
    assert tag_items.circle_feel_values([("ocr", text, True)], [
        ("신축성", "없음", "browser/description", "신축성: 없음", "표"),
    ], "bmuette") == {}
    assert tag_items.circle_feel_values([
        ("ocr", text, True), ("crawl", "신축성: ● 없음 / □ 약간 / □ 좋음", False),
    ], [], "bmuette") == {}


def test_ocr_checkmarks_and_tagging_cannot_bypass_gate():
    row = "신축성 ■ 있음 □ 약간 있음 □ 없음"
    assert wear_feel.fill_marked_options([(row, "ronron")]) == {}
    assert wear_feel.fill_marked_options([(row, "")]) == {"신축성": "좋음"}
    assert tag_items.selected_attribute_text(row, ocr=True).strip() == ""
    assert tag_items.selected_attribute_text(row) == "신축성 있음"
    assert wear_feel.without_ocr_option_rows("두께감 O vs (_) 보통 Os\n두께감 (_) 얄음 © 보통 TEs") == "\n"
    assert wear_feel.without_ocr_option_rows("두께감 보통") == "두께감 보통"
    text = "두께 두꺼움 ete TS\n두께 @ 보통 얇음"
    masked = wear_feel.without_ocr_option_rows(text)
    assert wear_feel.feel_of(masked) == {"두께": "두꺼움"}
    assert wear_feel.feel_of(text, without_options=masked) == {}


def test_new_circle_fill_keeps_existing_positive_tags_and_feel():
    assert tag_items.fill_ocr_circle_feel(
        {"두께": "얇음"},
        {"두께": "두꺼움", "안감": "없음", "신축성": "없음", "비침": "없음"},
        {"construction": ["안감"], "function": ["신축성"]},
    ) == {"두께": "얇음", "비침": "없음"}


def test_prepare_brand_uses_ronron_lining_evidence_without_a_glyph_vote(tmp_path, monkeypatch):
    brand = "ronron"
    ocr = tmp_path / "ocr"
    ocr.mkdir()
    options = "비침 있음 부분 @ 없음\n안감 있음 부분 @ 없음"
    evidence = ["안감 : POLYESTER 100%", "", "비침을 고려해 안감을 덧대 디자인하였습니다.",
                "안감 : COTTON 80%,\nPOLYESTER 20%"]
    (ocr / f"{brand}.jsonl").write_text("".join(
        json.dumps({"product_no": i, "ocr_text": options + ("\n" + line if i == 1 else ""),
                    "images": [{"text": line}]}) + "\n"
        for i, line in enumerate(evidence, 1)
    ), encoding="utf-8")
    detail = tmp_path / "detail"
    detail.mkdir()
    (detail / f"{brand}.jsonl").write_text(json.dumps({
        "product_no": 1, "material": {"안감": "POLYESTER 100%"},
    }), encoding="utf-8")
    monkeypatch.setattr(tag_items, "CRAWL", tmp_path)
    monkeypatch.setattr(tag_items, "OCR", ocr)
    monkeypatch.setattr(tag_items, "BROWSER", tmp_path / "browser")
    monkeypatch.setattr(tag_items, "SIZEGUIDE", tmp_path / "sizeguide")
    marked, explicit, circle, verified = {}, {}, {}, set()
    prepared, _ = tag_items.prepare_brand(brand, [
        {"product_no": i, "source_url": str(i), "category": "Tops", "name": "셔츠"}
        for i in range(1, 5)
    ], feel_options=marked, feel_explicit=explicit, feel_circle=circle, verified_lining=verified)
    final = {
        r["source_url"]: marked.get(r["source_url"], {}) | wear_feel.feel_of(body)
        for r, body, *_ in prepared
    }
    assert final == {"1": {"안감": "있음"}, "2": {}, "3": {"안감": "있음"}, "4": {"안감": "있음"}}
    assert verified == {"1", "3", "4"}
    assert circle == {}


def test_lining_notice_needs_product_prose():
    from tag_items import blossom_lining

    note = "안감에도 신슐레이트를 적용하고 큐프라 혼방 소재로 마감"
    assert blossom_lining(note + " 안감 여부 : 있음")
    assert not blossom_lining(note + " 안감 여부 : 없음")
    assert not blossom_lining("안감 여부 : 있음")
    assert not blossom_lining(note + " 안감 여부 : 있음 / 안감 여부 : 없음")
