import csv
import difflib
import json
import math
import random
import sys
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

import pytest

import build_styles
import crawl_cafe24 as crawl
import export_app_data as export
import product_desc
import refine_items
import size_from_ocr as size
import tag_items

# 골든 픽스처는 실제 상품 자료라 공개 저장소에 두지 않는다 — 데이터 저장소(data/eval/golden)에서 읽고, 없으면 건너뛴다.
FIXTURE = Path(__file__).resolve().parents[1] / "data" / "eval" / "golden" / "catalog_golden.json"
pytestmark = pytest.mark.skipif(not FIXTURE.exists(), reason="골든 픽스처가 없다(데이터 저장소의 data/eval/golden)")


def _write_csv(path, rows):
    if rows:
        fields = list(dict.fromkeys(key for row in rows for key in row))
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)


def _run(cases, path, monkeypatch):
    # 저장 크롤의 실측·혼용률·품목 근거와 수기 줄을 임시 폴더에 풀어 쓴다.
    path.mkdir()
    base = path / "crawl"
    batches = defaultdict(list)
    rows = []
    for case in cases:
        d = case["crawl"]
        r = dict(case["catalog"], brand_slug=d["brand_slug"], product_no=str(d["product_no"]),
                 source_url=d["source_url"], name=d["name"])
        rows.append(r)
        batches[base / f'{d["brand_slug"]}.jsonl'].append(d)
        for source, entry in case.get("sources", {}).items():
            batches[base / source / f'{d["brand_slug"]}.jsonl'].append(
                dict(entry, brand_slug=d["brand_slug"], product_no=d["product_no"], source_url=d["source_url"])
            )
    for file, entries in batches.items():
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    _write_csv(path / "products_full.csv", rows)
    _write_csv(path / "manual_sizes.csv", [r for c in cases for r in c.get("manual_sizes", [])])

    for module in (crawl, size, tag_items, refine_items):
        monkeypatch.setattr(module, "DATA", path)
    monkeypatch.setattr(crawl, "CRAWL_DIR", base)
    for module in (size, tag_items):
        monkeypatch.setattr(module, "CRAWL", base)
        monkeypatch.setattr(module, "OCR", base / "ocr")
        monkeypatch.setattr(module, "BROWSER", base / "browser")
    monkeypatch.setattr(size, "OUT", path / "product_sizes.json")
    monkeypatch.setattr(size, "WRONG", path / "size_wrong.csv")
    monkeypatch.setattr(size, "MANUAL", path / "manual_sizes.csv")
    monkeypatch.setattr(size, "_COL_DROP", {})
    monkeypatch.setattr(tag_items, "SIZEGUIDE", base / "sizeguide")
    monkeypatch.setattr(tag_items, "_LEX", None)
    monkeypatch.setattr(tag_items, "_SLEEVE", None)
    monkeypatch.setattr(tag_items, "_PADDLE", None)
    monkeypatch.setattr(tag_items, "_LLM_MAT", None)
    monkeypatch.setattr(sys, "argv", ["size_from_ocr.py"])
    write_stats = size.write_stats
    monkeypatch.setattr(size, "write_stats",
                        lambda *args: write_stats(*args, path=path / "size_stats.json"))
    size.main()
    sizes = json.loads(size.OUT.read_text(encoding="utf-8"))

    brands = defaultdict(list)
    for r in rows:
        brands[r["brand_slug"]].append(r)
    tagger = tag_items.Tagger(json.loads(tag_items.VOCAB.read_text(encoding="utf-8")))
    tags = {}
    representative = {} if any("representative_material" in c["expected"] for c in cases) else None
    for brand, items in brands.items():
        materials = tag_items.blend_of_brand(brand, items, representative=representative)
        prepared, store_lines = tag_items.prepare_brand(brand, items)
        for row, body, _, quality, color_text in prepared:
            url = row["source_url"]
            tags[url] = {
                "mat": materials.get(url, []),
                "tags": tagger.tag(row["category"], row["name"], body, color_text, quality,
                                   sleeve_cm=tag_items.sleeve_of(url), store_lines=store_lines),
            }
    evidence = refine_items.crawl_evidence(rows)
    result = {}
    for r, case in zip(rows, cases):
        d = case["crawl"]
        url, name = r["source_url"], r["name"]
        desc, spec, opts = d.get("description", ""), d.get("spec"), d.get("options")
        r["representative_color"] = crawl.pick_color(name, desc, spec, opts)
        code = crawl.classify_category(name, d.get("category_names", []), desc, opts)
        item, reason = refine_items.refined_item(
            r, sizes, tags, {}, evidence.get((r["brand_slug"], r["product_no"]), (False, None, "", {}))
        )
        r["item_type"] = item
        result[url] = {"size": sizes.get(url), "material": tags[url]["mat"],
                       "colour": r["representative_color"], "item": [code, item, reason]}
    styles, groups, _ = build_styles.build(rows, tags, sizes)
    for group in groups.values():
        members = sorted(row["product_no"] for row in group)
        for style in group:
            result[style["source_url"]]["style"] = [style["style_id"], members]
    assert len(styles) == len(result)
    _extra_stages(cases, rows, tags, representative, result, path, monkeypatch)
    # 새 사례는 원문으로 확인한 출력만 비교한다. 기존 사례는 다섯 출력을 모두 비교한다.
    for case in cases:
        url = case["crawl"]["source_url"]
        result[url] = {field: result[url][field] for field in case["expected"]}
    return result


