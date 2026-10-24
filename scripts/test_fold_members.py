"""접힌 주소의 수기·실측·소재를 현재 주소 근거와 견준다."""
import json

import tag_items as tag
import size_from_ocr as size
from fold_members import FILE, load_fold_members, number_overrides, select


def row(no, **fields):
    return dict(brand_slug="shop", product_no=str(no), source_url=f"https://shop.example/product/item/{no}/",
                name="울 코트", category="Outerwear", category_code="outer", options="S | M", **fields)


def test_only_current_survivor_can_load_aliases(tmp_path):
    current, old = row(2), row(1, survivor_no="2")
    u = current["source_url"]
    (tmp_path / FILE).write_text(json.dumps({u: [old]}))
    assert load_fold_members(tmp_path, [current]) == {u: [old]}
    assert not load_fold_members(tmp_path, [current, old])
    assert not load_fold_members(tmp_path, [{**current, "product_no": "3"}])
    same_url = {**old, "source_url": u}
    (tmp_path / FILE).write_text(json.dumps({u: [same_url]}))
    assert load_fold_members(tmp_path, [current]) == {u: [same_url]}


def test_manual_survivor_wins_and_conflicting_donors_are_reported():
    current, old, other = row(2), row(1), row(3)
    members = {current["source_url"]: [old, other]}
    values = {("shop", "1"): "코트", ("shop", "3"): "재킷"}
    reports = []
    assert not number_overrides(values, [current], members, "품목", reports.append)
    assert len(reports) == 1
    assert select(values | {("shop", "2"): "코트"}, ("shop", "2"), values, lambda *args: None) == ("shop", "2")
    assert number_overrides({("shop", "1"): "코트"}, [current], members, "품목") == {("shop", "2"): "코트"}


def test_fold_color_uses_matching_caption_only_from_current_images(tmp_path, monkeypatch):
    import crawl_cafe24 as crawl

    monkeypatch.setattr(crawl, "CRAWL_DIR", tmp_path)
    ocr = tmp_path / "ocr"
    ocr.mkdir()
    current = dict(row(2), name="Zip-Up Jacket_Forest Mist", representative_color="")
    old = row(1)
    key = ("shop", "2")
    inherited = {key: "차콜"}
    members = {current["source_url"]: [old]}
    text = "Colors\nForest Mist: 겨울숲을 닮은 무디한 그린\nBlack: 선명한 블랙"
    record = dict(product_no=1, ocr_text=text, images=[dict(url="shared", chars=30)])
    path = ocr / "shop.jsonl"
    path.write_text(json.dumps(record), encoding="utf-8")

    assert crawl._fold_color_captions([current], members, inherited, {key: {"shared"}}) == {key: "그린"}
    assert not crawl._fold_color_captions([current], members, inherited, {key: {"unshared"}})
    assert not crawl._fold_color_caption("Zip-Up Jacket_Sea Mist", text)
    assert not crawl._fold_color_caption(current["name"], text.replace("Colors\n", ""))
    assert not crawl._fold_color_caption(current["name"], text + "\nForest Mist: 블랙")


def test_manual_fold_size_keeps_existing_conflicting_table(monkeypatch):
    monkeypatch.setattr(size, "manual_size_exclusions", lambda: (set(), set()))
    current, old = row(2), row(1)
    u, old_u = current["source_url"], old["source_url"]
    table = dict(source="manual", size_names=["S", "M"], sizes={"총장": [65, 66]})
    existing = dict(source="html", size_names=["S", "M"], sizes={"총장": [86, 89]})
    out = {u: existing}
    args = ([current], {u: current}, {u: [old]}, {}, {old_u: table}, {old_u: "shop"}, set(), set(), {})
    assert size.restore_fold_sizes(out, *args)
    assert out[u] == existing
    out.clear()
    assert not size.restore_fold_sizes(out, *args)
    assert out[u] == table


