import crawl_cafe24 as cafe
import export_app_data as app
import product_desc
import size_from_ocr as size
import tag_items


def test_incomplete_composition_dominant_fibre():
    text = "Acrylic 56% Nylon 28% Wool 9% Mohair 5% Polyurethane 3%"
    candidates, _, _ = product_desc.mix_cands(text, representative=True)
    parts, _ = product_desc.mix_pick(candidates, keep_fragments=True)
    assert app.complete_mat_parts(parts) == []
    row = {"category": "Knitwear"}
    tags = {"material": ["모헤어", "아크릴"]}
    rep = app.material_representative(row, {"mat_rep": "아크릴"}, [])
    assert app.main_material(row, tags, [], rep) == "아크릴"
    assert app.detail_tags(row, tags, [], rep)["fiber"] == ["아크릴", "모헤어"]
    assert app.material_representative(row, {}, parts) == rep
    assert app.main_material(row, tags, [], "") == ""


def test_incomplete_composition_does_not_guess_dominant_fibre():
    for text in ("NYLON 11% WOOL 7%", "울 41% 나일론 41% 레이온 19%", "안감 코튼 100%"):
        candidates, _, _ = product_desc.mix_cands(text, representative=True)
        parts, _ = product_desc.mix_pick(candidates, keep_fragments=True)
        assert tag_items.representative_fiber(parts) == ""
    assert not product_desc.mix("Acrylic 56% Mohair 5%")[0]
    candidates, _, _ = product_desc.mix_cands("Acrylic 56% Mohair 5%", representative=True)
    parts, _ = product_desc.mix_pick(candidates, keep_fragments=True)
    assert tag_items.representative_fiber(parts) == "아크릴"


def test_same_photo_prefers_live_then_listed_without_merging_other_colours():
    def row(no, status, delisted=""):
        return {"brand_slug": "shop", "product_no": no, "status": status, "delisted": delisted,
                "category_code": "outer", "name": "코트", "options": "S | M", "price": 100000}
    rows = [
        row("1", "SOLD_OUT", "1"), row("2", "ON_SALE"), row("3", "ON_SALE"),
        row("4", "ON_SALE"), row("5", "SOLD_OUT", "1"), row("6", "SOLD_OUT"),
        {**row("7", "ON_SALE"), "name": "[B품] 코트"},
    ]
    photos = {
        "a": [(("shop", str(i)), {"블루" if i == 4 else "블랙"}) for i in (1, 2, 3, 4)],
        "b": [(("shop", str(i)), {"블랙"}) for i in (5, 6, 7)],
    }
    assert cafe.fold_same_photo(rows, photos) == 4
    assert [r["product_no"] for r in rows] == ["2", "4", "6"]


def test_korean_flat_width_survives_brand_girth_and_unit_guard():
    raw = {"총기장": [90.5], "어깨": [32.0], "가슴너비": [47.5], "허리너비": [48.5]}
    text = "FREE: 총기장 90.5 / 어깨 32 / 가슴너비 47.5 / 허리너비 48.5 / 밑단너비 73"
    raw.pop("가슴너비")
    raw["밑단너비"] = [73.0]
    raw = size.restore_flat_free_row(raw, text)
    sizes = size.normalize_html(raw, "sinoon", {("sinoon", "허리"), ("sinoon", "가슴")})
    assert sizes["허리"] == [48.5]
    assert sizes["가슴"] == [47.5]
    assert size.explicit_flat_values(raw)["허리"] == {48.5}
    assert size.normalize_html({"허리둘레": [76]})["허리"] == [38]


def test_length_rows_keep_names_and_length():
    text = ("SHORT S : 허리단면 37.5 힙단면 50.5 총장 102 SHORT M : 허리단면 40 힙단면 53 총장 102.5 "
            "LONG S : 허리단면 37.5 힙단면 50.5 총장 105 LONG M : 허리단면 40 힙단면 53 총장 105.5")
    opts = ["SHORT S", "SHORT M", "LONG S", "LONG M"]
    base = {"_names": ["S", "M"], "허리단면": [37.5, 40], "힙단면": [50.5, 53], "총장": [102, 102.5]}
    raw = size.expand_length_rows(base, text, opts)
    assert raw["_names"] == opts
    assert size.normalize_html(raw)["총장"] == [102, 102.5, 105, 105.5]
    assert not size.expand_length_rows(base, text, opts[:-1])


def test_explicit_tag_aliases():
    vocab = {ax: {} for ax in tag_items.AXES}
    vocab.update({"neckline": {"스퀘어넥": []}, "silhouette": {"랩": []}, "design_element": {"플리츠": []}})
    tagger = tag_items.Tagger(vocab)
    square = "스퀘어형식에 어깨 안쪽으로 들인 네크라인으로 안정감을 더함"
    wrap = "팬츠에 랩 스커트가 레이어드 된 스타일"
    assert tagger.tag("Tops", "Floral square blouse", square, "", "ok")["neckline"] == ["스퀘어넥"]
    assert "neckline" not in tagger.tag("Pants", "팬츠", square, "", "ok")
    assert tagger.tag("Pants", "드레이핑 스커트 팬츠", wrap, "", "ok")["silhouette"] == ["랩"]
    assert tagger.tag("Pants", "울 코튼 플리티드 팬츠", "", "", "ok")["design_element"] == ["플리츠"]



def test_ocr_length_names_require_option_and_exact_length():
    text = "기장\nmiddle 70 52 20 25 111\nlong 70 52 20 25 118"
    opts = ["BLACK", "middle", "long"]
    assert size.ocr_length_names(text, [111, 118], opts) == ["middle", "long"]
    assert size.size_key("mini") == "MINI"
    assert size.ocr_length_names(text, [118, 111], opts) == ["long", "middle"]
    assert size.ocr_length_names(text, [111, 117], opts) is None
    assert size.ocr_length_names(text, [111, 118], opts[:-1]) is None
    assert size.ocr_length_names(text + "\nlong 70 52 20 25 119", [111, 118], opts) is None