def _extra_stages(cases, rows, tags, representative, result, path, monkeypatch):
    descriptions = {}
    gender_rows, gender_meta = [], {}
    pairs = defaultdict(list)
    for case, row in zip(cases, rows):
        d, want = case["crawl"], case["expected"]
        url = row["source_url"]
        if "named_item" in want:
            name = crawl.strip_trailing_color(crawl._TRAIL_PAREN.sub("", d["name"]))
            if row["category_code"] in crawl.ACC_TO_CATEGORY.values():
                item = crawl.match_acc(name, description=d.get("description", ""))
            else:
                item = crawl.swim_item_from_source(name, crawl.garment_head(name),
                                                  d.get("category_names", []), d.get("detail_text", ""))
            result[url]["named_item"] = item
        if "description" in want:
            descriptions[url] = d
        if "representative_material" in want:
            entry = tags[url]
            if url in representative:
                entry = dict(entry, mat_rep=representative[url])
            mat = entry["mat"]
            rep = export.material_representative(row, entry, mat)
            result[url]["representative_material"] = export.main_material(row, entry["tags"], mat, rep)
        if "gender" in want:
            cats = d.get("category_names", [])
            table = d.get("size_table")
            args = (d["name"], row["item_type"], crawl.top_length(table), crawl.shoulder_width(table),
                    row["category_code"], crawl.waist_span(table), d.get("description", ""),
                    d.get("detail_text", ""), d.get("options_all") or d.get("options") or [])
            gender = crawl.classify_gender(cats, case["gender_default"], *args)
            gender_rows.append(dict(row, gender_target=gender))
            gender_meta[row["brand_slug"], row["product_no"]] = (
                crawl.classify_gender(cats, "?", *args) == "?", None)

        if "survives" in want:
            pairs[case["rule"], case["pair"]].append((row, d))

    if descriptions:
        monkeypatch.setattr(product_desc, "OCR_VOCAB", None)
        selected = [r for r in rows if r["source_url"] in descriptions]
        mined = {(d["brand_slug"], str(d["product_no"])): c["sources"]["detail"]
                 for c in cases if (d := c["crawl"])["source_url"] in descriptions
                 and "detail" in c.get("sources", {})}
        built = export.build_descs(selected, descriptions, mined, tags)
        for r in selected:
            slug, number = r["brand_slug"], r["product_no"]
            result[r["source_url"]]["description"] = built.get(slug, {}).get(f"{slug}-{number}")
    if gender_rows:
        crawl.length_jump_unisex(gender_rows, gender_meta)
        for r in gender_rows:
            result[r["source_url"]]["gender"] = r["gender_target"]

    manual_rows = [r for c in cases for r in c.get("manual_material", [])]
    if manual_rows:
        # 지난 주소로 적은 수기 행을 현재 상품 번호에 잇는 단계다.
        manual = path / "manual_mat.csv"
        _write_csv(manual, manual_rows)
        monkeypatch.setattr(tag_items, "MANUAL_MAT", manual)
        monkeypatch.setattr(tag_items, "MANUAL_MAT_RAW", {})
        fallback = {}
        tag_items.load_manual_mat(rows, fallback)
        for c in cases:
            if "manual_material" in c["expected"]:
                url = c["crawl"]["source_url"]
                result[url]["manual_material"] = fallback.get(url, [])
    if pairs:
        monkeypatch.setenv("FOLD_SALE_TWINS", "1")
    for (rule, _), members in pairs.items():
        assert len(members) == 2
        _fold_pair(rule, members, result)


