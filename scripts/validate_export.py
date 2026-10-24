#!/usr/bin/env python3
"""로컬 앱 내보내기의 조각과 공개 상품을 검사한다."""

import argparse
import csv
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

from platforms import APP_HOLD


_SHARDS = re.compile(
    r"(?:size-ranges|brand-similar|index/[a-z0-9-]+|"
    r"(?:brands|descs|cards|similar|similar-axis)/[a-z0-9-]+)"
    r"(?:\.<0\.\.([0-9]{1,4})>)?\.json"
)
_PRODUCT = re.compile(r"([a-z0-9][a-z0-9-]*)-([0-9]+)")
_UNSAFE_URL = re.compile(r"[\s\\\x00-\x1f\x7f]|%(?![0-9A-Fa-f]{2})")


def dropped_ids(data, excluded):
    paths = [data / "dead_products.csv", excluded, *sorted((data / "dead").glob("*.csv"))]
    dropped = set()
    for path in paths:
        if not path.exists() and path != excluded:
            continue
        with path.open(encoding="utf-8-sig", newline="") as file:
            rows = csv.DictReader(file)
            if not {"브랜드", "상품번호"} <= set(rows.fieldnames or []):
                raise ValueError("제외 목록 열")
            for row in rows:
                brand = (row["브랜드"] or "").strip()
                number = (row["상품번호"] or "").strip()
                if brand and number:
                    dropped.add(f"{brand}-{number}")
    return dropped


def valid_url(value, prefix):
    if not isinstance(value, str) or not value:
        return False
    if not re.match(r"(?i)^https?://", value):
        value = prefix + value
    if _UNSAFE_URL.search(value):
        return False
    try:
        url = urlsplit(value)
        return (url.scheme in {"http", "https"} and bool(url.hostname)
                and url.username is None and "%" not in url.netloc and url.port != 0)
    except ValueError:
        return False


def complete_part(part):
    if not isinstance(part, dict) or not isinstance(part.get("p"), str):
        return False
    pairs = part.get("v")
    if not isinstance(pairs, list) or not pairs:
        return False
    for pair in pairs:
        if (not isinstance(pair, list) or len(pair) != 2
                or not isinstance(pair[0], str) or not pair[0].strip()
                or type(pair[1]) not in (int, float) or not 0 < pair[1] <= 100):
            return False
    return math.isclose(math.fsum(pair[1] for pair in pairs), 100, rel_tol=0, abs_tol=1e-7)


def read_json(root, name):
    path = root / name
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise ValueError("조각 경로")

    def invalid_number(_):
        raise ValueError("유한하지 않은 수")

    def unique(keys):
        result = dict(keys)
        if len(result) != len(keys):
            raise ValueError("중복 JSON 키")
        return result

    raw = path.read_bytes()
    return json.loads(raw.decode("utf-8"), parse_constant=invalid_number, object_pairs_hook=unique), len(raw)


