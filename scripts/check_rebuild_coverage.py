#!/usr/bin/env python3
"""재빌드 전후 상품 수와 실측·혼용률 기재율을 비교한다."""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import sys


APPAREL = {"Tops", "Outerwear", "Pants", "Knitwear", "Shirts", "Skirts", "Denim", "Dresses", "Suiting"}
LIMITS = (
    ("total_products", "REBUILD_MAX_PRODUCT_DROP_PCT", 0.1, "%"),
    ("size_coverage", "REBUILD_MAX_SIZE_DROP_PP", 0.5, "%p"),
    ("material_coverage", "REBUILD_MAX_MATERIAL_DROP_PP", 0.5, "%p"),
)


def read_object(path):
    with path.open(encoding="utf-8") as file:
        value = json.load(file)
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{path.name}: 비었거나 형식이 잘못됐다")
    return value


def measure(data, *, baseline=False):
    stats = read_object(data / "size_stats.json")
    # 실측 생성기가 집계하는 상품 키와 실측 JSON 전체 건수를 사용한다.
    sizes_count = len(read_object(data / "product_sizes.json"))
    products = set()
    apparel_urls = []
    with (data / "products_full.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file)
        if not {"brand_slug", "product_no", "category", "status", "source_url"} <= set(rows.fieldnames or []):
            raise ValueError("products_full.csv: 필수 열 누락")
        for row in rows:
            products.add((row["brand_slug"], row["product_no"]))
            if row["status"] == "ON_SALE" and row["category"] in APPAREL:
                apparel_urls.append(row["source_url"])
    if not products or not apparel_urls:
        raise ValueError("전체 상품 또는 판매 중 의류가 없다")

    size_coverage = sizes_count / len(products)
    stats_match = (
        stats.get("total_products") == len(products)
        and stats.get("products_with_sizes") == sizes_count
        and stats.get("coverage") == size_coverage
    )
    if not stats_match:
        if not baseline:
            raise ValueError("새 size_stats.json이 상품·실측 파일과 일치하지 않는다")
        # 주간 갱신 등은 실측을 커밋해도 통계 파일은 커밋하지 않는다.
        print("이전 size_stats.json이 오래되어 같은 커밋의 상품·실측 파일에서 다시 셌다")

    tags = read_object(data / "product_tags_full.json")
    materials = sum(bool(tags.get(url, {}).get("mat")) for url in apparel_urls)
    return dict(total_products=len(products), size_coverage=size_coverage,
                material_coverage=materials / len(apparel_urls))


def compare(before, after, *, allow_drop=False):
    failed = False
    for key, env, default, unit in LIMITS:
        try:
            limit = float(os.environ.get(env, default))
        except ValueError:
            raise ValueError(f"{env}: 0~100 사이 숫자가 필요하다") from None
        if not math.isfinite(limit) or not 0 <= limit <= 100:
            raise ValueError(f"{env}: 0~100 사이 숫자가 필요하다")
        old, new = before[key], after[key]
        if key == "total_products":
            drop = (old - new) * 100 / old
            change = f"{old:,} → {new:,}"
        else:
            drop = (old - new) * 100
            change = f"{old:.4%} → {new:.4%}"
        print(f"{key}: {change} · 하락 {drop:+.4f}{unit} · 한도 {limit:g}{unit}")
        if drop > limit and not math.isclose(drop, limit, rel_tol=0, abs_tol=1e-10):
            print(f"{key}: 한도 초과" + (" (수동 허용)" if allow_drop else ""))
            failed = failed or not allow_drop
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--data", type=Path, default=Path("data"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record-baseline", action="store_true")
    mode.add_argument("--allow-drop", action="store_true")
    args = parser.parse_args()
    try:
        if args.record_baseline:
            with args.baseline.open("x", encoding="utf-8") as file:
                json.dump(measure(args.data, baseline=True), file, ensure_ascii=False, allow_nan=False)
            return 0
        return int(compare(read_object(args.baseline), measure(args.data), allow_drop=args.allow_drop))
    except (OSError, ValueError, AttributeError, csv.Error, KeyError, TypeError, ZeroDivisionError) as error:
        print(f"재빌드 통계를 확인할 수 없다 ({type(error).__name__})", file=sys.stderr)
        # JSON 및 파일 오류는 예외 본문에 비공개 입력이 포함될 수 있다.
        if type(error) is ValueError:
            print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