def _fold_pair(rule, members, result):
    # 사진을 먼저 모으는 수집 순서를 보존한다.
    members = sorted(members, key=lambda member: member[1].get("crawl_order", 0))
    pending, photos, galleries, tables, stems, options = [], defaultdict(list), {}, {}, {}, {}
    for row, d in members:
        key = row["brand_slug"], row["product_no"]
        pending.append(row)
        if rule == "same_photo":
            colors = set(filter(None, result[row["source_url"]]["colour"].split("·")))
            colors.update(c for opt in d.get("options", []) if "선택" not in opt
                          and (c := crawl.field_color(opt)))
            photos[d["image_url"]].append((key, colors))
        else:
            galleries[key] = set(d.get("gallery", [])) | set(d.get("detail_images", []))
            if d.get("image_url"):
                galleries[key].add(d["image_url"])
            tables[key] = json.dumps(d["size_table"], sort_keys=True) if d.get("size_table") else ""
            stems[key] = crawl._url_stem(row["source_url"])
            options[key] = tuple(opt.strip() for opt in row["options"].split("|") if opt.strip())
    if rule == "same_photo":
        crawl.fold_same_photo(pending, photos)
    else:
        assert rule == "sale_twin"
        crawl.fold_sale_twins(pending, galleries, tables, stems, options, meas=crawl._measurer(tables))
    survivors = {r["source_url"] for r in pending}
    for row, _ in members:
        url = row["source_url"]
        result[url]["survives"] = url in survivors