def inspect_export(root, dropped):
    root = root.resolve()
    try:
        catalog, _ = read_json(root, "catalog.json")
    except (ValueError, OSError, RecursionError):
        yield "파일 또는 JSON 오류", "catalog.json", "", ""
        return
    if (not isinstance(catalog, dict) or not isinstance(catalog.get("files"), dict)
            or not isinstance(catalog.get("brands"), list) or not isinstance(catalog.get("cats"), list)):
        yield "카탈로그 형식", "catalog.json", "", ""
        return

    prefixes = {}
    expected = {"size-ranges.json"}
    for brand in catalog["brands"]:
        if not isinstance(brand, dict) or not isinstance(brand.get("s"), str):
            yield "브랜드 번호표 형식", "catalog.json", "", "brands"
            continue
        slug = brand["s"]
        if slug in APP_HOLD:
            yield "보류 브랜드 노출", "catalog.json", slug, "brands"
        prefixes[slug] = brand["up"] if isinstance(brand.get("up"), str) else ""
        for folder, key in {"brands": "bp", "descs": "dp", "cards": "cp",
                            "similar": "sp", "similar-axis": "ap"}.items():
            count = brand.get(key)
            if type(count) is not int or not int(folder == "brands") <= count <= 10000:
                yield "브랜드 조각 수 형식", "catalog.json", slug, key
            elif count:
                suffix = f".<0..{count - 1}>" if count > 1 else ""
                expected.add(f"{folder}/{slug}{suffix}.json")
    for category in catalog["cats"]:
        if not isinstance(category, dict) or not isinstance(category.get("c"), str):
            yield "분류 번호표 형식", "catalog.json", "", "cats"
            continue
        expected.add(f"index/{category['c']}.json")

    files = catalog["files"]
    for name in sorted(expected - files.keys()):
        yield "매니페스트에 없는 조각", name, "", ""
    seen_files = {"catalog.json"}
    ids = {}
    neighbors = set()
    for pattern, meta in files.items():
        match = _SHARDS.fullmatch(pattern)
        if not match or not isinstance(meta, dict):
            yield "매니페스트 항목 형식", "catalog.json", "", "files"
            continue
        count = int(match[1]) + 1 if match[1] is not None else 1
        if (("parts" not in meta and "bytes" not in meta)
                or ("parts" in meta and (type(meta["parts"]) is not int or meta["parts"] != count))):
            yield "매니페스트 조각 수", pattern, "", "parts"
        folder = pattern.split("/")[0]
        found = ids.setdefault(folder, set())
        total_rows = total_bytes = 0
        for i in range(count):
            name = pattern.replace(f"<0..{match[1]}>", str(i)) if match[1] is not None else pattern
            if name in seen_files:
                yield "매니페스트 중복 조각", name, "", ""
                continue
            seen_files.add(name)
            try:
                payload, length = read_json(root, name)
            except (ValueError, OSError, RecursionError):
                yield "파일 또는 JSON 오류", name, "", ""
                continue
            total_bytes += length
            section = {"size-ranges.json": "rows", "brand-similar.json": "brands"}.get(name)
            if section and isinstance(payload, dict):
                payload = payload.get(section)
            list_shape = folder in {"index", "brands"}
            if not isinstance(payload, list if list_shape else dict):
                yield "조각 형식", name, "", ""
                continue
            total_rows += len(payload)
            if section:
                continue
            if list_shape:
                key = "i" if folder == "index" else "id"
                records = ((row.get(key), row) if isinstance(row, dict) else (None, row) for row in payload)
            else:
                records = payload.items()
            for ident, row in records:
                product = _PRODUCT.fullmatch(ident) if isinstance(ident, str) else None
                if not product:
                    yield "상품 ID 형식", name, "", ""
                    continue
                slug, number = product.groups()
                if slug in APP_HOLD or ident in dropped:
                    yield "비공개 상품 노출", name, ident, ""
                if ident in found:
                    yield "상품 ID 중복", name, ident, ""
                found.add(ident)
                if folder != "index" and (pattern.split("/")[1].split(".")[0] != slug
                                          or int(number) % count != i):
                    yield "상품 조각 배치", name, ident, ""
                if folder == "brands":
                    if not valid_url(row.get("u"), prefixes.get(slug, "")):
                        yield "상품 주소 형식", name, ident, "u"
                    parts = row.get("mat", [])
                    if not isinstance(parts, list):
                        yield "혼용률 형식", name, ident, "mat"
                    else:
                        for part_index, part in enumerate(parts):
                            if not complete_part(part):
                                yield "혼용률 부위 합계 또는 형식", name, ident, f"mat[{part_index}]"
                if folder in {"similar", "similar-axis"}:
                    lists = row.values() if isinstance(row, dict) and folder == "similar-axis" else [row]
                    for pairs in lists:
                        if not isinstance(pairs, list):
                            yield "유사 목록 형식", name, ident, ""
                            continue
                        for pair in pairs:
                            if (not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str)
                                    or not _PRODUCT.fullmatch(pair[0])):
                                yield "유사 이웃 형식", name, ident, ""
                                continue
                            neighbors.add(pair[0])
        if type(meta.get("n")) is not int or meta["n"] != total_rows:
            yield "매니페스트 건수 불일치", pattern, "", "n"
        if "bytes" in meta and (type(meta["bytes"]) is not int or meta["bytes"] != total_bytes):
            yield "매니페스트 바이트 불일치", pattern, "", "bytes"

    index, details = ids.get("index", set()), ids.get("brands", set())
    if type(catalog.get("count")) is not int or catalog["count"] != len(index):
        yield "카탈로그 상품 수 불일치", "catalog.json", "", "count"
    for ident in sorted(index - details):
        yield "목록의 상세 누락", "index", ident, ""
    for folder in ("brands", "descs", "cards", "similar", "similar-axis"):
        for ident in sorted(ids.get(folder, set()) - index):
            yield "목록에 없는 조각 상품", folder, ident, ""
    for ident in sorted(neighbors - (index & details)):
        yield "유사 이웃 목록 또는 상세 누락", "similar", ident, ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="앱 JSON 출력 폴더")
    parser.add_argument("--data", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    parser.add_argument("--excluded", type=Path, help="내보낼 때 사용한 별도의 제외 목록")
    parser.add_argument("--issues", type=Path, required=True, help="위반을 기록할 CSV 경로")
    args = parser.parse_args()
    try:
        excluded = args.excluded or args.data / "excluded_products.csv"
        dropped = dropped_ids(args.data, excluded)
    except (OSError, UnicodeError, ValueError, csv.Error):
        parser.error("제외 목록을 읽을 수 없다")
    # 내보낸 조각과 입력을 덮어쓰지 않도록 새 CSV를 만든다.
    try:
        with args.issues.open("x", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["검사", "파일", "ID", "필드"])
            count = 0
            for issue in inspect_export(args.out, dropped):
                writer.writerow(issue)
                count += 1
    except OSError:
        parser.error("위반 CSV를 만들 수 없다")
    print(f"내보내기 위반 {count}건")
    return int(count > 0)


if __name__ == "__main__":
    raise SystemExit(main())