def test_fold_size_checks_risky_axis_against_current_chart(tmp_path, monkeypatch):
    monkeypatch.setattr(size, "CRAWL", tmp_path)
    monkeypatch.setattr(size, "manual_size_exclusions", lambda: (set(), set()))
    current, old = row(2), row(1)
    u, old_u = current["source_url"], old["source_url"]
    chart = dict(source="ocr", size_names=["S", "M"], sizes={"총장": [85, 87], "허리": [34, 36]})
    args = ([current], {u: current}, {u: [old]}, {old_u: chart}, {}, {}, set(), set(), {})

    out = {}
    size.restore_fold_sizes(out, *args)
    assert out[u]["sizes"] == {"총장": [85, 87]}
    saved = tmp_path / "ocr"
    saved.mkdir()
    (saved / "shop.jsonl").write_text(json.dumps({
        "product_no": 1, "images": [{"url": "chart", "chars": 30}]}), encoding="utf-8")
    (tmp_path / "shop.jsonl").write_text(json.dumps({
        "product_no": 2, "detail_images": ["chart"]}), encoding="utf-8")
    out.clear()
    size.restore_fold_sizes(out, *args)
    assert out[u]["sizes"] == chart["sizes"]


def test_fold_manual_size_does_not_add_unchecked_axis(monkeypatch):
    monkeypatch.setattr(size, "manual_size_exclusions", lambda: (set(), set()))
    current, old = row(2), row(1)
    u, old_u = current["source_url"], old["source_url"]
    table = dict(source="manual", size_names=["S", "M"], sizes={"총장": [85, 87], "허리": [34, 36]})
    own = dict(source="html", size_names=["S", "M"], sizes={"총장": [85, 87]})
    args = ([current], {u: current}, {u: [old]}, {}, {old_u: table}, {old_u: "shop"}, set(), set(), {})
    out = {u: own}
    size.restore_fold_sizes(out, *args)
    assert out[u]["sizes"] == own["sizes"]
    own["sizes"]["허리"] = [34, 36]
    out[u] = own
    size.restore_fold_sizes(out, *args)
    assert out[u]["sizes"] == table["sizes"]


def test_fold_html_size_can_be_confirmed_by_two_named_rows_in_shared_image(tmp_path, monkeypatch):
    monkeypatch.setattr(size, "CRAWL", tmp_path)
    monkeypatch.setattr(size, "manual_size_exclusions", lambda: (set(), set()))
    current, old = dict(row(2), options="S | M | L"), row(1)
    u, old_u = current["source_url"], old["source_url"]
    table = dict(source="html", size_names=["S", "M", "L"],
                 sizes={"허리": [34, 36, 38], "엉덩이": [45.5, 47.5, 49.5], "총장": [52, 53, 54]})
    text = "허리 힙 밑단 총장\nS 34 45.5 48 52\nM 30 47.5 50 53\nL 38 49.5 52 54"
    args = ([current], {u: current}, {u: [old]}, {old_u: table}, {}, {}, set(), set(), {})
    stored = tmp_path / "ocr"
    stored.mkdir()
    (stored / "shop.jsonl").write_text(json.dumps({
        "product_no": 1, "images": [{"url": "chart", "chars": len(text)}]}), encoding="utf-8")
    (tmp_path / "shop.jsonl").write_text(json.dumps({
        "product_no": 2, "detail_images": ["chart"]}), encoding="utf-8")

    out = {}
    size.restore_fold_sizes(out, *args, ocr={("shop", "1"): text})
    assert out[u]["sizes"] == table["sizes"]
    out.clear()
    size.restore_fold_sizes(out, *args, ocr={("shop", "1"): text.replace("L 38", "L 39")})
    assert "허리" not in out[u]["sizes"]


