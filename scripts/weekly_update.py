"""주간 갱신 — 신상·품절·재입고·삭제만 본다. 설명·소재·태그는 처음 받은 그대로 둔다(사람 결정 2026-09-02).

왜 이것만: 상세 설명이 바뀌는 것까지 쫓을 이유가 없다. 앱이 필요한 변화는 「새로 나온 옷」「품절된 옷」
「다시 들어온 옷」「매장이 내린 옷」 네 가지다. 마지막은 옷장(예전에 산 옷 찾기)에서 오히려 자산이라
지우지 않고 delisted 표시만 한다.

어떻게:
  1. 목록 스캔 — 사이트맵 ∪ 카테고리 목록 ∪ 홈. 이번 주 목록에 있는 상품 번호 집합 L. (매장당 10~20 요청)
  2. 신상 = L − 아는 것 → 상세를 한 번 받아 행 추가(설명·사이즈·상세 이미지까지, 크롤러와 같은 파서).
  3. 사라진 것 = 판매중인데 L 에 없음 → 상세로 확인. 품절 표시면 soldout, 404 면 missing_weeks += 1,
     2주 연속이면 delisted. (cafe24 는 매장 설정에 따라 품절 상품을 목록에서 숨기므로 목록 부재 ≠ 삭제)
  4. 재입고 = 품절인 것 → 상세로 확인. 목록만으로는 품절을 못 읽는다(kirsh 목록 12쪽에 품절 표시 0건,
     2026-09-02) — 상세의 JSON-LD availability / soldout_icon 이 정본. 180~365일 품절은 매달 첫 주에만,
     1년 넘으면 목록에 다시 나타날 때만(재발매). 매주 보는 건 최근 6개월 품절뿐.
  5. 가드레일 — 목록 상품 수가 아는 판매중 수의 절반 아래면 그 매장은 이번 주 상태를 바꾸지 않는다
     (사이트 장애·스킨 변경을 대량 품절로 오판하지 않기 위해). 신상 추가는 한다.

저장: crawl/<slug>.jsonl 을 상품당 최신 한 행으로 다시 쓴다(매주 8천 행을 append 하면 파일이 주당 25MB 씩
큰다). 행에 last_seen(목록에서 마지막으로 본 날), soldout_since, missing_weeks, delisted 를 더한다.
로그: crawl/_weekly_log.jsonl 에 매장별 한 줄. GITHUB_STEP_SUMMARY 가 있으면 표로도 쓴다.

사용:
    py scripts/weekly_update.py                       # 전 브랜드
    py scripts/weekly_update.py --brands blayer pioneers --workers 2
    py scripts/weekly_update.py --brands dunst --hours 5   # 5시간 마감 — 본 데까지 저장하고 끝낸다(Actions 묶음)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crawl_cafe24 as cc  # noqa: E402

CRAWL_DIR = cc.CRAWL_DIR
LOG_PATH = CRAWL_DIR / "_weekly_log.jsonl"
GUARD_RATIO = 0.5          # 목록 수 < 아는 판매중 × 이 비율 → 상태 변경 보류
DELIST_AFTER_WEEKS = 2     # 연속 이만큼 목록에 없고 404 면 delisted
STALE_SOLDOUT_DAYS = 180   # 이보다 오래 품절이면 재입고 확인은 매달 첫 주만
DEAD_SOLDOUT_DAYS = 365    # 1년 넘은 품절은 더 안 본다 — 목록에 다시 나타날 때만(시그니처 재발매가 같은 상품 번호를 쓰는 경우)
STALE_PRICE_DAYS = 7       # 판매중인데 값을 이보다 오래 안 봤으면 상세를 다시 읽는다
PARSE_ERROR_LIMIT = 5      # 상세 파싱 예외가 이보다 많고 확인한 상세의 10%도 넘으면 한 상품 탓이 아니라 파서 고장으로 본다


def today() -> str:
    return datetime.now(cc.KST).strftime("%Y-%m-%d")


def load_rows(path: Path) -> dict[int, dict]:
    latest: dict[int, dict] = {}
    if not path.exists():
        return latest
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        latest[int(d["product_no"])] = d
    return latest


def save_rows(path: Path, rows: dict[int, dict]) -> None:
    tmp = path.with_suffix(".jsonl.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for no in sorted(rows):
            f.write(json.dumps(rows[no], ensure_ascii=False) + "\n")
    tmp.replace(path)


def fetch_one(http: cc.PoliteSession, shop: cc.Shop, no: int, url: str,
              shop_titles: set[str] | None = None) -> tuple[str, dict | None]:
    """crawl_brand 와 같은 판정 — ok / 404 / members-only / no-price / http"""
    if not shop.allowed(url):
        return "robots", None
    r = http.get(url, retries=2)
    if r is not None and r.status_code in (404, 410) and "product_no=" not in url:
        url = f"{shop.base}/product/detail.html?product_no={no}"
        r = http.get(url, retries=1)
    # 죽은 판(detail2.html)에 걸린 링크는 칸 페이지를 준다 — 보통 주소로 한 번 더 (crawl_brand 와 같은 판단)
    if (r is not None and r.status_code == 200 and cc.is_category_page(r.text)
            and not re.search(r"/product/detail\.html\?product_no=", url)):
        alt = f"{shop.base}/product/detail.html?product_no={no}"
        r2 = http.get(alt, retries=1)
        if r2 is not None and r2.status_code == 200 and not cc.is_category_page(r2.text):
            url, r = alt, r2
    if r is None:
        return "http", None
    if r.status_code in (404, 410):
        return "404", None
    if r.status_code != 200:
        return "http", None
    if len(r.text) < 2000 and "member/login" in r.text:
        return "members-only", None
    try:
        d = cc.parse_detail(r.text, url, shop, http=http)
    except Exception:
        # 상품 하나의 이상한 값(판매가 자리에 「2020.02.21」)에 파서가 죽자 예외가 update_brand 밖까지 올라가
        # nasty-fancy-club 은 그 주에 한 줄도 저장하지 못했다(2026-11-09 묶음 19). 그 상품만 건너뛴다.
        # 삼키지는 않는다 — 어느 상품 · 어느 줄인지 그대로 찍고, update_brand 가 건수를 세어 경고 딱지를
        # 달며, PARSE_ERROR_LIMIT 을 넘으면 예전처럼 매장을 예외로 끝낸다(2026-11-11).
        print(f"[{shop.slug}] 상품 {no} 상세 파싱 예외 — 이 상품만 건너뜀: {url}\n{traceback.format_exc()}", flush=True)
        return "parse-error", None
    # 이름 자리에 매장 이름만 왔고 주소가 표준판이 아니면 표준판(detail.html?product_no=)으로 한 번 더 — crawl_brand 와
    # 같은 그물. 주간 갱신엔 이게 없어서 dnsr 신상이 3주(11/9~11/23) 내리 0벌이었다: 목록이 신상을 detail2.html
    # (자바스크립트 껍데기, 이름 「DNSR」 · 값 없음)로 걸어 167벌이 전부 「값 없음」으로 버려졌다.
    if (d and cc.not_a_product(d["name"], shop_titles or frozenset()) == "매장이름뿐"
            and not re.search(r"/product/detail\.html\?product_no=", url)):
        alt = f"{shop.base}/product/detail.html?product_no={no}"
        r2 = http.get(alt, retries=1)
        if r2 is not None and r2.status_code == 200:
            try:
                d2 = cc.parse_detail(r2.text, alt, shop, http=http)
            except Exception:
                d2 = None
            if d2 and cc.not_a_product(d2["name"], shop_titles or frozenset()) != "매장이름뿐":
                url, r, d = alt, r2, d2
    if not d:
        return "no-price", None
    if not d.get("price") and not d.get("price_restricted"):
        # crawl_brand 와 같은 판정 — 값이 없다고 상품이 아닌 게 아니다. 매장은 품절 상품의
        # 값을 내려 버린다. 상품이 아닌 페이지(룩북·연예인·개인결제창)만 버리고 나머지는
        # 값 없이 품절로 담는다(2026-09-06).
        why = cc.not_a_product(d["name"], shop_titles or frozenset())
        if not why:
            cats = sorted(shop.membership.get(no, set())) or ([c] if (c := cc.cate_no_of(url)) else [])
            verdicts = [cc.is_content_category(http, shop, c) for c in cats]
            if verdicts and all(verdicts):
                why = "룩북칸"
        if not why and not (d.get("gallery") or d.get("image_url")):
            why = "사진없음"
        # 이름이 그 상품이 걸린 칸 이름과 똑같으면 페이지를 못 읽은 것이다 — crawl_brand 와 같은 판단.
        # 주간 갱신에는 이 그물이 없어서, 수집기 쪽을 막은 뒤에도 유령 137벌이 다시 들어왔다
        # (2026-09-12 run 34681341194 에서 확인).
        if not why and not d.get("size_table") and not d.get("options"):
            cats = {shop.categories.get(c, "").strip().casefold()
                    for c in (shop.membership.get(no) or set())}
            cats |= {(c := cc.cate_no_of(url)) and shop.categories.get(c, "").strip().casefold()}
            if d["name"].strip().casefold() in (cats - {"", None}):
                why = "칸 이름이 상품 이름으로 왔다(페이지 못 읽음)"
        if why:
            return "no-price", None
        d["price_missing"] = True
        d["soldout"] = True
    return "ok", d


# ─── 마감 시각(2026-11-11) ───
# 매장 파일은 그 매장을 다 본 뒤에야 한 번 쓴다(save_rows). 그래서 러너가 잡 상한(330분)에 걸려 꺼지면 그때 돌던 매장은
# 몇 시간 본 것을 통째로 잃고, 기록(_weekly_log)도 맨 끝에 쓰던 터라 끝난 매장 것까지 사라졌다 — 2026-11-09
# run 42526643058 묶음 10 · 16 에서 dunst · sinoon 이 5시간 28분을 돌고 0을 남겼다(11-02 에도 같은 두 곳이 빠져 두 주째 10-26 값이다).
# --hours 를 주면 그 시각부터는 새 상세 확인을 시작하지 않고, 본 데까지 저장 · 기록하고 끝낸다. 값 갱신은 오래 묵은
# 것부터 보므로 이번에 못 본 상품이 다음 판의 맨 앞에 선다. gallery_worn.py 의 --hours 와 같은 생각이다.
GRACE_SEC = 300            # 마감 뒤 이만큼 기다려도 안 끝난 매장(마감을 모르는 다른 틀 수집기 · 목록 스캔 중)은 두고 끝낸다
_deadline: float | None = None     # time.monotonic() 기준. None 이면 마감 없음(손으로 돌릴 때)


def set_deadline(hours: float | None) -> None:
    global _deadline
    _deadline = time.monotonic() + hours * 3600 if hours and hours > 0 else None


def time_up() -> bool:
    return _deadline is not None and time.monotonic() >= _deadline


# ─── 큰 사진 칸을 다시 묻지 않기(2026-11-11) ───
# 2026-10-26 판과 10-28 판 사이에 상세 확인 한 번이 중앙값 2.0초 → 4.3초로 늘었다(_weekly_log 의 sec ÷ checked).
# 느려진 정도는 매장의 갤러리 사진 수를 그대로 따라간다 — 판매중 평균 0 ~ 2장인 매장 34곳은 1.9 → 1.7초로 그대로인데
# 9장 넘는 29곳은 2.0 → 7.4초(상관 0.80, 사진 한 장에 0.6초). crawl_cafe24.parse_detail 이 갤러리 사진마다
# 「큰 칸(/big/)이 있나」를 매장 서버에 한 번씩 물어서다(cc._big_slot_ok — 간격 제한 밖, 사진마다 새 연결).
# dunst(평균 12.0장) · sinoon(11.6장)이 혼자서 5시간 반을 넘긴 까닭이 이것이다: 2,700벌 × (1.9 + 0.6 × 12)초 ≈ 6.8시간.
# 주간 갱신이 다시 읽는 상세는 거의 다 **이미 아는 상품**이고 사진도 그대로다. 지난 판에 그 답을 받아 저장해 둔
# 주소(갤러리의 /big/ 주소)는 다시 묻지 않는다 — 사진이 바뀌면 주소가 달라지므로 그때는 새로 묻는다.
# 묻기 시작한 뒤에 읽은 행만 믿는다(그 전 행의 /big/ 주소는 확인 없이 올린 것일 수 있다).
BIG_SLOT_SINCE = "2026-11-01"      # 이 날 뒤에 읽은 행의 /big/ 주소는 확인을 거친 것(11-02 판부터는 확실히 묻고 있었다)
_BIG_SLOT = re.compile(r"/web/product/(?:extra/)?big/")


def seed_big_slots(rows: dict[int, dict]) -> int:
    known = {u for d in rows.values() if (d.get("crawled_at") or "")[:10] >= BIG_SLOT_SINCE
             for u in (d.get("gallery") or []) if isinstance(u, str) and _BIG_SLOT.search(u)}
    with cc._BIG_LOCK:
        for u in known:
            cc._BIG_OK.setdefault(u, True)
    return len(known)


def update_brand(http: cc.PoliteSession, shop: cc.Shop, log, first_week_of_month: bool) -> dict:
    path = CRAWL_DIR / f"{shop.slug}.jsonl"
    rows = load_rows(path)
    t0 = time.time()
    rep = {"date": today(), "slug": shop.slug, "known": len(rows), "listed": 0, "new": 0, "soldout": 0,
           "restock": 0, "delisted": 0, "price_changed": 0, "checked": 0, "failed": 0, "guard": "", "ok": True,
           "reasons": {}}   # 상세 확인 결과 분포(ok/404/members-only/no-price/http) — 실패가 늘면 여기서 원인을 본다

    if time_up():      # 차례가 오기 전에 마감 — 매장에 한 번도 안 가고 파일도 그대로 둔다
        rep.update(ok=False, guard="시간 마감 — 시작 못 함", cut={"시작": len(rows)})
        log(f"[{shop.slug}] 시간 마감 — 건너뜀")
        return rep
    seed_big_slots(rows)
    left: dict[str, int] = {}      # 마감에 걸려 못 본 상세 — 단계 이름 → 남은 수

    def out_of_time(phase: str, remaining: int) -> bool:
        if not time_up():
            return False
        left[phase] = remaining
        return True

    cc.load_robots(http, shop)
    home = http.get(shop.base + "/", retries=1)
    if home is None or home.status_code != 200:
        rep.update(ok=False, guard=f"home {getattr(home, 'status_code', 'ERR')}")
        log(f"[{shop.slug}] 홈 실패 — 건너뜀")
        return rep
    final = urlparse(home.url)
    shop.base = f"{final.scheme}://{final.netloc}"
    home_soup = BeautifulSoup(home.text, "lxml")
    # 매장 이름 모음 — parse_detail 이 이름을 못 찾으면 <title> 을 줍는다(dnsr 의 안내
    # 페이지가 전부 이름 「DNSR」이었다). crawl_brand 와 같은 방식.
    shop_titles = {shop.slug.replace("-", " ").casefold(), shop.slug.casefold()}
    _og = home_soup.select_one('meta[property="og:title"]')
    for raw in ((home_soup.title.get_text(strip=True) if home_soup.title else ""),
                _og.get("content") if _og else ""):
        for piece in re.split(r"\s*[-|｜]\s*", raw or ""):
            if piece.strip():
                shop_titles.add(piece.strip().casefold())
    cc.load_categories(http, shop, home_soup, home.text)
    cc.enumerate_by_sitemap(http, shop)
    cc.crawl_category_lists(http, shop)
    listed = dict(shop.product_urls)
    rep["listed"] = len(listed)

    active = {no for no, d in rows.items() if not d.get("soldout") and not d.get("delisted")}
    soldout = {no for no, d in rows.items() if d.get("soldout") and not d.get("delisted")}
    # 삭제로 묶였어도 목록에 돌아오면 상세를 확인한다(junne 325). 재입고를 영영 놓치면 안 된다.
    soldout |= {no for no, d in rows.items() if d.get("delisted") and no in listed}
    guard = len(active) > 20 and len(listed) < GUARD_RATIO * len(active)
    if guard:
        rep["guard"] = f"목록 {len(listed)} < 판매중 {len(active)}×{GUARD_RATIO} — 상태 변경 보류"
        log(f"[{shop.slug}] 가드레일: {rep['guard']}")

    now = today()
    for no in listed:
        if no in rows:
            rows[no]["last_seen"] = now

    def apply_detail(no: int, d: dict, prev: dict | None) -> None:
        """받은 상세를 행에 반영. 설명·사이즈 등은 새 행이 갖고 있으니 그대로 쓰되, 이전 행의 카테고리 소속을 이어받는다."""
        cates = sorted(shop.membership.get(no, set())) or (prev or {}).get("category_nos", [])
        d["category_nos"] = cates
        d["category_names"] = [shop.categories.get(c, str(c)) for c in cates] if shop.membership.get(no) else (prev or {}).get("category_names", [])
        d["brand_slug"] = shop.slug
        d["crawled_at"] = datetime.now(cc.KST).strftime("%Y-%m-%dT%H:%M:%S")
        d["last_seen"] = now if no in listed else (prev or {}).get("last_seen", "")
        if prev:
            for k in ("first_seen", "soldout_since", "missing_weeks"):
                if k in prev:
                    d[k] = prev[k]
            if prev.get("price") != d.get("price"):
                rep["price_changed"] += 1
            if not prev.get("soldout") and d.get("soldout"):
                d["soldout_since"] = now; rep["soldout"] += 1
            elif prev.get("soldout") and not d.get("soldout"):
                d.pop("soldout_since", None); rep["restock"] += 1
        else:
            d["first_seen"] = now
            if d.get("soldout"):
                d["soldout_since"] = now
        # 값 물려받기와 값·재고 자국은 수집기와 같은 판단이라 한 곳(cc.carry_over)에 둔다.
        cc.carry_over(prev or {}, d, d.get("crawled_at") or now)
        d["missing_weeks"] = 0
        d.pop("delisted", None)
        rows[no] = d

    def check(no: int, url: str):
        status, d = fetch_one(http, shop, no, url, shop_titles)
        rep["reasons"][status] = rep["reasons"].get(status, 0) + 1
        if status == "parse-error":
            # 건너뛴 상품은 번호를 남긴다(주간 로그 · 경고 딱지). 드문드문이면 계속 가고, 확인한 상세의
            # 상당수가 죽으면 파서 고장이라 멈춘다 — 그 상태로 끝까지 돌면 고장이 조용히 묻힌다(2026-11-11).
            bad = rep.setdefault("parse_errors", [])
            bad.append(no)
            if len(bad) > PARSE_ERROR_LIMIT and len(bad) * 10 > sum(rep["reasons"].values()):
                raise RuntimeError(f"상세 파싱 예외 {len(bad)}건(확인 {sum(rep['reasons'].values())}건 중) — "
                                   f"파서 고장으로 보고 멈춤. 상품 {bad[:10]}")
        return status, d

    # 2. 신상
    new_ids = [no for no in listed if no not in rows]
    for i, no in enumerate(new_ids):
        if out_of_time("신상", len(new_ids) - i):
            break
        status, d = check(no, listed[no])
        rep["checked"] += 1
        if status == "ok":
            apply_detail(no, d, None); rep["new"] += 1
        elif status not in ("members-only", "no-price"):
            rep["failed"] += 1

    if not guard:
        # 3. 사라진 판매중 → 품절인지 삭제인지
        gone = sorted(active - set(listed))
        for i, no in enumerate(gone):
            if out_of_time("사라진 판매중", len(gone) - i):
                break
            prev = rows[no]
            url = prev.get("source_url", "")
            url = url if cc.product_no_of(url) else f"{shop.base}/product/detail.html?product_no={no}"
            status, d = check(no, url)
            rep["checked"] += 1
            if status == "ok":
                apply_detail(no, d, prev)
                if not d.get("soldout"):
                    # 목록에는 없는데 상세는 판매중 — 비노출 카테고리이거나 목록 스캔 누락. 건드리지 않는다
                    pass
            elif status == "404":
                prev["missing_weeks"] = int(prev.get("missing_weeks", 0)) + 1
                if prev["missing_weeks"] >= DELIST_AFTER_WEEKS:
                    prev["delisted"] = True; prev["soldout"] = True
                    prev.setdefault("soldout_since", now); rep["delisted"] += 1
            elif status in ("http",):
                rep["failed"] += 1
        # 4. 재입고 — 품절인 것 상세 확인 (오래된 품절은 매달 첫 주만)
        for i, no in enumerate(sorted(soldout)):
            if out_of_time("재입고", len(soldout) - i):      # 오래된 품절(안 볼 것)까지 든 수 — 위쪽 어림
                break
            prev = rows[no]
            since = prev.get("soldout_since") or (prev.get("crawled_at", "")[:10] or now)
            try:
                age = (date.fromisoformat(now) - date.fromisoformat(since)).days
            except ValueError:
                age = 0
            # 180일 넘은 품절이 재입고되는 일은 드물다(사람 지적 2026-09-03). 시즌 캐리오버(2월 품절 → 10월 재입고)와
            # 시그니처 재발매 정도라서: 180~365일은 매달 첫 주만, 1년 넘으면 목록에 다시 나타날 때만 본다.
            if no not in listed:
                if age > DEAD_SOLDOUT_DAYS:
                    continue
                if age > STALE_SOLDOUT_DAYS and not first_week_of_month:
                    continue
            url = prev.get("source_url", "")
            url = url if cc.product_no_of(url) else f"{shop.base}/product/detail.html?product_no={no}"
            status, d = check(no, url)
            rep["checked"] += 1
            if status == "ok":
                if not prev.get("soldout_since"):
                    prev["soldout_since"] = since
                apply_detail(no, d, prev)
            elif status == "404":
                prev["missing_weeks"] = int(prev.get("missing_weeks", 0)) + 1
                if prev["missing_weeks"] >= DELIST_AFTER_WEEKS and no not in listed:
                    prev["delisted"] = True; rep["delisted"] += 1
            elif status == "http":
                rep["failed"] += 1

        # 5. 값 갱신 — 계속 팔리고 있는 상품.
        # 여기까지 주간 갱신은 신상·품절·재입고·삭제만 봤다. 목록에 그대로 있는 상품은
        # last_seen 만 찍고 상세를 다시 읽지 않아서, 값이 첫 수집 때 그대로 굳었다 —
        # 2026-09-12 실측으로 40,880벌 가운데 21,272벌(52%)의 값이 열흘 묵어 있었다
        # (사람 지적: 「할인가는 계속 바뀌는데 우리가 업데이트를 매일 하는 게 아니잖아」).
        # 값을 본 지 오래된 것부터 다시 읽는다. 오래된 순이라 시간이 모자라도 가장 묵은 쪽이 먼저 산다.
        def _price_age(no: int) -> int:
            seen = (rows[no].get("price_seen_at") or rows[no].get("crawled_at") or "")[:10]
            try:
                return (date.fromisoformat(now) - date.fromisoformat(seen)).days
            except ValueError:
                return 9999
        stale = sorted((no for no in active & set(listed) if _price_age(no) >= STALE_PRICE_DAYS),
                       key=_price_age, reverse=True)
        rep["price_stale"] = len(stale)
        for i, no in enumerate(stale):
            if out_of_time("값 갱신", len(stale) - i):
                break
            prev = rows[no]
            url = prev.get("source_url", "")
            url = url if cc.product_no_of(url) else f"{shop.base}/product/detail.html?product_no={no}"
            status, d = check(no, url)
            rep["checked"] += 1
            if status == "ok":
                apply_detail(no, d, prev)
            elif status == "404":
                prev["missing_weeks"] = int(prev.get("missing_weeks", 0)) + 1
            elif status == "http":
                rep["failed"] += 1

    if left:
        # 본 데까지는 그대로 저장한다 — 행마다 「봤다 / 안 봤다」가 갈릴 뿐이고, 안 본 행은 지난 판 그대로다.
        rep["cut"] = left
        note = "시간 마감 — 못 봄 " + " · ".join(f"{k} {v}" for k, v in left.items())
        rep["guard"] = f"{rep['guard']} · {note}" if rep["guard"] else note
    save_rows(path, rows)
    rep["total"] = len(rows)
    rep["sec"] = round(time.time() - t0)
    if rep.get("parse_errors"):
        # 매장은 살렸지만 파서가 못 읽은 상품이 있다는 건 고쳐야 할 일이다 — 러너 요약에 보이게 딱지를 단다.
        print(f"::warning title=상세 파싱 예외::[{shop.slug}] {len(rep['parse_errors'])}건 건너뜀 — "
              f"상품 {rep['parse_errors'][:10]} (로그의 Traceback 참고)", flush=True)
    log(f"[{shop.slug}] 목록 {rep['listed']} · 신상 {rep['new']} · 품절 {rep['soldout']} · 재입고 {rep['restock']} · 삭제 {rep['delisted']} · 값 갱신 {rep.get('price_stale', 0)} · 확인 {rep['checked']} {rep['reasons']} · {rep['sec']}s{' · ' + rep['guard'] if rep['guard'] else ''}")
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--brands", nargs="*")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--delay", type=float, default=1.0)
    ap.add_argument("--no-csv", action="store_true", help="CSV 재생성 생략")
    ap.add_argument("--csv-only", action="store_true",
                    help="목록 스캔 없이 CSV 만 다시 만든다 — 스캔을 여러 러너로 나눈 뒤 합치는 자리에서 쓴다")
    ap.add_argument("--hours", type=float, default=0.0,
                    help="마감 — 이 시간이 지나면 새 상세 확인을 멈추고 본 데까지 저장 · 기록한다(0 이면 마감 없음)")
    args = ap.parse_args()
    set_deadline(args.hours)       # 시계는 스크립트를 켠 때부터 잰다

    with cc.BRANDS_CSV.open(encoding="utf-8-sig") as f:
        brands = {r["slug"]: r for r in csv.DictReader(f)}
    brand_gender = {s: cc.BRAND_GENDER.get(r.get("gender", ""), "UNISEX") for s, r in brands.items()}
    if args.csv_only:
        n, _ = cc.build_csv(brand_gender)
        print(f"CSV {n}행")
        return
    slugs = args.brands or sorted(p.stem for p in CRAWL_DIR.glob("*.jsonl") if not p.name.startswith("_"))
    # 카페24 가 아닌 매장(platforms.py)은 제 수집기가 주간 점검까지 한다 — 목록 한 번에 품절·값이
    # 다 온다. 카페24 방식으로 훑으면 목록이 0이라 가드레일에 걸려 아무것도 갱신되지 않는다.
    import platforms
    other = [s for s in slugs if s in platforms.NOT_CAFE24]
    slugs = [s for s in slugs if s not in platforms.NOT_CAFE24]
    shops = []
    for s in slugs:
        b = brands.get(s)
        if not b or not b.get("official_url"):
            print(f"[{s}] brands_seed 에 없거나 official_url 없음 — 건너뜀", file=sys.stderr)
            continue
        u = urlparse(b["official_url"].strip())
        shops.append(cc.Shop(slug=s, base=f"{u.scheme or 'https'}://{u.netloc}", brand_gender=brand_gender.get(s, "UNISEX")))

    http = cc.PoliteSession(delay=args.delay)
    lock = threading.Lock()
    first_week = datetime.now(cc.KST).day <= 7

    def log(msg):
        with lock:
            print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)

    started = time.time()
    reports = []
    crashed = []    # 예외로 죽은 매장 — 기록 · CSV 는 다 남기고 마지막에 1로 끝낸다(홈 실패 같은 바깥 사정은 보류로만)
    late = []       # 마감에 걸린 매장 — 시작 못 함 · 보다가 멈춤 · 마감 뒤에도 안 끝남(2026-11-11)

    def write_log(rep: dict) -> None:
        # 매장이 끝날 때마다 한 줄씩 바로 붙인다. 예전엔 전부 끝난 뒤에 몰아 써서, 러너가 도중에 꺼지면 끝난 매장의
        # 기록까지 없었다(2026-11-09 묶음 10 · 16 — badblood · glowny · cayl 등 26곳은 파일이 갱신됐는데 기록에는 줄이 없다).
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")

    http_s = cc.PoliteSession(delay=max(args.delay, 2.0))

    def run_other(slug: str) -> dict:
        # 다른 틀 수집기(crawl_shopify · crawl_sixshop · crawl_pages)는 마감을 모른다 — 시작 전에만 막는다.
        # 걸린 시간을 기록에 남긴다: weekly.yml 의 plan 이 다음 판 묶음을 나눌 때 이 값을 무게로 쓴다.
        row = {"date": today(), "slug": slug, "other": True}
        if time_up():
            log(f"[{slug}] 시간 마감 — 건너뜀")
            return {**row, "ok": False, "guard": "시간 마감 — 시작 못 함", "cut": {"시작": 0}}
        t0 = time.time()
        got = platforms.crawl_other(http_s, slug, log)
        got = got if isinstance(got, dict) else {}
        return {**row, **{k: got[k] for k in ("listed", "new", "soldout", "restock", "delisted", "failed", "guard") if k in got},
                "sec": round(time.time() - t0)}

    # with 를 쓰지 않는다 — 마감 뒤에도 안 끝나는 매장이 있으면 그 스레드를 기다리지 않고 끝내야 한다.
    ex = ThreadPoolExecutor(max_workers=args.workers)
    # 카페24 가 아닌 매장도 같은 풀에서 함께 돈다. 예전엔 이들을 먼저 하나씩 끝낸 뒤에야 카페24 를 시작해,
    # 2026-10-26 묶음 16 은 eenk · we11done 등에 5시간 16분을 쓰고 insilence · grove 등 6곳을 시작만 하고
    # 시간 상한에 걸렸다. 매장마다 호스트가 달라 PoliteSession 의 호스트별 간격은 그대로 지켜진다.
    futs = {ex.submit(run_other, s): ("other", s) for s in other}
    futs.update({ex.submit(update_brand, http, shop, log, first_week): ("cafe24", shop.slug) for shop in shops})
    stuck: list[str] = []
    from concurrent.futures import TimeoutError as FuturesTimeout      # 3.11 부터는 내장 TimeoutError 와 같다
    try:
        # 마감이 있으면 마감 + GRACE_SEC 까지만 기다린다. 카페24 매장은 마감 뒤 보던 상품 하나만 마치고 저장한다.
        limit = None if _deadline is None else max(0.0, _deadline - time.monotonic()) + GRACE_SEC
        for fut in as_completed(futs, timeout=limit):
            kind, slug = futs[fut]
            try:
                rep = fut.result()
            except Exception as e:
                log(f"[{slug}] 예외: {e!r}")
                crashed.append(slug)
                if kind == "other":
                    continue
                rep = {"date": today(), "slug": slug, "ok": False, "guard": repr(e)}
            if rep.get("cut"):
                late.append(slug)
            if kind == "cafe24":
                reports.append(rep)
            write_log(rep)
    except FuturesTimeout:
        stuck = sorted(slug for fut, (_, slug) in futs.items() if not fut.done())
        late.extend(stuck)
        log(f"마감 뒤 {GRACE_SEC}초가 지나도 안 끝난 매장 {len(stuck)}곳 — 두고 끝낸다(그 매장 파일은 지난 판 그대로): {', '.join(stuck)}")
    ex.shutdown(wait=not stuck, cancel_futures=True)

    tot = {k: sum(int(r.get(k, 0) or 0) for r in reports) for k in ("listed", "new", "soldout", "restock", "delisted", "price_changed", "price_stale", "checked", "failed")}
    guarded = [r["slug"] for r in reports if r.get("guard")]
    log(f"전부 끝 — 브랜드 {len(reports)} · 신상 {tot['new']} · 품절 {tot['soldout']} · 재입고 {tot['restock']} · 삭제 {tot['delisted']} · 가격 변동 {tot['price_changed']} · 상세 확인 {tot['checked']} · 요청 {http.requests_made} · {round(time.time() - started)}s")
    if guarded:
        log(f"보류/실패 매장: {', '.join(guarded)}")

    if not args.no_csv:
        n, info = cc.build_csv(brand_gender)
        log(f"CSV {n}행")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"## 주간 갱신 {today()}\n\n신상 **{tot['new']}** · 품절 **{tot['soldout']}** · 재입고 **{tot['restock']}** · 삭제 **{tot['delisted']}** · 가격 변동 {tot['price_changed']} · 상세 확인 {tot['checked']} · 요청 {http.requests_made}\n\n")
            f.write("| 브랜드 | 목록 | 신상 | 품절 | 재입고 | 삭제 | 비고 |\n|---|---|---|---|---|---|---|\n")
            for r in sorted(reports, key=lambda x: x["slug"]):
                f.write(f"| {r['slug']} | {r.get('listed', '')} | {r.get('new', '')} | {r.get('soldout', '')} | {r.get('restock', '')} | {r.get('delisted', '')} | {r.get('guard', '')} |\n")
    if late:
        # 마감은 실패가 아니다(본 데까지 저장했다) — 0 으로 끝내되 눈에 띄게 남긴다. 되풀이되면 묶음 나누기를 손본다.
        print(f"::warning title=수집 시간 마감::{args.hours:g}시간 마감에 걸린 매장 {len(late)}곳"
              f"(못 본 것은 다음 판으로): {', '.join(sorted(late))}", flush=True)
    if crashed:
        print(f"::error title=수집::예외로 죽은 매장 {len(crashed)}곳: {', '.join(sorted(crashed))}", flush=True)
    if stuck:
        # 아직 도는 스레드가 있으면 인터프리터가 끝에서 그것을 기다린다 — 기다리지 않고 바로 나간다.
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(1 if crashed else 0)
    if crashed:
        sys.exit(1)


if __name__ == "__main__":
    main()
