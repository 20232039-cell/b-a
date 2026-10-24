"""접기 후보의 최종 남김 주소와 구매 조건을 확인한다."""
import json

import crawl_cafe24 as crawl


def row(no, *, brand="shop", name="울 코트", status="ON_SALE", item="코트", category="outer"):
    return {"brand_slug": brand, "product_no": no, "name": name, "price": 10000, "options": "",
            "status": status, "category_code": category, "item_type": item}


def resolve(candidates, retained, links, buyable=None, fabric=None, tables=None, excluded=()):
    rows = retained[:]
    tables = tables or {}
    crawl._resolve_folds(candidates, rows, links, excluded, buyable or {}, fabric or {},
                         {k: json.dumps(v) for k, v in tables.items()}, tables.get)
    return rows


def test_invalid_photo_winner_falls_back_to_same_brand_address():
    absent, first, second = ('elsewhere', '0'), ('shop', '1'), ('shop', '2')
    rows = [row(1), row(2)]
    photos = {"shared": [(absent, set()), (first, set()), (second, set())]}
    links = {}
    retained = rows[:]
    crawl.fold_same_photo(retained, photos, log=links)
    assert not retained
    assert len(resolve(rows, retained, links)) == 1
    assert resolve(rows[:1], [], {first: ("같은 대표컷", absent, ())}) == rows[:1]


def test_missing_terminal_uses_next_valid_same_brand_candidate():
    a, b, c = (('shop', str(i)) for i in range(1, 4))
    rows = [row(1), row(2), row(3)]
    links = {a: ("같은 대표컷", b, (c,))}
    assert resolve(rows, rows[2:], links, excluded={b}) == rows[2:]
    assert resolve(rows, [], links, excluded={b, c}) == rows[:1]


def test_covers_sale_state_and_purchasable_option_superset():
    a, b = ('shop', '1'), ('shop', '2')
    rows = [row(1, status="SOLD_OUT"), row(2)]
    links = {b: ("같은 대표컷", a, ())}
    assert resolve(rows, rows[:1], links) == rows[1:]
    rows = [row(1), row(2)]
    assert resolve(rows, rows[:1], links, {a: {"M"}, b: {"M", "L"}}) == rows[1:]
    assert resolve(rows, rows[:1], links, {a: {"M"}, b: {"L"}}) == rows
    assert resolve(rows, rows[:1], links, {a: {"M", "L"}, b: {"M"}}) == rows[:1]


def test_price_only_preserves_incumbent():
    a, b = ('shop', '1'), ('shop', '2')
    rows = [row(1), {**row(2), "price": 1}]
    assert resolve(rows, rows[:1], {b: ("같은 대표컷", a, ())}) == rows[:1]


def test_distinct_names_complete_shells_and_disjoint_tables_stop_fold():
    a, b = ('shop', '1'), ('shop', '2')
    links = {b: ("재등록", a, ())}
    rows = [row(1), row(2, name="울 슬랙스", item="슬랙스", category="bottoms")]
    assert resolve(rows, rows[:1], links) == rows
    rows = [row(1), row(2, name="[SET-UP] 울 코트 + 울 팬츠")]
    assert resolve(rows, rows[:1], links) == rows
    rows = [row(1), row(2)]
    assert resolve(rows, rows[:1], links, fabric={a: "울 100%", b: "면 100%"}) == rows
    assert resolve(rows, rows[:1], links, fabric={a: "울 80%", b: "면 100%"}) == rows[:1]
    one = {"총장": [60, 62], "어깨": [45, 46], "가슴": [54, 56]}
    two = {"총장": [80, 82], "어깨": [51, 52], "가슴": [60, 62]}
    assert resolve(rows, rows[:1], links, tables={a: one, b: two}) == rows
    overlap = {"총장": [61.5, 64], "어깨": [45.5, 48], "가슴": [55, 57]}
    assert resolve(rows, rows[:1], links, tables={a: one, b: overlap}) == rows[:1]
    assert resolve(rows, rows[:1], links, tables={a: one}) == rows[:1]


def test_chain_uses_terminal_and_does_not_drop_a_distinct_garment_during_swap():
    a, b, c = (('shop', str(i)) for i in range(1, 4))
    rows = [row(1), row(2, name="울 자켓", item="자켓"), row(3)]
    links = {a: ("같은 대표컷", b, ()), b: ("재등록", c, ())}
    assert resolve(rows, rows[2:], links, {a: {"M", "L"}, c: {"M"}}) == rows