def test_material_fold_vetoes_conflicting_fiber(monkeypatch):
    current, old = row(2), row(1)
    u, old_u = current["source_url"], old["source_url"]
    blend = [{"p": "", "v": [["울", 100]]}]
    monkeypatch.setattr(tag, "blend_of_brand", lambda *args, **kwargs: {old_u: blend})
    mats, raw = {}, {}
    args = ("shop", [current], {u: [old]}, mats, {u: ("none",)}, raw)
    assert not tag.restore_fold_material(*args, {u: {"코튼"}}, {}, {}, {})
    assert not mats
    assert tag.restore_fold_material(*args, {u: {"울"}}, {}, {}, {}) == {u: old_u}
    assert mats[u] == blend



def test_material_fold_leaves_original_and_reorder_blends_open(monkeypatch, tmp_path):
    current, old = row(2), row(1)
    u, old_u = current["source_url"], old["source_url"]
    record = {"2": {"ocr_text": "기존 원단 - COTTON 80%, POLYESTER 20%\n리오더 원단 - COTTON 100%"}}
    monkeypatch.setattr(tag, "DATA", tmp_path)
    monkeypatch.setattr(tag, "CRAWL", tmp_path / "crawl")
    monkeypatch.setattr(tag, "OCR", tmp_path / "crawl" / "ocr")
    monkeypatch.setattr(tag, "BROWSER", tmp_path / "crawl" / "browser")
    monkeypatch.setattr(tag, "load_latest", lambda path: record if path == tag.OCR / "shop.jsonl" else {})
    refused = set()
    tag.blend_of_brand("shop", [current], fold_refused=refused)
    assert refused == {u}

    blend = [{"p": "", "v": [["코튼", 80], ["폴리에스터", 20]]}]
    monkeypatch.setattr(tag, "blend_of_brand", lambda *args, **kwargs: {old_u: blend})
    mats = {}
    args = ("shop", [current], {u: [old]}, mats, {u: ("none",)}, {}, {}, {}, {}, {})
    assert not tag.restore_fold_material(*args, refused=refused)
    assert not mats
    assert tag.restore_fold_material(*args) == {u: old_u}

    from build_styles import build

    indigo = dict(current, name="커브드 데님 팬츠 인디고")
    blue = dict(old, name="커브드 데님 팬츠 블루")
    records, _, _ = build([indigo, blue], {u: {"mat_versioned": True}, old_u: {"mat": blend}})
    assert records[0]["style_id"] != records[1]["style_id"]


def test_previous_style_member_can_join_compatible_survivors():
    from build_styles import build

    old = {**row(1, former=True), "name": "Classic field coat (Black)", "price": 150000}
    current = {**row(2), "name": "[LAST] Classic field coat (Black)", "price": "150000"}
    mate = {**row(3), "name": "Classic field coat (Navy)", "price": "150000"}
    members = {current["source_url"]: [old]}
    rows = [current, mate]
    baseline, _, _ = build(rows)
    assert baseline[0]["style_id"] != baseline[1]["style_id"]
    restored, _, _ = build(rows, fold_members=members)
    assert restored[0]["style_id"] == restored[1]["style_id"]
    navy = [{"p": "", "v": [["울", 100]]}]
    black = [{"p": "", "v": [["코튼", 100]]}]
    incompatible, _, _ = build(rows, {current["source_url"]: {"mat": black}, mate["source_url"]: {"mat": navy}},
                               fold_members=members)
    assert incompatible[0]["style_id"] != incompatible[1]["style_id"]



def test_same_ocr_size_text_can_correct_a_shifted_machine_table(monkeypatch):
    monkeypatch.setattr(size, "manual_size_exclusions", lambda: (set(), set()))
    current, old = row(2), row(1)
    u, old_u = current["source_url"], old["source_url"]
    official = "Size Guide | FREE\n가슴너비 45.5\n소매길이 34\n소매통 17.5\n사이즈 측정기준 : cm"
    table = dict(source="manual", size_names=["FREE"], sizes={"가슴": [45.5], "소매길이": [34], "소매통": [17.5]})
    machine = dict(source="ocr", size_names=["FREE"], sizes={"소매길이": [10], "소매통": [60.17]})
    out = {u: machine}
    args = ([current], {u: current}, {u: [old]}, {}, {old_u: table}, {old_u: "shop"}, set(), set(), {})
    size.restore_fold_sizes(out, *args, ocr={("shop", "2"): official, ("shop", "1"): official})
    assert out[u] == {**table, "fold_source_url": old_u}
    other = official.replace("45.5", "41")
    out = {u: machine}
    size.restore_fold_sizes(out, *args, ocr={("shop", "2"): other, ("shop", "1"): official})
    assert out[u] == machine



