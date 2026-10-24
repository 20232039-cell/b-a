"""재생성 끝에 남아 있는 입력·출력 파일의 지문을 기록한다."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile

SCRIPTS = Path(__file__).resolve().parent
MANIFEST = "run_manifest.json"
INPUTS = (
    "brands_seed.csv", "coat_attrs.json", "color_fix.csv", "dead_products.csv",
    "excluded_products.csv", "gender_fix.csv", "manual_colors.csv", "manual_items.csv",
    "manual_mat.csv", "manual_sizes.csv", "manual_style_groups.csv", "manual_tags.csv",
    "mood/brand_graph.json", "mood_genre_labels.json", "no_size_confirmed.csv",
    "pattern_fix.csv", "photo_attrs.json", "rep_image_fix.json", "size_labels.json",
    "size_unavailable.csv", "size_wrong.csv", "vocab_aliases.json",
    "llm/denim.jsonl", "llm/feel.jsonl", "llm/mat.jsonl", "llm/qa.jsonl",
    "llm/qa_apply.json", "llm/shape.jsonl", "llm/size.jsonl", "llm/size2.jsonl",
)
CRAWL_DIRS = ("crawl", "crawl/ocr", "crawl/browser", "crawl/sizeguide", "crawl/pagesize",
              "crawl/detail", "crawl/cremafit", "crawl/ocr_paddle")
# 앞 단계가 이전 판을 읽고 같은 이름에 덮어쓰기도 한다.
UNOBSERVED = ("product_sizes.json", "product_tags_full.json", "denim_wash_photo.json")
STYLE_INPUTS = ("brands_seed.csv", "products_full.csv", "product_tags_full.json", "product_sizes.json",
                "fold_members.json", "manual_style_groups.csv")
OUTPUTS = {
    "products_full.csv": None, "product_tags_full.json": None, "product_sizes.json": None,
    "photo_pred.json": None, "photo_fill_metrics.json": None, "size_stats.json": None,
    "denim_wash_photo.json": "items", "similar_items.json": "items", "similar_axes.json": "items",
    "brand_similar.json": "brands", "styles.csv": None, "styles_stats.json": "by_brand",
    "gender_basis.json": None, "manual_items_spread.csv": None, "manual_items_conflicts.csv": None,
    "fold_members.json": None, "size_manual_url_review.csv": None,
}
# 이 세 파일만 실행 시각이 바뀐다. 그 값만 고정해서 지문을 잰다.
CLOCK_FILES = {"photo_fill_metrics.json", "size_stats.json", "styles_stats.json"}
CLOCK = re.compile(rb'("generated_at"\s*:\s*")[^"\r\n]*(")')
SPACE = re.compile(r"[ \t\r\n]*")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)?\Z")
BRAND = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*\Z")
CHUNK = 1024 * 1024
MAX_JSON_VALUE = 8 * CHUNK
CRAWL_ZONE = timezone(timedelta(hours=9))


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(path, *, clock=False, binary=False):
    digest = hashlib.sha256()
    size = lines = 0
    last = b""
    with path.open("rb") as f:
        if clock:
            # 집계 파일은 작고, 입력 청크 경계에 시각 문자열이 걸리지 않는다.
            raw = f.read()
            digest.update(CLOCK.sub(rb'\g<1>\g<2>', raw, count=1))
            size, lines, last = len(raw), raw.count(b"\n"), raw[-1:]
        else:
            for chunk in iter(lambda: f.read(CHUNK), b""):
                digest.update(chunk)
                size += len(chunk)
                if not binary:
                    lines += chunk.count(b"\n")
                    last = chunk[-1:]
    result = {"size": size, "lines": None if binary else lines + int(bool(last) and last != b"\n"),
              "sha256": digest.hexdigest()}
    if clock:
        result["hash_mode"] = "without_generated_at"
    return result


def csv_records(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


class JsonObject:
    """큰 한 줄 JSON도 객체의 값 하나씩 읽는다."""

    def __init__(self, stream):
        self.stream = stream
        self.buffer = ""
        self.pos = 0
        self.decode = json.JSONDecoder().raw_decode

    def fill(self):
        part = self.stream.read(CHUNK)
        if not part:
            return False
        self.buffer = self.buffer[self.pos:] + part
        if len(self.buffer) > MAX_JSON_VALUE:
            raise ValueError("JSON value size")
        self.pos = 0
        return True

    def peek(self):
        while True:
            self.pos = SPACE.match(self.buffer, self.pos).end()
            if self.pos < len(self.buffer):
                return self.buffer[self.pos]
            if not self.fill():
                return ""

    def take(self, expected):
        if self.peek() != expected:
            raise ValueError("JSON syntax")
        self.pos += 1

    def value(self):
        self.peek()
        while True:
            try:
                value, end = self.decode(self.buffer, self.pos)
            except json.JSONDecodeError:
                if self.fill():
                    continue
                raise
            # 청크 끝에서 잘린 값을 완전한 값으로 오인하지 않는다.
            tail = self.buffer[end:end + 1]
            if (not tail or (tail in ".eE" and type(value) in (int, float))) and self.fill():
                continue
            self.pos = end
            return value

    def keys(self):
        self.take("{")
        if self.peek() != "}":
            while True:
                key = self.value()
                if not isinstance(key, str):
                    raise ValueError("JSON key")
                self.take(":")
                yield key
                if self.peek() != ",":
                    break
                self.take(",")
        self.take("}")


def json_records(path, section):
    with path.open(encoding="utf-8") as f:
        parser = JsonObject(f)
        for key in parser.keys():
            if key == section:
                for record in parser.keys():
                    yield True, record, parser.value()
            else:
                yield section is None, key, parser.value()
        if parser.peek():
            raise ValueError("JSON trailing data")


def output_rows(path, name):
    if name.endswith(".csv"):
        return sum(1 for _ in csv_records(path))
    return sum(
        key != "generated_at" or name not in CLOCK_FILES
        for row, key, _ in json_records(path, OUTPUTS[name]) if row
    )


def brand_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames or []
        column = next((k for k in ("브랜드", "brand_slug", "slug") if k in fields), None)
        if not column:
            return {}
        hashes = {}
        for row in reader:
            brand = (row.get(column) or "").strip()
            brand = brand if BRAND.fullmatch(brand) else ""
            hashes.setdefault(brand, hashlib.sha256()).update((packed(row) + "\n").encode())
    return {"columns_sha256": hashlib.sha256(packed(fields).encode()).hexdigest(),
            "by_brand": {brand: digest.hexdigest() for brand, digest in hashes.items()}}


def count_records(path, *, timestamps):
    count = invalid = 0
    latest = latest_order = None
    with path.open("rb") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("JSON record")
            except (ValueError, UnicodeError):
                invalid += 1
                continue
            count += 1
            stamp = row.get("crawled_at") if timestamps else None
            if isinstance(stamp, str) and TIMESTAMP.fullmatch(stamp):
                try:
                    parsed = datetime.fromisoformat(stamp)
                except ValueError:
                    continue
                # 기존 크롤의 시간대 없는 시각은 한국 시각이다.
                if parsed.tzinfo is None:
                    order = parsed.replace(tzinfo=CRAWL_ZONE).timestamp()
                else:
                    order = parsed.timestamp()
                if latest_order is None or (order, stamp) > (latest_order, latest):
                    latest, latest_order = stamp, order
    return count, latest, invalid


def write_manifest(data, *, styles=None, styles_stats=None, scripts=SCRIPTS):
    """단계가 끝난 뒤 볼 수 있는 파일만 기록하고, 실패한 파일의 이름만 남긴다."""
    data = Path(data)
    output_dir = Path(styles).parent if styles is not None else data
    manifest = {"version": 1, "input_mode": "end_of_run_inventory",
                "unobserved_previous_inputs": UNOBSERVED, "inputs": {}, "outputs": {},
                "style_inputs": [], "scripts": {}, "brands": {}, "errors": []}
    temp = None
    try:
        files = {name: None for name in INPUTS}
        if not all((data / name).is_file() for name in ("llm/qa.jsonl", "llm/qa_apply.json")):
            files.pop("llm/qa.jsonl")
            files.pop("llm/qa_apply.json")
        for folder in CRAWL_DIRS:
            for path in (data / folder).glob("*.jsonl"):
                if BRAND.fullmatch(path.stem):
                    files[path.relative_to(data).as_posix()] = path.stem
        for pattern in ("dead/*.csv", "emb/*/part_*.npz"):
            for path in data.glob(pattern):
                files[path.relative_to(data).as_posix()] = None

        for name, brand in sorted(files.items()):
            path = data / name
            try:
                if not path.is_file():
                    continue
                result = fingerprint(path, binary=path.suffix == ".npz")
                manifest["inputs"][name] = result
                if brand:
                    result["brand"] = brand
                    info = manifest["brands"].setdefault(
                        brand, {"crawl_records": 0, "latest_record_timestamp": None, "ocr_rows": 0})
                    if path.parent in (data / "crawl", data / "crawl/ocr"):
                        crawl = path.parent == data / "crawl"
                        count, latest, invalid = count_records(path, timestamps=crawl)
                        info["crawl_records" if crawl else "ocr_rows"] = count
                        if crawl:
                            info["latest_record_timestamp"] = latest
                        if invalid:
                            result["invalid_records"] = invalid
                elif name.endswith(".csv"):
                    result.update(brand_csv(path))
            except Exception:
                manifest["errors"].append("input:" + name)

        overrides = {"styles.csv": styles, "styles_stats.json": styles_stats}
        for name in OUTPUTS:
            path = Path(overrides[name]) if overrides.get(name) is not None else data / name
            try:
                if path.is_file():
                    result = fingerprint(path, clock=name in CLOCK_FILES)
                    result["rows"] = None
                    manifest["outputs"][name] = result
                    result["rows"] = output_rows(path, name)
            except Exception:
                manifest["errors"].append("output:" + name)

        manifest["style_inputs"] = [name for name in STYLE_INPUTS
                                    if name in manifest["inputs"] or name in manifest["outputs"]]
        for path in sorted(scripts.rglob("*.py")):
            name = "scripts/" + path.relative_to(scripts).as_posix()
            try:
                manifest["scripts"][name] = fingerprint(path)["sha256"]
            except Exception:
                manifest["errors"].append(name)
    except Exception:
        manifest["errors"].append("inventory")
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output_dir, delete=False) as f:
            temp = Path(f.name)
            f.write(packed(manifest) + "\n")
        os.replace(temp, output_dir / MANIFEST)
    except Exception:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        print("재생성 기록을 저장할 수 없어요.")