@pytest.fixture(scope="module")
def cases():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def actual(cases, tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        return _run(cases, tmp_path_factory.mktemp("catalog") / "data", patch)


def _compare(cases, expected, actual):
    diffs = []
    assert actual.keys() == expected.keys()
    for case in cases:
        d = case["crawl"]
        url = d["source_url"]
        if expected[url] == actual[url]:
            continue
        want = json.dumps(expected[url], ensure_ascii=False, indent=2, sort_keys=True)
        got = json.dumps(actual[url], ensure_ascii=False, indent=2, sort_keys=True)
        diffs.extend(difflib.unified_diff(want.splitlines(), got.splitlines(),
                                       f'{d["brand_slug"]}/{d["product_no"]} {d["name"]} 기대',
                                       "실제", lineterm=""))
    if diffs:
        pytest.fail("\n".join(diffs), pytrace=False)


def test_catalog_golden(cases, actual):
    expected = {case["crawl"]["source_url"]: case["expected"] for case in cases}
    assert cases and len(expected) == len(cases)
    _compare(cases, expected, actual)


def _tables(entry):
    yield entry
    for part in entry.get("size_parts", []):
        yield part


def test_catalog_size_columns_and_positive_values(actual):
    for url, entry in actual.items():
        if not entry.get("size"):
            continue
        for table in _tables(entry["size"]):
            widths = {len(v) for key in ("sizes", "ranges") for v in table.get(key, {}).values()}
            names = table.get("size_names")
            assert len(widths) == 1 and (names is None or widths == {len(names)}), (url, table)
            for column in table["sizes"].values():
                assert all(x is None or (math.isfinite(x) and x > 0) for x in column), (url, column)
            for column in table.get("ranges", {}).values():
                for cell in column:
                    if cell is not None:
                        assert all(math.isfinite(x) and x > 0 for x in cell), (url, cell)


def test_catalog_material_parts_sum_to_100(actual):
    for url, entry in actual.items():
        for part in entry.get("material", []):
            assert math.isclose(sum(value for _, value in part["v"]), 100, abs_tol=1e-6), (url, part)


@pytest.mark.parametrize("seed", [None, 20261210])
def test_catalog_input_order(cases, actual, tmp_path, monkeypatch, seed):
    reordered = list(reversed(cases))
    if seed is not None:
        random.Random(seed).shuffle(reordered)
    _compare(cases, actual, _run(reordered, tmp_path / "data", monkeypatch))


def test_small_hem_does_not_depend_on_unrelated_measurements():
    # hyein-seo Slashed Zip Jacket의 둘레를 단면으로 맞춘 표다.
    jacket = {
        "source": "html",
        "sizes": {"총장": [36.5, 38, 39.5, 41], "화장": [80, 82, 84, 86],
                  "가슴": [40.5, 43, 45.5, 48], "밑단": [23.5, 26, 28.5, 31]},
    }
    row = {"brand_slug": "hyein-seo", "category": "Outerwear", "name": "Slashed Zip Jacket"}
    for unrelated_hem in (13, 95):
        other = {
            "source": "html",
            "sizes": {"어깨": [52], "가슴": [58], "총장": [72], "밑단": [unrelated_hem]},
        }
        tables = {"jacket": deepcopy(jacket), **{i: deepcopy(other) for i in range(300)}}
        rows = {"jacket": row, **{i: dict(row, brand_slug="other") for i in range(300)}}
        size.drop_impossible(tables, rows)
        assert tables["jacket"] == jacket
        assert ("밑단" in tables[0]["sizes"]) == (unrelated_hem == 95)


@pytest.mark.parametrize("seed", [17, 103, 20261210])
def test_generated_size_columns_keep_their_names(seed):
    rng = random.Random(seed)
    names = ["XS", "S", "M", "L", "XL"]
    for _ in range(24):
        start = rng.randrange(len(names))
        end = rng.randrange(start + 1, len(names) + 1)
        lengths = sorted(rng.sample(range(60, 84), len(names)))
        waists = sorted(rng.sample(range(28, 60), len(names)))
        widths = [str(rng.randrange(-25, 1)) for _ in names]
        waist_ranges = [[v, v + 4] for v in waists]
        parsed = size.normalize_html({"총장": lengths, "허리": waists, "밑단": widths, "_names": names})
        entry = {"size_names": names, "sizes": parsed, "ranges": {"허리": waist_ranges}}
        sold = names[start:end]
        size.trim_unsold_sizes({"u": entry}, {"u": {"name": "팬츠"}}, {"u": rng.sample(sold, len(sold))})
        assert entry["size_names"] == sold
        assert entry["sizes"] == {"총장": lengths[start:end], "허리": waists[start:end]}
        assert entry["ranges"] == {"허리": waist_ranges[start:end]}


@pytest.mark.parametrize("seed", [17, 103, 20261210])
def test_generated_material_parts_keep_exact_totals(seed):
    rng = random.Random(seed)
    for _ in range(24):
        cotton, polyester = rng.sample(range(15, 86), 2)
        text = (f"겉감: Cotton {cotton}% Nylon {100 - cotton}%\n"
                f"안감: Polyester {polyester}% Rayon {100 - polyester}%")
        mix, _, _ = product_desc.mix(text)
        parts = {p["p"]: dict(p["v"]) for p in mix}
        assert parts == {
            "겉감": {"코튼": cotton, "나일론": 100 - cotton},
            "안감": {"폴리에스터": polyester, "레이온": 100 - polyester},
        }
        assert all(sum(values.values()) == 100 for values in parts.values())
