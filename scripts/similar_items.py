"""상품마다 비슷한 옷 40벌 — v3 (2026-10-05 확정 설정).

왜: 앱 상세의 「비슷한 옷」 레일. 지금 앱은 「같은 품목 · 가격 가까운 순」인데 사람 평가(4차, 처음 보는 기준 옷 20개 · 339쌍)에서
그 방식은 57%, 이 설정은 63%였다(둘 중 하나 고르기에서 사람과 같은 쪽을 고르는 비율). 같은 옷의 다른 색이 열 벌 안에 남는 비율 92%.
설계와 평가 기록은 노션 「유사도·추천 설계」 2절 · 6절. 실험 스크립트(scratchpad similar_v2.py)를 CI 용으로 옮긴 것이다.

어떻게:
  후보 풀  = 큰 품목(item_hier.HIER) 안. 같은 브랜드 · 같은 옷 다른 색 · 성별 안 맞는 것 · 명시된 전체/하프집업 충돌은 뺀다.
  닮음     = (1−PHOTO_W)·T + PHOTO_W·V + FINE_BONUS·[세부 품목 같음] − PEN_W·Σ[기장 · 넥라인 · 소매 태그가 둘 다 있는데 묶음이 안 겹침]
             − LOOK_PEN_W·[기준 옷의 겉보기 소재(가죽 · 스웨이드 · 퍼 · 데님 …)가 후보 소재와 안 겹침]
      T    = 축별 코사인의 가중 평균(양쪽 다 관측된 축만, 묶음 안 IDF) + 관측이 적으면 묶음 평균 μ 로 수축  T=(Σw·sim+.2μ)/(Σw+.2)
             색은 같으면 1 · 같은 계열 .6 · 다르면 0. 소재는 혼용률 비율 벡터(없으면 소재 태그).
      V    = 사진 임베딩(data/emb/siglip_crop 이 90% 이상 덮으면 그것, 아니면 data/emb/siglip · Marqo-FashionSigLIP) 코사인을 묶음 안 무작위 쌍 분포의 백분위로 바꾼 값. 사진 없는 후보는 T 그대로.
  점수 S   = (.95−BRAND_W)·닮음 + BRAND_W·B + PRICE_W·P   (B: 브랜드끼리 비슷함 백분위, P=exp(−|log 가격비|))
  후보     = 묶음 안 닮음 상위 150 ∪ 브랜드 이웃 상위 20곳 × 각 상위 5 → S 상위 40 저장(브랜드당 3 · 같은 옷 다른 색 1)
  브랜드 B = data/mood/brand_graph.json 의 장르 비율(사람 칩 · 없으면 예측) 코사인 0.5 + 브랜드 태그 벡터(IDF, 부자재 · 기능 · 넥라인 뺌) 코사인 0.5,
             둘 다 표준화(z) 뒤 더해 전체 쌍 백분위로. 지도에 없는 브랜드끼리는 0.4.
  축 비중  = 본 목록은 2026-12-04 사진 채점 정답지로 다시 맞춘 값(설정값 머리말). 기준별 목록(모양)은 3차 정답 988개로 배운 값 그대로다
             — 992쌍(3차+4차)으로 다시 배우면 교차검증이 더 나빠서(59% < 70%) 그때는 그대로 뒀다.

결과: data/similar_items.json — {"version", "config", "index": [상품 id…], "items": {상품 id: [index 번호, 점수×1000, index 번호, 점수×1000, …]}}
      (한 줄에 이웃 ≤40 을 번호 · 점수 번갈아 평평하게 — 겹괄호와 소수점을 빼 70MB → 35MB 쯤)
      상품 id 는 앱 · 창고가 쓰는 "<brand_slug>-<product_no>" (앱 세션 2026-10-05: 주소보다 안정적이고 앱이 이미 이 id 로 움직인다).
      행 번호 대신 index 를 두는 까닭: 카탈로그가 바뀌면 행 번호가 어긋난다(2026-10-05 한 번 당함).
      84,141벌 기준 10분 · 3GB (4코어). 앱용 조각(브랜드별 similar/<slug>.json)은 export_app_data.py 가 이 파일에서 만든다.

  python scripts/similar_items.py                 # 전부
  python scripts/similar_items.py --limit 3       # 큰 묶음 3개만(연기 시험)
  python scripts/similar_items.py --pool urls.txt # 기준 · 후보를 이 주소들로만(앱 상품 집합 시험용)
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import re
import time
from pathlib import Path

import numpy as np
from scipy import sparse

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
import sys as _sys  # noqa: E402
_sys.path.insert(0, str(HERE))
import photo_attrs  # noqa: E402  무늬 판정(사진 · 이름 · 태그) — export 의 pt 와 같은 함수
OUT = DATA / "similar_items.json"

# ── 설정값(바꾸면 version 도 바뀐다) ──────────────────────────────────────────
# 2026-12-04 본 목록(「비슷한 옷」 전체 탭) 비중을 다시 맞췄다 — 브랜드 .20 → .05 · 가격 .05 → 0 · 세부 품목 가산 .10 → .30 ·
# 어긋남 감점 .10 → 0 · 겉보기 소재 감점 .05 → .01 · 축 비중(AXW) 새 값. 근거 둘:
#   ① 사진 채점 정답지(기준 옷 3,000벌 × 후보 12벌, 0~3점, data/llm/sim_judge) — 학습에 안 쓴 884벌에서 NDCG@6 0.749 → 0.803,
#      1위가 「비슷」 이상 86.2 → 92.4%, 1위가 「매우 비슷」 18.4 → 25.8%.
#   ② 사람 블라인드 3 · 4 · 5차(data/eval/similarity_blind, 지금 카탈로그에 남은 63문항 · 593쌍) 쌍 정확도 75.5 → 78.9%
#      (문항 단위 95% 구간 −0.5 ~ +7.5%p — 방향은 같고 유의하지는 않다). 이 값은 ①로만 맞췄고 ②에는 맞추지 않았다.
#   사진만(태그 0)은 ①에서는 가장 높았지만(0.828) ②에서는 74.7%로 지금보다 낮아서 쓰지 않는다.
# 기준별 목록(색·무늬 · 모양 · 소재 탭)은 재지 않았으므로 예전 값(AX_*)을 그대로 쓴다.
PHOTO_W = 0.8          # 2026-10-16
FINE_BONUS = 0.30      # 세부 품목 같음 (2026-12-04, 전 .10)
PEN_W = 0.0            # 기장 · 넥라인 · 소매 묶음 어긋남(축마다) (2026-12-04, 전 .10)
AX_FINE_BONUS = 0.10   # 기준별 목록(모양)용 — 예전 값 그대로
AX_PEN_W = 0.10
# 코트 기장(2026-12-05) — 기준 옷이 코트일 때 하프 · 롱 계열이 다른 후보는 본 목록에서 크게 감점한다(대표님: 「기장 다른 건 0점」 — 하프와 롱은 다른 옷).
# 계열은 사이즈표 총장으로 가른다: 95cm 미만 = 하프 · 숏, 이상 = 롱(판매중 코트 총장이 74~81cm 와 109~122cm 두 무리로 몰려 있다). 경계 바로 옆
# (94 ↔ 96cm)을 가르지 않도록 차이가 10cm 이상일 때만 건다. 기장 태그는 검수 쌍에서 양쪽 다 있는 게 370쌍 중 1쌍뿐이라 쓸 수 없었고,
# 사이즈표 총장은 판매중 코트의 96%에 있다.
# 대표님 코트 검수(data/eval/coat_review, 31벌 · 370쌍, 후보 12벌 안 재정렬): 계열이 다른 62쌍은 평균 0.3점 · 0점 82%.
# 처음에는 「총장 15cm 이상 차이」로 걸었으나(롱끼리 113 ↔ 130cm 도 걸림) 대표님 지적으로 계열 기준으로 바꿨다 — 같은 계열 안 15~30cm 차이
# 29쌍의 0점 17쌍은 기장보다 깃 · 여밈이 달라서였고, 아래 디테일 점수를 넣으면 계열 기준이 가장 높았다(NDCG@6 계열 0.818 · 15cm 0.806 · 30cm 0.800).
# 완전히 빼지 않고 감점인 까닭: 사이즈표가 틀리거나 잰 자리가 다른 경우가 있다. 코트 말고는 재지 않았으므로 코트에만 건다.
# 총장이 한쪽이라도 없으면 건드리지 않는다.
LEN_TYPES = ("코트", "더블코트", "싱글코트", "더플코트", "맥코트", "피코트", "발마칸", "트렌치", "로브코트")
LEN_SPLIT_CM = 95.0
LEN_GAP_CM = 10.0
LEN_PEN_W = 0.5
# 퍼자켓(2026-12-06 세운 품목)은 퍼 코트 · 퍼 자켓 · 퍼 점퍼가 한 품목이라 기장이 60cm 대 크롭부터 110cm 대 롱까지 섞인다. 코트 규칙(하프/롱 계열)이
# 안 걸리는 자리라, 품목만 옮겼더니 긴 퍼 코트의 이웃이 대표님이 2~3점 준 퍼 코트들에서 크롭 퍼 자켓으로 바뀌었다. 사이즈표 총장 차이만큼 깎는다
# (FUR_LEN_SCALE_CM 이상 벌어지면 FUR_LEN_W 전부). 총장을 모르는 후보는 아는 후보들의 평균만큼 — 모른다고 올리지도 내리지도 않는다.
FUR_TYPE = "퍼자켓"
FUR_LEN_W = 0.3
FUR_LEN_SCALE_CM = 30.0
# 코트 디테일(2026-12-05) — 기준 옷이 코트일 때 깃 · 여밈 · 코트 여부 · 어깨 · 벨트가 같은 후보를 올린다(data/coat_attrs.json).
# 값은 상품명 · 설명 글이 먼저, 없으면 사진 판독 두 벌이 같은 답을 낸 것만(data/llm/coat_detail/full), 그래도 없으면 모름(그 항목은 빼고 잰다).
# 대표님 코트 검수 370쌍(후보 12벌 안 재정렬, 기준 옷 하나씩 빼고 비중을 고른 값 · 기장을 15cm 차이로 걸던 때): 기장 감점만 NDCG@6 0.725 →
# 디테일까지 0.789 (+0.064, 기준 옷 단위 95% 구간 +0.003~+0.128), 1위가 2점 이상 77 → 84%, 상위 3벌에 0점 35 → 23%.
# 기장 15cm 이내 쌍에서 같을 때 / 다를 때 대표님 평균: 깃 2.05 / 0.87 · 여밈 2.07 / 1.32 · 어깨 1.77 / 1.23 · 벨트 1.71 / 1.00 · 코트 여부 1.67 / 0.75.
# 겉감 질감(1.63 / 1.57)과 어깨 패드는 차이가 없어 넣지 않았다 — 질감은 사진 닮음이 이미 잡는 것으로 보인다.
COAT_DETAIL_W = 0.3
COAT_AXW = {"lapel": .35, "closure": .25, "shoulder": .10, "belt": .10}
# 12-06 대표님이 전후 예시를 보고 짚은 세 가지를 고쳤다.
#  ① 코트 여부를 「닮음 항목」으로 넣었더니, 사진 판독이 기준 옷(카코트)을 자켓으로 잘못 읽은 경우 블레이저가 올라왔다. 닮음 항목에서 빼고,
#     기준 옷이 코트일 때만 코트가 아닌 후보를 감점한다. 코트 여부는 상품명(카코트 · 하프 코트 … / sports coat · 블레이저)이 사진보다 먼저다.
#  ② 퍼 · 가죽 · 패디드(퀼팅) 코트는 같은 소재를 추천하는 것이 먼저다(「패디드는 같은 패디드」). 검수 쌍에서 특수 소재 기준 옷 5벌의 후보는
#     같은 소재 평균 2.1점 · 다른 소재 0.6점 — 어느 디테일보다 차이가 크다. 같은 특수 소재면 크게 올린다(후보 12벌 안 재정렬로 그 5벌 NDCG 0.704 → 0.838).
#  ③ 퍼 · 가죽 코트에는 기장 계열 감점을 걸지 않는다(계열이 다른 14쌍 중 29%가 2점 이상 — 울 코트는 6%).
COAT_NOT_COAT_PEN = 0.2
# 퍼와 무스탕(시어링)은 다른 옷이다 — 대표님이 퍼 코트 옆의 무스탕에 0점을 줬다. 상품명으로 갈리면 fur / shearling 로 따로 두고,
# 사진으로만 알아 둘을 못 가른 것(shearling_fur)은 어느 쪽과도 절반만 같다고 본다. 퍼 카라 · 퍼 트리밍만 달린 코트는 퍼 코트가 아니다.
COAT_MAT_SPECIAL = ("quilted", "fur", "shearling", "shearling_fur", "leather_suede")
COAT_MAT_PART = {("fur", "shearling_fur"): .5, ("shearling", "shearling_fur"): .5}
COAT_MAT_BONUS = 0.5
# 기준 옷이 특수 소재인데 후보가 「다른 소재」로 확인되면 크게 감점한다 — 같은 소재가 몇 벌뿐일 때 남는 자리를 울 코트 · 무스탕이 채우던 것을
# 대표님이 「안 비슷」으로 짚었다(퍼 코트 옆의 무스탕 · 퍼 커프스 코트). 소재를 모르는 후보(코트 밖 퍼 자켓 등)는 건드리지 않는다.
COAT_MAT_MISS_PEN = 0.5
# 같은 특수 소재가 세 벌 이상 있으면 목록을 그 옷들로만 채운다 — 퍼 코트가 네 벌뿐일 때 남는 자리에 긴 울 코트가 섰다(소재를 모르는 후보라
# 감점도 안 걸렸다). 모자라는 줄은 짧은 대로 둔다(앱은 세 벌 이상이면 「비슷한 옷」을 세운다). 세 벌이 안 되면 예전처럼 다 넣는다.
COAT_MAT_ONLY_MIN = 3
COAT_LEN_EXEMPT = ("fur", "shearling", "shearling_fur", "leather_suede")
COAT_KEYS = tuple(COAT_AXW) + ("garment", "texture")
COAT_PART = {"closure": {("single", "hidden"): .6, ("belt_only", "open"): .6, ("zip", "snap"): .6},
             "lapel": {("notched", "peaked"): .7}, "shoulder": {("raglan", "drop"): .5, ("set_in", "drop"): .3}}
PEN_AXES = ("length", "neckline", "sleeve_length")
# 겉보기 소재 어긋남 — 「모양이 품목, 소재는 태그」로 레더 자켓 품목을 없앤 뒤(2026-10-05), 가죽 겉옷의 이웃 상위 5 중 가죽 · 스웨이드는
# 65%였다(겉옷 전체 19%). 소재 축 비중(.06)이 가볍기 때문이다. 눈으로 보이는 소재(가죽 · 스웨이드 · 퍼 · 데님 · 트위드 · 코듀로이 · 벨벳 · 니트)가
# 기준 옷에 있는데 후보의 소재 태그가 그 묶음과 하나도 안 겹치면 감점한다(후보 소재가 비어 있으면 모름이라 안 뺀다).
# 3 · 4 · 5차 사람 답(기준 옷 96벌): 전체 68.7 → 69.4%(+0.7%p, 기준 옷 단위 95% 구간 +0.1~+1.3), 그런 소재가 있는 기준 옷 21벌은
# 65.1 → 68.2%(+3.1%p, +0.7~+5.9). 0.03 · 0.05 · 0.10 은 같았고 0.15 부터 줄었다(2026-10-06).
LOOK_PEN_W = 0.01      # 2026-12-04, 전 .05
LOOK_MAT = {"가죽": ("가죽", "양가죽", "소가죽", "인조가죽", "에코레더"), "스웨이드": ("스웨이드",), "퍼": ("퍼", "시어링", "무스탕"),
            "데님": ("데님",), "트위드": ("트위드",), "코듀로이": ("코듀로이",), "벨벳": ("벨벳",), "니트": ("니트",)}
BRAND_W = 0.05         # 2차에서 .35 는 −18%. 2026-12-04 .20 → .05(위 머리말)
PRICE_W = 0.0          # 2026-12-04, 전 .05
SHRINK = 0.2
AXW = {"silhouette": .005, "material": .010, "design_element": .025, "construction": .014, "length": .022, "pattern": .015,
       "finish_wash": .010, "color": .012, "neckline": .045, "sleeve_length": .023, "pants_type": .034, "hardware": .004, "function": .009}
# 합이 .23 이라 수축(SHRINK .2)과 견주면 태그의 실제 몫은 예전(합 1.0)보다 작다 — 넥라인 · 바지 종류 · 디자인 요소 · 소매 · 기장 순.
# 기준별 목록(모양)은 예전 비중으로 잰다(3차 사람 답 988개로 배운 값).
AXW_AX = {"silhouette": .15, "material": .06, "design_element": .10, "construction": .08, "length": .12, "pattern": .10,
          "finish_wash": .02, "color": .15, "neckline": .10, "sleeve_length": .06, "pants_type": .04, "hardware": .015, "function": .005}
AXES = [a for a in AXW if a != "color"]
KEEP, PER_BRAND, TOP_T, TOP_BRANDS, PER_NEIGHBOR = 40, 3, 150, 20, 5
RERANK_N = 0           # 2026-10-16 끔(사진 .8)
# 기준별 목록(앱 「비슷한 옷」 글자 줄 — 색·무늬 · 모양 · 소재, 대표님 결정 2026-10-06). 같은 큰 품목 안에서 그 기준 위주로 다시 찾는다.
# 「전체 40벌 안 재정렬」로는 그 기준으로만 아주 비슷한 옷이 이미 빠져 있을 수 있어서 따로 뽑는다(코덱스 검토).
#   cp 색·무늬 = .5·[무지끼리 · 또는 무늬(패턴 · 프린트)가 하나라도 같음] + .3·색(같음 1 · 계열 .6) + .1·워싱 · 가공 + .1·닮음
#   s  모양   = .5·사진 + .5·태그(실루엣 · 기장 · 소매 · 넥라인 · 디자인 요소 · 봉제 · 바지 종류) + 세부 품목 가산 − 기장 · 넥라인 · 소매 어긋남
#   m  소재   = .6·소재(혼용률 · 소재 태그) + .2·[겉보기 소재 같음] + .2·닮음
# 무지 = 무늬 태그가 단색 · 멜란지뿐이고 그래픽(프린트)이 없음. 작은 로고 · 자수는 무지로 본다(대표님 2026-10-06).
AX_KEEP, AX_PER_BRAND = 12, 2
SHAPE_AXES = ("silhouette", "length", "sleeve_length", "neckline", "design_element", "construction", "pants_type")
PLAIN_PAT = photo_attrs.PLAIN_PAT      # 단색 · 멜란지 · 케이블(짜임) — 무늬로 안 친다
GRAPHIC_MIN = photo_attrs.GRAPHIC_MIN
CATS = ("tops", "bottoms", "outer", "skirt", "dress")
# 전체/부분 개방이 명시된 쌍만 거른다. 알 수 없는 맨투맨·니트 등은 통과시킨다.
# 오프라인 3~5차 1,506쌍: 68.69 → 68.89%, c18 쌍 정확도 유지. evaluation/ 결과 참고.
FULL_ZIP_TYPES = ("집업", "후드집업", "니트집업")
HALF_ZIP_RE = r"하프[\s_-]*집업|half[\s_-]*zip|quarter[\s_-]*zip|쿼터[\s_-]*집업|1/4[\s_-]*zip"
# 색 계열(같은 계열 .6) — 수집기 COLOR_VOCAB 라벨을 큰 계열로
FAM = {}
for fam, names in {
    "dark": "블랙 차콜 차콜그레이 건메탈 잉크", "navy": "네이비 인디고", "blue": "코발트 블루 스카이블루 터콰이즈 라이트블루 페일블루 데님 틸",
    "white": "화이트 아이보리 크림 내추럴 오트밀 에크루 오프화이트", "grey": "그레이 그레이지 실버 스톤 멜란지그레이 라이트그레이",
    "beige": "베이지 샌드 카멜 탠 토프 라떼 카푸치노 누드", "yellow": "버터 옐로우 머스타드 레몬 골드",
    "brown": "브라운 초코 모카 카라멜 머드 브론즈 클레이 다크브라운", "red": "브릭 레드 버건디 마젠타 와인 체리",
    "pink": "로즈 핑크 코랄 살몬 라이트핑크 피치", "orange": "오렌지 텐저린 앰버", "green": "카키 올리브 그린 민트 라임 세이지 포레스트",
    "purple": "퍼플 라벤더 라일락 모브 그레이프 에그플랜트", "multi": "멀티",
}.items():
    for c in names.split():
        FAM[c] = fam


def load_hier() -> dict[str, str]:
    """item_hier.HIER → 세부 품목 → 큰 품목."""
    import sys
    sys.path.insert(0, str(HERE))
    from item_hier import HIER
    big = {}
    for _sec, cat, base, subs in HIER:
        if base:
            big[base] = cat
        for x in subs:
            big[x] = cat
    return big


def zip_kind(item_type: str, name: str) -> int:
    """0 모름 · 1 전체 집업 · 2 하프집업. 이름의 하프 표기를 넓은 품목명보다 우선한다."""
    if item_type == "하프집업" or re.search(HALF_ZIP_RE, name, re.IGNORECASE):
        return 2
    return 1 if item_type in FULL_ZIP_TYPES else 0


def family_keys(rows: list[dict], styles_path: Path) -> list[tuple[str, str, str]]:
    """같은 매장의 색상 형제를 전체 목록과 기준별 목록에서 같은 열쇠로 접는다."""
    from size_from_ocr import color_base

    products = {(r["brand_slug"], r["product_no"]) for r in rows}
    styles = {}
    if styles_path.exists():
        with styles_path.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                product = (row["brand_slug"], row["product_no"])
                if product in products and row["style_id"]:
                    styles[product] = row["style_id"]
    keys = []
    for row in rows:
        brand, number = row["brand_slug"], row["product_no"]
        if row.get("category_code") == "dress":
            # 원피스는 이름 대신 묶음표를 썼을 때 목선·소매가 다른 상품이 위로 온 사례가 있어 기존 묶음을 유지한다.
            legacy = re.sub(r"[\(\[_\-/].*$", "", row["name"]).strip().lower()
            keys.append((brand, "legacy", legacy))
            continue
        style = styles.get((brand, number))
        if style:
            # 상품 묶음표에는 색뿐 아니라 핏·혼용률·실측과 수기 검수가 들어 있어 이름보다 먼저 본다.
            keys.append((brand, "style", style))
            continue
        # 묶음표가 없거나 새 상품이 아직 없으면 앱의 색상 기준을 쓴다. 빈 이름끼리는 묶지 않는다.
        base = color_base(row["name"])
        keys.append((brand, "name", base) if base else (brand, "product", number))
    return keys


# 사진 임베딩 폴더. 옷만 잘라 낸 판(siglip_crop — embed_crops.py --all, 상자로 자른 것과 옷 아닌 픽셀을 지운 것의 평균)이
# 판매중 옷의 90% 이상을 덮으면 그걸 쓰고, 아니면 대표 사진 통째(siglip)를 쓴다. 두 판을 섞지 않는다 — 벡터 공간이 달라 코사인을 못 견준다.
# 3 · 4 · 5차 사람 답(기준 옷 96벌): 사진 항만 바꿔 끼우면 전체 68.7 → 73.0%(+4.3%p, 기준 옷 단위 95% 구간 +0.9~+7.9),
# 처음 본 4 · 5차 62.5 → 69.6%(+7.2%p, +1.0~+13.8). 상세 사진까지 평균 · 최대로 섞으면 오히려 나빴다(−2~−6%p, 2026-10-06).
EMB_DIRS = ("siglip_crop", "siglip")
CROP_MIN_COVER = 0.90


def pick_emb_dir(urls: list[str]) -> str:
    crop = DATA / "emb" / "siglip_crop"
    have = set()
    for p in sorted(crop.glob("part_*.npz")):
        have.update(m["u"] for m in json.loads(str(np.load(p, allow_pickle=False)["meta"])))
    cover = sum(1 for u in urls if u in have) / max(len(urls), 1)
    name = "siglip_crop" if cover >= CROP_MIN_COVER else "siglip"
    print(f"사진 임베딩 {name} (옷만 자른 판이 판매중 옷의 {cover:.0%})", flush=True)
    return name


def load_emb(name: str = "siglip") -> tuple[np.ndarray, dict[str, int]]:
    emb_dir = DATA / "emb" / name
    Es, urls = [], []
    for p in sorted(emb_dir.glob("part_*.npz")):
        z = np.load(p, allow_pickle=False)
        Es.append(np.asarray(z["E"], dtype=np.float32))
        urls.extend(m["u"] for m in json.loads(str(z["meta"])))
    if not Es:
        return np.zeros((0, 768), np.float32), {}
    E = np.concatenate(Es)
    E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
    return E, {u: i for i, u in enumerate(urls)}


def brand_matrix(rows: list[dict], tags: dict, brands: list[str]) -> np.ndarray:
    """브랜드끼리 비슷함 B∈[0,1] — 장르 코사인 0.5 + 태그 벡터 코사인 0.5, z 표준화 뒤 전체 쌍 백분위. 지도 밖 브랜드는 0.4."""
    gpath = DATA / "mood" / "brand_graph.json"
    graph = json.loads(gpath.read_text(encoding="utf-8")) if gpath.exists() else {"genres": [], "brands": {}}
    genres = graph.get("genres") or []
    gi = {g: i for i, g in enumerate(genres)}
    # brand_graph.json 의 genre 는 상위 3개(>0.3)만 적힌 요약이다 — 사람 칩은 mood_genre_labels.json 에 전체가 있으니 그걸 먼저 쓴다
    # (코덱스 2026-10-05: 요약본으로 만든 B 는 실험본과 평균 .053 어긋났다). 예측 장르 브랜드는 요약본대로.
    lpath = DATA / "mood_genre_labels.json"
    human = {}
    if lpath.exists():
        L = json.loads(lpath.read_text(encoding="utf-8"))
        human = {s: v["g"] for s, v in (L.get("labels") or {}).items() if v.get("g") and not v.get("unk")}
    bi = {b: i for i, b in enumerate(brands)}
    # 태그 벡터: 브랜드 안 상품 대비 태그 비율 × IDF (부자재 · 기능 · 넥라인 뺌 — 설명 습관만 닮게 해 무드를 헷갈리게 했다)
    F: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    N: collections.Counter = collections.Counter()
    for r in rows:
        t = (tags.get(r["source_url"]) or {}).get("tags") or {}
        s = r["brand_slug"]
        N[s] += 1
        for ax, vals in t.items():
            if ax in ("hardware", "function", "neckline"):
                continue
            for x in set(vals):
                F[s][ax + ":" + x] += 1
        F[s]["item:" + r["item_type"]] += 1
    keys = sorted({k for s in brands for k in F[s]})
    ki = {k: i for i, k in enumerate(keys)}
    df = collections.Counter(k for s in brands for k in F[s] if F[s][k] / max(N[s], 1) >= 0.05)
    idf = np.array([max(np.log(len(brands) / (1 + df[k])), 0.0) for k in keys])
    T = np.zeros((len(brands), len(keys)))
    for s in brands:
        for k, c in F[s].items():
            T[bi[s], ki[k]] = c / max(N[s], 1)
    T *= idf
    T /= np.linalg.norm(T, axis=1, keepdims=True) + 1e-9
    G = np.zeros((len(brands), max(len(genres), 1)))
    known = np.zeros(len(brands), bool)
    for s in brands:
        g = human.get(s) or (graph["brands"].get(s) or {}).get("genre") or {}
        for k, w in g.items():
            if k in gi:
                G[bi[s], gi[k]] = w
        known[bi[s]] = bool(g)
    G /= np.linalg.norm(G, axis=1, keepdims=True) + 1e-9
    n = len(brands)
    off = ~np.eye(n, dtype=bool)
    both = np.outer(known, known) & off

    def z(A):
        v = A[both]
        return (A - v.mean()) / (v.std() + 1e-9)

    H = 0.5 * z(G @ G.T) + 0.5 * z(T @ T.T)
    ranked = np.sort(H[both])
    B = np.searchsorted(ranked, H) / max(len(ranked), 1)
    B[~both] = 0.4
    np.fill_diagonal(B, 0.0)
    return B


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="큰 묶음 몇 개만(연기 시험)")
    ap.add_argument("--pool", help="기준 · 후보를 이 파일의 주소 또는 상품 id(한 줄 하나)로만")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args()
    if args.limit and args.out == str(OUT):
        args.out = str(OUT.with_suffix(".partial.json"))   # 연기 시험이 진짜 결과를 덮지 않게
    t0 = time.time()
    seed = {r["slug"] for r in csv.DictReader(io.StringIO((DATA / "brands_seed.csv").read_text(encoding="utf-8-sig")))}
    import sys
    sys.path.insert(0, str(HERE))
    import platforms
    seed -= set(platforms.APP_HOLD)   # 앱에 안 나가는 매장은 기준에서도 후보에서도 뺀다 — 자리 2.5%를 헛되이 차지하고 있었다(2026-10-05)
    pool = set(Path(args.pool).read_text(encoding="utf-8").split()) if args.pool else None
    rows = [r for r in csv.DictReader(io.StringIO((DATA / "products_full.csv").read_text(encoding="utf-8-sig")))
            if r["status"] == "ON_SALE" and r["category_code"] in CATS and r["brand_slug"] in seed and r["item_type"] and r["price"]
            and r.get("product_no") and (pool is None or r["source_url"] in pool or f'{r["brand_slug"]}-{r["product_no"]}' in pool)]
    tags = json.loads((DATA / "product_tags_full.json").read_text(encoding="utf-8"))
    groups_vocab = json.loads((DATA / "vocab_aliases.json").read_text(encoding="utf-8"))["_groups"]
    BIG = load_hier()
    N = len(rows)
    print(f"상품 {N:,}", flush=True)

    # 축별 특징(소재는 혼용률 비율)
    def mat_vec(u, t):
        m = (tags.get(u) or {}).get("mat") or []
        shell = next((x for x in m if not x.get("p")), m[0] if m else None)
        if shell and shell.get("v"):
            tot = sum(p for _f, p in shell["v"]) or 1
            return {("material", f): p / tot for f, p in shell["v"]}
        return {("material", v): 1.0 for v in set(t.get("material") or [])}

    feats = []
    for r in rows:
        t = (tags.get(r["source_url"]) or {}).get("tags") or {}
        f = {}
        for ax in AXES:
            if ax == "material":
                f.update(mat_vec(r["source_url"], t))
            else:
                for v in set(t.get(ax) or []):
                    f[(ax, v)] = 1.0
        feats.append(f)
    vocab: dict = {}
    for f in feats:
        for x in f:
            vocab.setdefault(x, len(vocab))
    VOC = len(vocab)
    color = [(r["representative_color"] or "").split("·")[0] for r in rows]
    cfam = [FAM.get(c, c) if c else "" for c in color]
    brand = np.array([r["brand_slug"] for r in rows])
    price = np.array([float(r["price"]) for r in rows])
    gender = np.array([r["gender_target"] for r in rows])
    famkey = family_keys(rows, DATA / "styles.csv")
    ftype = np.array([r["item_type"] for r in rows])
    # 사이즈표 총장(cm) — 사이즈 여럿이면 가운데 값. 30~170cm 밖은 잘못 읽힌 값으로 보고 버린다.
    _sz = json.loads((DATA / "product_sizes.json").read_text(encoding="utf-8")) if (DATA / "product_sizes.json").exists() else {}
    def _total_len(u):
        v = [x for x in (((_sz.get(u) or {}).get("sizes") or {}).get("총장") or []) if isinstance(x, (int, float)) and 30 < x < 170]
        return float(np.median(v)) if v else np.nan
    tlen = np.array([_total_len(r["source_url"]) for r in rows])
    del _sz
    # 코트 디테일 — 항목마다 값을 번호로(0 = 모름)
    _ca = json.loads((DATA / "coat_attrs.json").read_text(encoding="utf-8")) if (DATA / "coat_attrs.json").exists() else {}
    cvoc = {a: {} for a in COAT_KEYS}; ccode = {a: np.zeros(len(rows), np.int16) for a in COAT_KEYS}
    for k_, r in enumerate(rows):
        d_ = _ca.get(f'{r["brand_slug"]}-{r["product_no"]}')
        if d_:
            for a in COAT_KEYS:
                if d_.get(a):
                    ccode[a][k_] = cvoc[a].setdefault(d_[a], len(cvoc[a]) + 1)
    print(f"코트 디테일 있는 상품 {int((sum(ccode[a] > 0 for a in COAT_AXW) > 0).sum()):,}", flush=True)
    del _ca
    print(f"총장 있는 상품 {int((~np.isnan(tlen)).sum()):,}", flush=True)
    zipkind = np.array([zip_kind(r["item_type"], r["name"]) for r in rows])
    gmask = {}
    for ax in PEN_AXES:
        gidx = {v: k for k, (_g, vals) in enumerate(groups_vocab.get(ax, {}).items()) for v in vals}
        gmask[ax] = np.array([sum(1 << gidx[v] for v in set(((tags.get(r["source_url"]) or {}).get("tags") or {}).get(ax) or []) if v in gidx)
                              for r in rows], dtype=np.int64)
    pat_bits: dict[str, int] = {}
    # 무늬 값은 photo_attrs.pattern_keys 하나가 정한다 — export 의 pt 와 같은 잣대여야 「무늬 있음」 상품의 색·무늬 목록이
    # 무지 옷으로 차지 않는다. 이름 무늬 낱말 > 사진(옷만 자른 임베딩 · 눈으로 잰 문턱) > 본문 태그 · 그래픽 태그(2026-10-27).
    # 그래픽은 사진도 프린트가 크다고 볼 때만 — 작은 로고 프린트는 무지로(대표님 2026-10-06).
    ppath = DATA / "photo_pred.json"
    photo_pred = json.loads(ppath.read_text(encoding="utf-8")) if ppath.exists() else {}
    photo_at = photo_attrs.load()
    pat_fix = photo_attrs.load_pattern_fix()
    def patkey(r):
        t = (tags.get(r["source_url"]) or {}).get("tags") or {}
        ks = photo_attrs.pattern_keys(r["name"], t, photo=photo_at.get(r["source_url"]),
                                      graphic=(photo_pred.get(r["source_url"]) or {}).get("graphic", 0),
                                      brand=r["brand_slug"])
        ks = photo_attrs.apply_pattern_fix(f'{r["brand_slug"]}-{r["product_no"]}', ks, pat_fix)
        return sum(1 << pat_bits.setdefault(v, len(pat_bits)) for v in sorted(ks))
    pkey = np.array([patkey(r) for r in rows], dtype=np.int64)
    lk = {v: k for k, vs in enumerate(LOOK_MAT.values()) for v in vs}
    mats = [set(((tags.get(r["source_url"]) or {}).get("tags") or {}).get("material") or []) for r in rows]
    lmask = np.array([sum(1 << lk[v] for v in m if v in lk) for m in mats], dtype=np.int64)
    mobs = np.array([bool(m) for m in mats])
    brands = sorted(set(brand))
    bi = {b: i for i, b in enumerate(brands)}
    BB = brand_matrix(rows, tags, brands)
    # 브랜드마다 비슷한 브랜드 20곳(B 높은 순) — 앱 코디 카드 짝 고르기(brand-similar.json, 앱 세션 부탁 2026-10-15)
    (DATA / "brand_similar.json").write_text(json.dumps({
        "about": "브랜드 비슷함 B(0~1, 전체 쌍 백분위) — 장르 코사인 0.5 + 태그 벡터 코사인 0.5. 지도 밖 브랜드 쌍은 0.4. rebuild 마다 다시 계산",
        "brands": {b: [[brands[j], round(float(BB[i, j]), 3)] for j in np.argsort(-BB[i])[:20] if j != i]
                   for i, b in enumerate(brands)}}, ensure_ascii=False), encoding="utf-8")
    EMB_NAME = pick_emb_dir([r["source_url"] for r in rows])
    E, EI = load_emb(EMB_NAME)
    print(f"브랜드 {len(brands)} · 사진 {len(EI):,}장 · 특징 {VOC:,} ({time.time() - t0:.0f}s)", flush=True)

    groups: dict[str, list[int]] = collections.defaultdict(list)
    for i, r in enumerate(rows):
        groups[BIG.get(r["item_type"], r["item_type"])].append(i)
    rng = np.random.default_rng(0)
    out: dict[str, list] = {}
    axes_out: dict[str, dict] = {}
    done_groups = 0
    for gname, idx_list in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if args.limit and done_groups >= args.limit:
            break
        idx = np.array(idx_list)
        n = len(idx)
        if n < 3:
            continue
        done_groups += 1
        # 축별 행렬(묶음 안 IDF) + 관측 마스크
        Ms, obs = {}, {}
        for ax in AXES:
            ri, ci, va = [], [], []
            has = np.zeros(n, bool)
            for k, i in enumerate(idx):
                items = [(x, w) for x, w in feats[i].items() if x[0] == ax]
                if items:
                    has[k] = True
                for x, w in items:
                    ri.append(k); ci.append(vocab[x]); va.append(w)
            Na = has.sum()
            if Na < 2:
                continue
            M = sparse.csr_matrix((va, (ri, ci)), shape=(n, VOC))
            dfv = np.asarray((M > 0).sum(0)).ravel()
            idf = np.minimum(3, 1 + np.log((Na + 1) / (dfv + 1)))
            M = M @ sparse.diags(idf)
            nrm = np.sqrt(M.multiply(M).sum(1)).A1 + 1e-9
            Ms[ax] = (sparse.diags(1 / nrm) @ M).tocsr(); obs[ax] = has
        col = np.array([color[i] for i in idx]); fam = np.array([cfam[i] for i in idx]); cobs = col != ""
        vi = np.array([EI.get(rows[i]["source_url"], -1) for i in idx]); vobs = vi >= 0
        Ev = np.zeros((n, E.shape[1] if E.size else 768), np.float32)
        if vobs.any():
            Ev[vobs] = E[vi[vobs]]
        ok_i = np.where(vobs)[0]
        if len(ok_i) >= 20:
            a_ = rng.choice(ok_i, min(4000, len(ok_i) * 4)); b_ = rng.choice(ok_i, len(a_))
            vs = np.sort(np.einsum("ij,ij->i", Ev[a_], Ev[b_]))
        else:
            vs = np.array([0.0, 1.0])
        bidx = np.array([bi[b] for b in brand[idx]]); pr = price[idx]; gd = gender[idx]; ft = ftype[idx]
        fk = [famkey[i] for i in idx]
        zk = zipkind[idx]
        gm = {ax: gmask[ax][idx] for ax in PEN_AXES}
        lm = lmask[idx]; mo = mobs[idx]
        tl = tlen[idx]
        cc = {a: ccode[a][idx] for a in COAT_KEYS}
        pk = pkey[idx]; plain = pk == 0
        shape_obs = np.zeros(n, bool)
        for ax in SHAPE_AXES:
            if ax in obs:
                shape_obs |= obs[ax]
        mat_obs = obs.get("material", np.zeros(n, bool))

        def Tblock(s, e, extra=False):
            num = np.zeros((e - s, n)); den = np.zeros((e - s, n))
            X = {k: np.zeros((e - s, n), np.float32) for k in ("ns", "ds", "nm", "dm", "fs")} if extra else None
            for ax, M in Ms.items():
                w = AXW[ax]; o = obs[ax]
                if not o[s:e].any():
                    continue
                sim = (M[s:e] @ M.T).toarray()
                both = np.outer(o[s:e], o)
                num += w * sim * both; den += w * both
                if extra:
                    if ax in SHAPE_AXES:
                        X["ns"] += AXW_AX[ax] * sim * both; X["ds"] += AXW_AX[ax] * both
                    elif ax == "material":
                        X["nm"] += sim * both; X["dm"] += both
                    elif ax == "finish_wash":
                        X["fs"] += sim * both
            # 색은 본 점수에도 넣는다 — 10-06 기준별 목록을 붙이며 extra 경로가 색 전에 돌아가 본 점수에서 색이
            # 빠졌다(μ 에만 남음). 되살리면 사진 판정 1,000칸 쌍 정확도 63.5→70.4%, 사람 1,062쌍 72.55→72.36%(2쌍).
            w = AXW["color"]
            both = np.outer(cobs[s:e], cobs)
            csim = np.where(col[s:e, None] == col[None, :], 1.0, np.where(fam[s:e, None] == fam[None, :], 0.6, 0.0)) * both
            num += w * csim; den += w * both
            if extra:
                return num, den, X
            return num, den

        # μ: 묶음 안 무작위 쌍의 평균(수축 목표)
        smp = rng.choice(n, min(n, 300), replace=False)
        mu_num = mu_den = 0.0
        for s in smp[:60]:
            a, b = Tblock(s, s + 1); m = b[0] > 0
            if m.any():
                mu_num += float((a[0][m] / b[0][m]).mean()); mu_den += 1
        mu = mu_num / max(mu_den, 1)
        for s in range(0, n, 600):
            e = min(n, s + 600)
            num, den, X = Tblock(s, e, extra=True)
            Tm = (num + SHRINK * mu) / (den + SHRINK)
            Ts = (X["ns"] + SHRINK * mu) / (X["ds"] + SHRINK)
            for r_ in range(e - s):
                i = s + r_
                row = Tm[r_].copy()
                if PHOTO_W > 0 and vobs[i]:
                    vrow = np.searchsorted(vs, Ev @ Ev[i]) / len(vs)
                    vrow[~vobs] = row[~vobs]           # 사진 없는 후보는 태그 점수 그대로
                    row = (1 - PHOTO_W) * row + PHOTO_W * vrow
                row = row + FINE_BONUS * (ft == ft[i])
                for ax, m in gm.items():
                    if m[i]:
                        row = row - PEN_W * (((m & m[i]) == 0) & (m > 0))
                if lm[i]:
                    row = row - LOOK_PEN_W * (((lm & lm[i]) == 0) & mo)
                mat_same = None
                if ft[i] in LEN_TYPES and not np.isnan(tl[i]):
                    tlj = np.nan_to_num(tl, nan=tl[i])
                    lgate = ((tlj >= LEN_SPLIT_CM) != (tl[i] >= LEN_SPLIT_CM)) & (np.abs(tlj - tl[i]) >= LEN_GAP_CM)
                    if cc["texture"][i] in [cvoc["texture"].get(x_, -1) for x_ in COAT_LEN_EXEMPT]:
                        lgate = lgate & (cc["texture"] != cc["texture"][i])      # 퍼 · 가죽끼리는 기장을 가르지 않는다. 다른 소재 후보에게는 그대로 건다
                    row = row - LEN_PEN_W * lgate
                if ft[i] == FUR_TYPE and not np.isnan(tl[i]):
                    fur_k = (ft == FUR_TYPE) & ~np.isnan(tl)
                    fur_p = np.minimum(np.abs(np.nan_to_num(tl, nan=tl[i]) - tl[i]) / FUR_LEN_SCALE_CM, 1.0)
                    fur_p[~fur_k] = fur_p[fur_k].mean() if fur_k.any() else 0.0
                    row = row - FUR_LEN_W * fur_p
                if ft[i] in LEN_TYPES and COAT_DETAIL_W > 0:
                    dnum = np.zeros(n); dden = np.zeros(n)
                    for a, w in COAT_AXW.items():
                        xi = cc[a][i]
                        if xi == 0:
                            continue
                        kn = cc[a] > 0
                        sv = (cc[a] == xi).astype(np.float64)
                        for (v1, v2), pv in COAT_PART.get(a, {}).items():
                            c1, c2 = cvoc[a].get(v1, -1), cvoc[a].get(v2, -1)
                            if xi == c1: sv[cc[a] == c2] = pv
                            elif xi == c2: sv[cc[a] == c1] = pv
                        dnum += w * sv * kn; dden += w * kn
                    kd = dden > 0
                    if kd.any():
                        dv = np.where(kd, dnum / np.where(kd, dden, 1), 0.0)
                        dv[~kd] = dv[kd].mean()          # 디테일을 모르는 후보는 아는 후보들의 평균으로 — 모른다고 올리지도 내리지도 않는다
                        row = row + COAT_DETAIL_W * dv
                if ft[i] in LEN_TYPES:
                    if cc["garment"][i] == cvoc["garment"].get("coat", -1):
                        row = row - COAT_NOT_COAT_PEN * ((cc["garment"] > 0) & (cc["garment"] != cc["garment"][i]))
                    if cc["texture"][i] in [cvoc["texture"].get(x_, -1) for x_ in COAT_MAT_SPECIAL]:
                        mv = (cc["texture"] == cc["texture"][i]).astype(np.float64)
                        for (v1, v2), pv in COAT_MAT_PART.items():
                            c1, c2 = cvoc["texture"].get(v1, -1), cvoc["texture"].get(v2, -1)
                            if cc["texture"][i] == c1: mv[cc["texture"] == c2] = pv
                            elif cc["texture"][i] == c2: mv[cc["texture"] == c1] = pv
                        row = row + COAT_MAT_BONUS * mv - COAT_MAT_MISS_PEN * ((cc["texture"] > 0) & (mv == 0))
                        mat_same = mv > 0
                row[i] = -1
                same = bidx == bidx[i]
                ok = (~same) & ((gd[i] == "UNISEX") | (gd == "UNISEX") | (gd == gd[i]))
                if zk[i]:
                    ok &= (zk == 0) | (zk == zk[i])
                cand = set(np.argsort(-np.where(ok, row, -9))[:TOP_T].tolist())
                Bi = BB[bidx[i]]
                for b in [b for b in np.argsort(-Bi) if b != bidx[i]][:TOP_BRANDS]:   # 자기 브랜드 빼고 20곳(코덱스 2026-10-05)
                    mask = (bidx == b) & ok
                    if mask.any():
                        js = np.where(mask)[0]
                        cand |= set(js[np.argsort(-row[js])[:PER_NEIGHBOR]].tolist())
                cand = np.array(sorted(c for c in cand if ok[c]))   # 작은 묶음에서 제외 후보가 섞여 들어오던 것(코덱스 2026-10-05)
                if len(cand) == 0:
                    continue
                Sv = (.95 - BRAND_W) * row[cand] + BRAND_W * Bi[bidx[cand]] + PRICE_W * np.exp(-np.abs(np.log(pr[cand] / pr[i])))
                order = cand[np.argsort(-Sv)]; Sv = np.sort(Sv)[::-1]
                for only in ((True, False) if mat_same is not None else (False,)):
                    keep = []; per: collections.Counter = collections.Counter(); seenf = set(); kj = []
                    for j, sv in zip(order, Sv):
                        if per[bidx[j]] >= PER_BRAND or fk[j] in seenf or (only and not mat_same[j]):
                            continue
                        keep += [int(idx[j]), int(round(float(sv) * 1000))]; per[bidx[j]] += 1; seenf.add(fk[j]); kj.append(j)
                        if len(keep) == KEEP * 2:
                            break
                    if not only or len(kj) >= COAT_MAT_ONLY_MIN:
                        break
                # 앞 RERANK_N 벌은 사진 닮음(옷만 자른 FashionSigLIP 코사인)만으로 다시 줄 세운다. 후보를 고르는 데는 태그 ·
                # 브랜드 · 가격이 돕지만, 고른 뒤 순서는 그것들이 흐트러뜨렸다 — 대표님 블라인드 8차(처음 보는 25문제,
                # 후보 = 이 판 상위 10)에서 지금 순서 57.3% → 사진만 72.6%, 3 · 4 · 5차 140문제에서는 73.0% → 73.6%.
                # 점수는 그대로 두므로 목록이 점수 내림차순이 아닐 수 있다 — 앱은 목록 순서대로 보여 준다(점수로 다시 정렬 금지).
                if RERANK_N and vobs[i] and len(kj) > 1:
                    head = list(range(min(RERANK_N, len(kj))))
                    cs = {p: (float(Ev[kj[p]] @ Ev[i]) if vobs[kj[p]] else -9.0) for p in head}
                    new = sorted(head, key=lambda p: -cs[p]) + list(range(len(head), len(kj)))
                    keep = [x for p in new for x in keep[2 * p:2 * p + 2]]
                # ── 기준별 목록 ──
                base_row = np.clip(row, 0, 1)
                colsim = np.where(col == col[i], 1.0, np.where(fam == fam[i], 0.6, 0.0)) * (cobs & cobs[i])
                same_pat = plain if plain[i] else ((pk & pk[i]) > 0)
                lists = {}
                lists["cp"] = .5 * same_pat + .3 * colsim + .1 * X["fs"][r_] + .1 * base_row
                if vobs[i] or shape_obs[i]:
                    srow = Ts[r_].astype(np.float64)
                    if PHOTO_W > 0 and vobs[i]:
                        srow = .5 * srow + .5 * vrow
                    srow = srow + AX_FINE_BONUS * (ft == ft[i])
                    for ax, m in gm.items():
                        if m[i]:
                            srow = srow - AX_PEN_W * (((m & m[i]) == 0) & (m > 0))
                    lists["s"] = srow
                if mat_obs[i]:
                    tmat = np.where(X["dm"][r_] > 0, X["nm"][r_] / np.maximum(X["dm"][r_], 1e-9), 0.0)
                    look = ((lm & lm[i]) > 0) if lm[i] else np.zeros(n, bool)
                    lists["m"] = .6 * tmat + .2 * look + .2 * base_row
                flags = 1 | (2 if "s" in lists else 0) | (4 if "m" in lists else 0) | (0 if plain[i] else 8)
                axo = {"f": flags}
                for key, sc in lists.items():
                    sc = np.where(ok, sc, -9); sc[i] = -9
                    pick = []; per2: collections.Counter = collections.Counter(); seen2 = set()
                    for j in np.argsort(-sc)[:300]:
                        if sc[j] <= -9:
                            break
                        if per2[bidx[j]] >= AX_PER_BRAND or fk[j] in seen2:
                            continue
                        pick += [int(idx[j]), int(round(float(min(max(sc[j], 0), 1)) * 1000))]; per2[bidx[j]] += 1; seen2.add(fk[j])
                        if len(pick) == AX_KEEP * 2:
                            break
                    if pick:
                        axo[key] = pick
                axes_out[rows[idx[i]]["source_url"]] = axo
                out[rows[idx[i]]["source_url"]] = keep
        print(f"  {gname} {n:,} ({time.time() - t0:.0f}s)", flush=True)

    pid = lambda r: f'{r["brand_slug"]}-{r["product_no"]}'
    index = [pid(r) for r in rows]
    out = {pid(rows[i]): v for i, v in ((ix, out[rows[ix]["source_url"]]) for ix in range(N) if rows[ix]["source_url"] in out)}
    config = {"photo": PHOTO_W, "rerank_photo_top": RERANK_N, "fine_type_bonus": FINE_BONUS, "conflict_penalty": PEN_W, "look_material_penalty": LOOK_PEN_W, "look_material": LOOK_MAT, "brand": BRAND_W, "price": PRICE_W, "shrink": SHRINK, "axes": AXW,
              "axis_lists": {"fine_type_bonus": AX_FINE_BONUS, "conflict_penalty": AX_PEN_W, "axes": AXW_AX},
              "fur_length": {"type": FUR_TYPE, "penalty": FUR_LEN_W, "scale_cm": FUR_LEN_SCALE_CM},
              "coat_length": {"types": LEN_TYPES, "split_cm": LEN_SPLIT_CM, "gap_cm": LEN_GAP_CM, "penalty": LEN_PEN_W},
              "coat_detail": {"weight": COAT_DETAIL_W, "axes": COAT_AXW, "not_coat_penalty": COAT_NOT_COAT_PEN, "material_special": COAT_MAT_SPECIAL,
                              "material_bonus": COAT_MAT_BONUS, "material_miss_penalty": COAT_MAT_MISS_PEN, "material_only_min": COAT_MAT_ONLY_MIN, "material_partial": {"|".join(k): v for k, v in COAT_MAT_PART.items()}, "length_exempt": COAT_LEN_EXEMPT, "partial": {a: {"|".join(k): v for k, v in d.items()} for a, d in COAT_PART.items()}},
              "family_key": "style_id_then_color_base",
              "legacy_family_categories": ["dress"],
              "pool": "big_category", "keep": KEEP, "photo_emb": EMB_NAME,
              "zip_compatibility": {"full_types": FULL_ZIP_TYPES, "half_pattern": HALF_ZIP_RE}}
    h = hashlib.sha1()   # 설정 · 색 계열표 · 입력 파일 내용 · 임베딩 조각까지 — 같은 주소라도 태그 · 가격이 바뀌면 version 이 바뀐다(코덱스 2026-10-05)
    h.update(json.dumps(config, sort_keys=True).encode())
    h.update(json.dumps(FAM, sort_keys=True).encode())
    # 입력 사진이 같아도 무늬 문턱·이름 규칙이 바뀌면 앱 캐시를 갈아야 한다(2026-10-28).
    h.update(hashlib.sha1(Path(photo_attrs.__file__).read_bytes()).digest())
    for f in ("products_full.csv", "product_tags_full.json", "mood/brand_graph.json", "mood_genre_labels.json", "vocab_aliases.json", "photo_pred.json",
              "photo_attrs.json", "pattern_fix.csv", "product_sizes.json", "coat_attrs.json", "styles.csv"):
        fp = DATA / f
        if fp.exists():
            # 상품 묶음표가 바뀌면 목록도 달라진다. 큰 입력은 차례로 읽어 같은 방식으로 판 번호에 넣는다.
            digest = hashlib.sha1()
            with fp.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            h.update(digest.digest())
    for p_ in sorted((DATA / "emb" / EMB_NAME).glob("part_*.npz")):
        h.update(p_.name.encode()); h.update(str(p_.stat().st_size).encode())
    h.update(f"n={len(index)}".encode())                      # 상품 집합이 바뀌면(보류 매장 제외 등) version 도 바뀐다 — 2026-10-05 에 같은 version 이 두 번 나왔다
    h.update(json.dumps(sorted(platforms.APP_HOLD)).encode())
    if args.limit:
        h.update(f"limit={args.limit}".encode())
    version = h.hexdigest()[:12]
    Path(args.out).write_text(json.dumps({"version": version, "config": config, "index": index, "items": out}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    ax_path = Path(args.out).with_name(Path(args.out).name.replace("similar_items", "similar_axes")) \
        if "similar_items" in Path(args.out).name else Path(args.out).with_suffix(".axes.json")
    axes_out = {pid(rows[ix]): axes_out[rows[ix]["source_url"]] for ix in range(N) if rows[ix]["source_url"] in axes_out}
    ax_conf = {"keep": AX_KEEP, "per_brand": AX_PER_BRAND, "shape_axes": SHAPE_AXES, "plain_pattern": PLAIN_PAT, "graphic_min": GRAPHIC_MIN,
               "flags": "1 색·무늬 · 2 모양 · 4 소재 · 8 무늬 있음(없으면 무지)"}
    ax_path.write_text(json.dumps({"version": version, "config": ax_conf, "index": index, "items": axes_out}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    cnt = collections.Counter(k for v in axes_out.values() for k in v if k != "f")
    print(f"기준별 목록 {len(axes_out):,}벌 · " + " · ".join(f"{k} {c:,}" for k, c in sorted(cnt.items())) + f" · {ax_path.stat().st_size / 1e6:.1f}MB")
    nc = [len(v) // 2 for v in out.values()]
    print(f"저장 {len(out):,}벌 · 후보 평균 {np.mean(nc) if nc else 0:.1f} · 40벌 미만 {sum(1 for c in nc if c < KEEP):,} · version {version} · {time.time() - t0:.0f}s · {Path(args.out).stat().st_size / 1e6:.1f}MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