def test_style_mates_can_both_have_replaced_addresses():
    from build_styles import build

    a = {**row(2), "name": "[LAST] Classic field coat (Black)"}
    b = {**row(4), "name": "[마지막 수량] Classic field coat (Navy)"}
    old_a = {**row(1, former=True), "name": "Classic field coat (Black)"}
    old_b = {**row(3, former=True), "name": "Classic field coat (Navy)"}
    members = {a["source_url"]: [old_a], b["source_url"]: [old_b]}
    recs, _, _ = build([a, b], fold_members=members)
    assert recs[0]["style_id"] == recs[1]["style_id"]
    assert len(recs) == 2



def test_fold_style_does_not_link_plain_and_woven():
    from build_styles import build

    old = {**row(1, former=True), "name": "(07.14 PM6:00) wallabee shoes - woven black"}
    current = {**row(2), "name": "(10.08 PM6:00) wallabee shoes - woven black"}
    for colour in ("black", "brown"):
        mate = {**row(3), "name": f"(07.14 PM6:00) wallabee shoes - plain {colour}"}
        records, _, _ = build([current, mate], fold_members={current["source_url"]: [old]})
        assert records[0]["style_id"] != records[1]["style_id"]


def test_style_can_restore_a_lone_mate_to_an_existing_survivor_group():
    from build_styles import build

    a = {**row(2), "name": "[LAST] Classic field coat (Black)"}
    b = {**row(4), "name": "[LAST] Classic field coat (Navy)"}
    c = {**row(5), "name": "Classic field coat (Beige)"}
    old = {**row(1, former=True), "name": "Classic field coat (Black)"}
    recs, _, _ = build([a, b, c], fold_members={a["source_url"]: [old]})
    assert len({r["style_id"] for r in recs}) == 1


def test_size_pipeline_retains_ocr_for_folded_donor(tmp_path, monkeypatch):
    import csv
    import sys

    current, donor, unrelated = row(2), row(1, survivor_no="2"), row(3)
    with (tmp_path / "products_full.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(current))
        writer.writeheader()
        writer.writerow(current)
    (tmp_path / FILE).write_text(json.dumps({current["source_url"]: [donor]}), encoding="utf-8")
    crawl_dir = tmp_path / "crawl"
    ocr_dir = crawl_dir / "ocr"
    ocr_dir.mkdir(parents=True)
    ocr_rows = [{**entry, "ocr_text": "가슴 45 소매길이 34"} for entry in (current, donor, unrelated)]
    ocr_rows += [{**current, "ocr_text": "가슴 47 소매길이 35"}]
    (ocr_dir / "shop.jsonl").write_text("\n".join(map(json.dumps, ocr_rows)), encoding="utf-8")
    for key, value in {"DATA": tmp_path, "CRAWL": crawl_dir, "OCR": ocr_dir, "BROWSER": crawl_dir / "browser",
                       "OUT": tmp_path / "product_sizes.json", "MANUAL": tmp_path / "manual_sizes.csv",
                       "WRONG": tmp_path / "size_wrong.csv"}.items():
        monkeypatch.setattr(size, key, value)
    monkeypatch.setattr(size, "write_stats", lambda *_: None)
    monkeypatch.setattr(sys, "argv", ["size_from_ocr.py"])
    seen = {}

    def capture(*args):
        seen.update(args[-1])
        return []

    monkeypatch.setattr(size, "restore_fold_sizes", capture)
    size.main()
    assert list(seen) == [("shop", "2"), ("shop", "1")]
    assert seen["shop", "2"] == "가슴 47 소매길이 35"
