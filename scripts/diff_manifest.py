"""두 재생성 판의 입력 지문과 출력 행을 대조한다."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from run_manifest import BRAND, CLOCK_FILES, OUTPUTS, csv_records, fingerprint, json_records, packed

SHARED = "*"
CROSS_BRAND = {"brand_similar.json", "similar_items.json", "similar_axes.json",
               "photo_pred.json", "photo_fill_metrics.json"}
RANKINGS = {"similar_items.json", "similar_axes.json"}


def neighbors(values, index):
    return [index[v] if i % 2 == 0 else v for i, v in enumerate(values)]


def changed_paths(before, after):
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


def input_changes(before, after):
    scopes = defaultdict(list)
    for name in changed_paths(before, after):
        old, new = before.get(name, {}), after.get(name, {})
        if old.get("sha256") == new.get("sha256"):
            continue
        if (brand := old.get("brand") or new.get("brand")):
            scopes[brand].append(name)
            continue
        previous, current = old.get("by_brand", {}), new.get("by_brand", {})
        brands = changed_paths(previous, current)
        for brand in brands:
            if brand:
                scopes[brand].append(name)
        if (not brands or "" in brands or name == "brands_seed.csv"
                or old.get("columns_sha256") != new.get("columns_sha256")):
            scopes[SHARED].append(name)
    return scopes


def row_brand(row):
    brand = row.get("brand_slug") or row.get("브랜드") or ""
    return brand if BRAND.fullmatch(brand) else SHARED


def catalog_keys(directory):
    path = directory / "products_full.csv"
    if not path.exists():
        return {}, {}
    urls, ids = {}, {}
    for row in csv_records(path):
        brand = row_brand(row)
        if url := row.get("source_url"):
            urls[url] = brand
        if no := row.get("product_no"):
            ids[f"{brand}-{no}"] = brand
    return urls, ids


def rows(path, name, catalog):
    urls, ids = catalog
    if name.endswith(".csv"):
        for row in csv_records(path):
            key = row.get("product_no") or row.get("상품번호") or (
                packed([row.get("열쇠"), row.get("정가"), row.get("갈린_칸")])
            )
            yield row_brand(row), key, row
        return

    index = None
    for record, key, value in json_records(path, OUTPUTS[name]):
        if name in CLOCK_FILES and key == "generated_at":
            continue
        if name in RANKINGS:
            if not record and key == "index":
                index = value
                continue
            if record:
                # 순번이 달라져도 같은 상품을 가리키면 같은 행이다.
                if name == "similar_axes.json":
                    value = {k: neighbors(v, index) if isinstance(v, list) else v for k, v in value.items()}
                else:
                    value = neighbors(value, index)
                yield ids.get(key, SHARED), key, value
                continue
        if record and name in {"brand_similar.json", "styles_stats.json"}:
            yield key if BRAND.fullmatch(key) else SHARED, key, value
            continue
        brand = (row_brand(value) if isinstance(value, dict) else SHARED) if record else SHARED
        if brand == SHARED and record:
            brand = urls.get(key, SHARED)
        yield brand, key, value


class OutputMismatch(ValueError):
    pass


def checked_path(directory, name, entry):
    path = directory / name
    if entry is None:
        if path.exists():
            raise OutputMismatch(f"파일 지문이 기록에 없어요 ({name})")
        return None
    if not path.is_file() or fingerprint(path, clock=name in CLOCK_FILES)["sha256"] != entry["sha256"]:
        raise OutputMismatch(f"파일 지문이 기록과 달라요 ({name})")
    return path


def signatures(path, name, catalog):
    if path is None:
        return {}
    found = defaultdict(Counter)
    for brand, key, row in rows(path, name, catalog):
        found[(brand, key)][hashlib.sha256(packed(row).encode()).digest()] += 1
    return found


def compare(before, after, old_dir, new_dir):
    if before.get("version") != 1 or after.get("version") != 1:
        raise ValueError("지원하지 않는 재생성 기록이에요.")
    inputs = input_changes(before["inputs"], after["inputs"])
    scripts = changed_paths(before["scripts"], after["scripts"])
    partial = bool(before.get("errors") or after.get("errors"))
    old_catalog, new_catalog = catalog_keys(old_dir), catalog_keys(new_dir)
    counts = Counter()
    for name in OUTPUTS:
        old_entry, new_entry = before["outputs"].get(name), after["outputs"].get(name)
        old_path = checked_path(old_dir, name, old_entry)
        new_path = checked_path(new_dir, name, new_entry)
        if old_entry == new_entry:
            continue
        old = signatures(old_path, name, old_catalog)
        new = signatures(new_path, name, new_catalog)
        for brand, key in old.keys() | new.keys():
            old_rows, new_rows = old.get((brand, key), Counter()), new.get((brand, key), Counter())
            removed = sum((old_rows - new_rows).values())
            added = sum((new_rows - old_rows).values())
            if not (added or removed):
                continue
            own = bool(inputs.get(brand)) and brand != SHARED
            shared = bool(inputs.get(SHARED))
            cross = name in CROSS_BRAND
            if not partial and own and not (scripts or shared or cross):
                cause = "brand_input_only"
            elif not partial and scripts and not (own or shared or (inputs and (cross or brand == SHARED))):
                cause = "script_change"
            else:
                cause = "both_or_unknown"
            changed = min(added, removed)
            for operation, amount in (("added", added - changed), ("changed", changed),
                                      ("removed", removed - changed)):
                if amount:
                    counts[(brand, name, cause, operation)] += amount
    return inputs, scripts, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("before_outputs", type=Path)
    parser.add_argument("after_outputs", type=Path)
    parser.add_argument("--csv", type=Path, help="브랜드·파일·원인·변경 종류별 집계 저장")
    args = parser.parse_args()
    try:
        before, after = (json.loads(path.read_text(encoding="utf-8")) for path in (args.before, args.after))
        inputs, scripts, counts = compare(before, after, args.before_outputs, args.after_outputs)
    except OutputMismatch as exc:
        parser.exit(2, f"{exc}\n")
    except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        parser.exit(2, f"비교할 수 없어요 ({type(exc).__name__}).\n")

    records = []
    for brand, names in sorted(inputs.items()):
        records.extend(("input", brand, name, "", "", "") for name in names)
    records.extend(("script", SHARED, name, "", "", "") for name in scripts)
    records.extend(("output", brand, name, cause, op, count)
                   for (brand, name, cause, op), count in sorted(counts.items()))
    for kind, brand, file, cause, operation, count in records:
        print(f"{kind}\t{brand}\t{file}" + (f"\t{cause}\t{operation}\t{count}" if kind == "output" else ""))
    totals = Counter()
    for (_, _, cause, _), n in counts.items():
        totals[cause] += n
    print(f"합계 {sum(totals.values())}행")
    for cause in ("brand_input_only", "script_change", "both_or_unknown"):
        print(f"  {cause}\t{totals[cause]}")
    if args.csv:
        with args.csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(("kind", "brand", "file", "attribution", "operation", "count"))
            writer.writerows(records)


if __name__ == "__main__":
    main()