def test_buyable_ignores_pure_notice_and_soldout_but_keeps_combined_choice():
    assert crawl._fold_buyable(
        ["동의합니다.", "BLACK-S", "BLACK-M (품절) (+1000원)", "교환 불가함에 동의-Size-2",
         "IVORY-M", "S (LOW STOCK)"], ["IVORY-M"]) == {"BLACK-S", "2", "S"}


def test_later_superset_absorbs_an_earlier_incomparable_page():
    a, b, c = (('shop', str(i)) for i in range(1, 4))
    rows = [row(1), row(2), row(3)]
    links = {c: ("재등록", a, ()), b: ("재등록", a, ())}
    assert resolve(rows, rows[:1], links, {a: {"S"}, b: {"M"}, c: {"S", "M"}}) == rows[2:]


def test_bad_category_in_sample_listing_is_not_a_second_garment():
    a, b = ('shop', '1'), ('shop', '2')
    rows = [row(1, name="Classic V-neck KN", category="tops", item="니트"),
            row(2, name="[SAMPLE] Classic V-neck KN", category="bottoms", item="")]
    assert resolve(rows, rows[:1], {b: ("같은 대표컷", a, ())}) == rows[:1]


def test_build_csv_swaps_photo_winner_and_keeps_complementary_stock(tmp_path, monkeypatch):
    import csv

    crawl_dir = tmp_path / "crawl"
    crawl_dir.mkdir()
    source = dict(price=190000, options=["S", "M"], category_names=["OUTER"],
                  description="", gallery=[], brand_slug="shop")
    records = [
        dict(source, product_no=1, name="Long Wool Coat", image_url="https://shop.example/coat.jpg",
             soldout=True, soldout_options=["S", "M"]),
        dict(source, product_no=2, name="Long Wool Coat", image_url="https://shop.example/coat.jpg"),
        dict(source, product_no=3, name="Short Wool Coat", image_url="https://shop.example/short.jpg",
             soldout_options=["M"]),
        dict(source, product_no=4, name="Short Wool Coat", image_url="https://shop.example/short.jpg",
             soldout_options=["S"]),
    ]
    for record in records:
        record["source_url"] = f"https://shop.example/product/coat/{record['product_no']}/"
    (crawl_dir / "shop.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    seed = tmp_path / "brands_seed.csv"
    seed.write_text("slug,official_url\nshop,https://shop.example\n", encoding="utf-8")
    out = tmp_path / "products_full.csv"
    for name, value in {"DATA": tmp_path, "CRAWL_DIR": crawl_dir, "BRANDS_CSV": seed, "OUT_CSV": out,
                        "_PREV_SZ": {}, "_PREV_TAGS": {}}.items():
        monkeypatch.setattr(crawl, name, value)
    count, _ = crawl.build_csv({})
    with out.open(encoding="utf-8-sig") as f:
        assert count == 3
        assert [r["product_no"] for r in csv.DictReader(f)] == ["2", "3", "4"]



def test_denim_shoe_sizes_prevent_a_false_category_difference():
    a, b = ('shop', '1'), ('shop', '2')
    sold_out = row(1, name="AKU Mary-jane Loafer", category="shoes", item="로퍼", status="SOLD_OUT")
    sale = {**row(2, name="AKU Denim_240 (60%)", category="bottoms", item="데님"), "options": "37 (240mm)"}
    assert resolve([sold_out, sale], [sold_out], {b: ("같은 대표컷", a, ())}) == [sale]
    jeans = {**sale, "options": "28 | 30"}
    assert resolve([sold_out, jeans], [sold_out], {b: ("같은 대표컷", a, ())}) == [sold_out, jeans]

def test_shared_collection_cover_keeps_store_confirmed_product_kinds(tmp_path, monkeypatch):
    import csv

    crawl_dir = tmp_path / "crawl"
    crawl_dir.mkdir()
    source = dict(price=190000, options=["S", "M"], name="26FALL", gallery=[], brand_slug="shop",
                  image_url="https://shop.example/collection.jpg", soldout=True, soldout_options=["S", "M"])
    records = [
        dict(source, product_no=1, category_names=["아우터"],
             detail_text="Product Info DETAIL 울 소재의 싱글 재킷입니다.",
             size_table={"총장": [70, 72], "가슴": [50, 52]}),
        dict(source, product_no=2, category_names=["스커트"],
             detail_text="DRAWSTRING SKIRT FABRIC Color : Beige Product Info DETAIL 허리 스트링을 단 스커트입니다.",
             size_table={"허리": [33, 35], "엉덩이": [47, 49]}),
        dict(source, product_no=3, category_names=["스커트"], detail_text="",
             size_table={"허리": [33, 35], "엉덩이": [47, 49]}),
    ]
    for record in records:
        record["source_url"] = f"https://shop.example/product/season/{record['product_no']}/"
    (crawl_dir / "shop.jsonl").write_text("\n".join(map(json.dumps, records)), encoding="utf-8")
    seed = tmp_path / "brands_seed.csv"
    seed.write_text("slug,official_url\nshop,https://shop.example\n", encoding="utf-8")
    out = tmp_path / "products_full.csv"
    for name, value in {"DATA": tmp_path, "CRAWL_DIR": crawl_dir, "BRANDS_CSV": seed, "OUT_CSV": out,
                        "_PREV_SZ": {}, "_PREV_TAGS": {}}.items():
        monkeypatch.setattr(crawl, name, value)
    count, stats = crawl.build_csv({})
    assert count == 2
    assert stats["dropped_dupe_image"] == 1
    with out.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert [r["product_no"] for r in rows] == ["1", "2"]
    assert rows[1]["season"] == ""


def test_grade_and_points_page_do_not_replace_incumbent():
    a, b = ("shop", "1"), ("shop", "2")
    for name, detail in (
        ("[SAMPLE] 울 코트", ""), ("울 코트 [SAMPLE]", ""), ("울 코트 - B품", ""), ("울 코트 [스크래치]", ""),
        ("[REFURB] 울 코트", ""), ("[춘일가옥 등급반영]울 코트", ""),
        ("울 코트 (80%)", "* 리퍼브 상품은 매장디스플레이 또는 모델 촬영 착용 제품들로"),
        ("울 코트 (80%)", "소재 울 100% * 리퍼브 상품은 매장디스플레이 또는 모델 촬영 착용 제품들로"),
    ):
        old = dict(row(1, status="SOLD_OUT"), _sale_grade="")
        new = dict(row(2, name=name), _sale_grade=crawl._fold_sale_grade(name, detail))
        audit = {}
        active = [old]
        crawl._resolve_folds([old, new], active, {b: ("같은 대표컷", a, ())}, (),
                             {b: {"M"}}, {}, {}, lambda _: None, audit=audit)
        assert active == [old]
        assert audit[b][2:] == [a, "판매 등급·구매 조건이 다른 주소"]


def test_fold_aliases_only_include_confirmed_final_same_garment():
    a, b, c, d = (("shop", str(i)) for i in range(1, 5))
    old, current, different, sample = [
        dict(r, source_url=f"https://shop.example/product/coat/{r['product_no']}/",
             _sale_grade=crawl._fold_sale_grade(r["name"]))
        for r in (row(1, status="SOLD_OUT"), row(2), row(3, name="캐시미어 코트"), row(4, name="[SAMPLE] 울 코트"))
    ]
    active = [old]
    members = {}
    crawl._resolve_folds([old, current, different, sample], active,
                         {c: ("같은 대표컷", a, ()), d: ("같은 대표컷", a, ()), b: ("같은 대표컷", a, ())},
                         (), {b: {"M"}}, {}, {}, lambda _: None,
                         members_out=members, gallery={k: {"same-photo"} for k in (a, b, c, d)})
    assert active == [current]
    assert [(r["product_no"], r["former"]) for r in members[current["source_url"]]] == [("1", True)]



def test_matching_names_do_not_join_different_declared_fabrics():
    a, b = ("shop", "1"), ("shop", "2")
    old = dict(row(1, status="SOLD_OUT"), source_url="https://shop.example/product/coat/1/")
    new = dict(row(2), source_url="https://shop.example/product/coat/2/")
    members = {}
    active = [old]
    crawl._resolve_folds([old, new], active, {b: ("같은 대표컷", a, ())}, (),
                         {b: {"M"}}, {}, {}, lambda _: None, members_out=members,
                         gallery={a: {"same"}, b: {"same"}},
                         declared_material={a: "Material COTTON 60% POLYESTER 37% SPAN 3%",
                                            b: "Material POLYURETHANE 100%"})
    assert active == [new]
    assert not members



def test_numbered_shell_declarations_stop_fold_member_carry():
    a, b = ("shop", "1"), ("shop", "2")
    old = dict(row(1, status="SOLD_OUT"), source_url="https://shop.example/product/coat/1/")
    new = dict(row(2), source_url="https://shop.example/product/coat/2/")
    single = "SHELL ACETATE 89% POLYESTER 11%"
    panels = "SHELL 1) COTTON 100% 2) POLYESTER 100%"
    multi = crawl._fold_material_declaration(single, panels, None)
    assert multi.startswith("SHELL 1)")
    assert crawl._fold_material_declaration(None, None, "겉감(1) 면 100%")
    for left, right in ((single, multi), (multi, single), ("", multi)):
        active, members = [old], {}
        crawl._resolve_folds([old, new], active, {b: ("같은 대표컷", a, ())}, (),
                             {b: {"M"}}, {}, {}, lambda _: None, members_out=members,
                             gallery={a: {"same"}, b: {"same"}}, declared_material={a: left, b: right})
        assert active == [new]
        assert not members


def test_bad_shell_total_does_not_borrow_another_pages_composition():
    a, b = ("shop", "1"), ("shop", "2")
    old = dict(row(1, status="SOLD_OUT"), source_url="https://shop.example/product/coat/1/")
    new = dict(row(2), source_url="https://shop.example/product/coat/2/")
    fabric = {a: "[SHELL] RAYON 85% WOOL 11% POLYURETHANE 4%",
              b: "[SHELL] RAYON 84% WOOL 12% POLYURETHANE43%"}
    active, members = [old], {}
    crawl._resolve_folds([old, new], active, {b: ("같은 대표컷", a, ())}, (),
                         {b: {"M"}}, fabric, {}, lambda _: None, members_out=members,
                         gallery={a: {"same"}, b: {"same"}})
    assert active == [new]
    assert not members
    assert not crawl._fold_uncertain_shell("", "[SHELL] COTTON 100% [LINING] WOOL 100%")


def test_expanded_options_and_spelling_do_not_lose_same_garment_link():
    old = dict(row(1, name="SIPT7048 side banding essential trousers_Black"), options="Black | S | M")
    new = dict(row(2, name="SIPT7048 side banding essential trousers"), options="Black | Beige | S | M")
    assert crawl._fold_same_garment(old, new, {"a", "b"})
    assert not crawl._fold_same_garment(old, dict(new, options="Beige | S | M"), {"a", "b"})
    old["name"], new["name"] = "Eddy Apron Garment Dye, Black", "(P.O) Eddy Apron Garment Dyed, Black"
    assert crawl._fold_same_garment(old, new, {"a", "b"})
    assert not crawl._fold_same_garment(old, dict(new, name="Eddy Apron Garment Dyed, Olive"), {"a", "b"})



def test_missing_category_and_reorder_notice_keep_same_product_aliases():
    old = dict(row(1, name="(08.18 PM6:00) 925 silver chain 001", category="jewelry"), options="OS")
    new = dict(row(2, name="(10.20 PM6:00) 925 silver chain 001", category="other"), options="OS")
    assert crawl._fold_same_garment(old, new, {"a", "b"})
    assert not crawl._fold_same_garment(old, new, {"a"})
    assert not crawl._fold_same_garment(old, dict(new, category_code="shoes"), {"a", "b"})
    old = row(1, name="Charlotte v-neck pullover")
    new = row(2, name="2ND / Charlotte v-neck pullover")
    assert crawl._fold_same_garment(old, new, {"a", "b"})


def test_equal_options_rerun_with_different_complete_shells_keeps_both():
    name = "썸머울 원 턱 릴렉스 슬랙스 (블랙)"
    candidates = [
        {**row(no, brand="noirer", name=name, item="슬랙스", category="bottoms"),
         "representative_color": "블랙", "price": 142000}
        for no in (667, 1393)
    ]
    a, b = (crawl._fold_key(r) for r in candidates)
    options = ("48", "50", "52")
    retained = candidates[:]
    events = []
    crawl.fold_reruns(retained, {}, opt={a: options, b: options}, log=events)
    links = {(brand, no): ("재등록", (brand, keep), ())
             for _, brand, keep, drops in events for no in drops}
    fabric = {
        a: "WOOL 56% POLYESTER 24% VISCOSE 18% POLYURETHANE 2%",
        b: "WOOL 50% POLYESTER 50%",
    }
    assert resolve(candidates, retained, links, buyable={a: set(options), b: set(options)},
                   fabric=fabric) == candidates
