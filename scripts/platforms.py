"""카페24 가 아닌 매장 — 수집기가 따로 있다.

카페24 수집기(crawl_cafe24 · weekly_update · refetch_sizes)는 이 매장들을 건드리지 않고
제 수집기에 넘긴다. 카페24 방식으로 목록을 훑으면 0벌이 나오고, 상품 페이지를 카페24
방식으로 다시 읽으면 멀쩡한 값을 덮어쓴다.

주소는 아스트라가 매장마다 문을 찾아 준 것을 내가 받아 확인했다(2026-09-23,
store_collection_routes_15). 렉토는 앞문(www.recto.co)이 해외에서 「글로벌 스토어 준비 중」
화면만 보여 주고, 상품은 뒤의 Shopify(checkout.recto.co)에 있다 — 상품 주소도 그쪽이
한국어 상품 페이지를 그대로 준다.
"""

# slug → Shopify 가게 주소. `<주소>/products.json` 이 공개 상품 목록, `<주소>/products/<handle>` 이 상품 페이지다.
SHOPIFY: dict[str, str] = {
    "fffpostalservice": "https://fffpostalservice.com",
    "kusikohc": "https://kusikohc.com",
    "yuul-yie": "https://yuulyie.com",
    "recto": "https://checkout.recto.co",
    "hyein-seo": "https://hyeinseo.com",
    "post-archive-faction": "https://postarchivefaction.com",
    # 2026-09-27 사람이 성별을 판정한 새 매장 — products.json 이 열리는 것을 확인했다(96 · 250벌+)
    "eudon-choi": "https://www.eudonchoi.com",
    "goen-j": "https://kr.goenj.com",
    # 2026-10-01 사람이 성별을 판정한 새 매장(NEW_1001) — meta.json 이 KR · KRW, products.json 이 원화로 열린다(345 · 589벌).
    # thug-club.com 은 thugclub.store 로 넘어간다. 실측표·소재 탭은 상품 페이지에만 있다(SHOPIFY_PAGES · page_size_html).
    "sansan-gear": "https://sansangear.com",
    "thug-club": "https://thugclub.store",
}

# 원화 요청에도 USD만 준다. 외화는 원문 칸에 보관하고 원화 가격은 비운다.
SHOPIFY_CURRENCY: dict[str, str] = {"fffpostalservice": "USD", "yuul-yie": "USD"}

# slug → 식스샵 가게 주소. `<주소>/sitemap.xml` 에 상품 주소가 다 있다(crawl_sixshop 주석).
# 아스트라 D 가 문을 찾아 줬고(2026-09-23) 내가 사이트맵·상품 페이지를 열어 확인했다.
SIXSHOP: dict[str, str] = {
    "forcesensitive": "https://forcesensitive.kr",
    "gonak": "https://www.gonak.co.kr",
    "ir-ryu": "https://www.ilryu.kr",
    # 2026-09-27 사람이 성별을 판정한 새 매장 — sitemap.xml 의 상품 주소 133 · 382 · 2,356줄을 확인했다
    "finoacinque": "https://www.finoacinque.co.kr",
    "merely-made": "https://www.merelymade.com",
    "polyteru": "https://www.polyteru-store.com",
    # travel(travelwebsite.kr)은 10-01 첫 판을 걷었지만 상세 그림이 무신사 · 29CM 서버(msscdn · 29cm)에 있어
    # 실측을 못 채운다 — 2026-10-02 사람: 「travel 그냥 목록에서 제외해」. 씨앗에서 빼(brands_seed_hold.csv) 더 걷지 않는다.
}

# slug → 가게 주소. 틀이 매장마다 달라(고도몰 · 위사몰 · 메이크샵 · Cargo · 직접 만든 사이트) 매장별 해석기
# (scripts/stores/<slug>.py)가 페이지를 읽고, 걷고 합치는 일은 crawl_pages 가 한다(그 머리말).
# 2026-09-27 사람이 성별을 판정한 매장 가운데 앞의 셋 어디에도 안 드는 여덟 곳 — 해석기마다 머리말에
# 목록을 얻는 길과 한계를 적어 두었다. 카키스·인세인개러지는 편집숍이라 자체 상품만 걷는다.
# 림팍은 가게를 아직 안 열었다(LAUNCHING SOON) — 0벌로 돌다가 상점이 켜지면 판을 멈추고 알린다.
PAGES: dict[str, str] = {
    # 2026-10-22 다른 몰 브랜드관 — 경로/브랜드 제한은 stores/<slug>.py에서 고정한다.
    "customellow": "https://www.kolonmall.com/Brands/CUSTOMELLOW",
    "kuho": "https://m.ssfshop.com/KUHO/main?brandShopNo=BDMA07A02&brndShopId=WMBKF",  # robots 금지 → 상태 보존
    "xtonz": "https://folixstore.com/product/list.html?cate_no=567",
    "concepts1one": "https://www.concepts1one.co.kr",     # 위사몰 — 사이트맵 · 복제 상품은 원본 번호로 접는다
    "insane-garage": "https://www.insanegarage.shop",     # 고도몰5 편집숍 — ALL ITEM 목록
    "ader-error": "https://adererror.com",                # 자체 — 사이트맵 /kr/shop
    "khakis": "https://khakis2020.com",                   # 헤드리스 Shopify 편집숍 — products.json + Storefront
    "doucan": "https://doucan.net",                       # 자체(Spring) — SHOP 칸 목록 ajax
    "minju-kim": "https://www.minjukim.co",               # 자체(dcore) — View all 쪽 넘김
    "carlyn": "https://www.carlynmall.com",               # 메이크샵 — 목록 JSON
    "limpark": "https://limparkofficial.com",             # Cargo — 상점 준비 중
    # 2026-09-28 relay 005 — 「카페24로 보임」이던 다섯 곳이 국내에서 열어 보니 imweb 이었다(stores/_imweb.py).
    # 사람 PC 의 Claude 세션이 해석기를 짜서 걷어 왔다. 매장이 해외 IP 를 막아 CI 에서는 사이트맵부터 못 받는다 —
    # list_urls 가 None 이라 가드레일이 상태를 안 바꾼다(값·재고가 굳는다). 국내 러너(작업 #11)가 서기 전까지.
    "eenk": "https://eenk.co.kr",
    "label-archive": "https://label-archive.com",
    "my-joyful-decisions": "https://www.myjoyfuldecisions.com",
    "preoccupy": "https://www.preoccupy-center.com",
    "taille": "https://taille.kr",
    # 2026-10-01 사람이 성별을 판정한 새 매장(NEW_1001) 가운데 카페24 · Shopify · 식스샵이 아닌 곳. 해석기 머리말에 길과 한계.
    "rolarola": "https://www.rolarola.com",               # 위사몰 — 목록(rows=200) · 실측 · 소재는 상세 그림(OCR)
    "thisisneverthat": "https://thisisneverthat.com",     # 헤드리스 Shopify(국내몰 ko) — products.json + Storefront 실측
    "we11done": "https://we11-done.com",                  # 고도몰5 — 국내몰은 /us/ 없는 주소 · 성별 칸 목록 ajax
    # 아래 넷은 이 컨테이너(미국)에서 첫 화면부터 403 이다 — eenk · taille 와 **같은 차단 화면**(CloudFront · S3,
    # ETag 2b9893bf…)이고 이름 서버도 같은 hostcocoa 무리라 imweb 국외 차단으로 본다. 해석기는 _imweb 을 묶기만 했고
    # **아직 한 번도 열어 보지 못했다** — 국내 PC 에서 `stores/_try.py <slug>` 로 먼저 확인한다. CI(해외)에서는
    # list_urls 가 None 이라 가드레일이 판을 버린다(데이터는 안 바뀐다).
    "samo-ondoh": "https://www.samoondoh.co.kr",
    "savage": "https://savage.co.kr",
    "urago": "https://u-rago.com",
    "welter-experiment": "https://welter-experiment.com",
}

NOT_CAFE24: set[str] = set(SHOPIFY) | set(SIXSHOP) | set(PAGES)


def crawl_other(http, slug: str, log=print) -> dict:
    """카페24 가 아닌 매장을 제 수집기로 — crawl_cafe24 · weekly_update 가 부른다."""
    if slug in SHOPIFY:
        import crawl_shopify
        return crawl_shopify.crawl_one(http, slug, log)
    if slug in SIXSHOP:
        import crawl_sixshop
        return crawl_sixshop.crawl_one(http, slug, log)
    if slug in PAGES:
        import crawl_pages
        return crawl_pages.crawl_one(http, slug, log)
    raise KeyError(slug)

# 상품 페이지의 meta description 을 상품 설명으로 쓰는 매장. 렉토는 body_html 이 실측표뿐이고 진짜 설명이
# 여기에 있다(표본 6벌 모두 제목과 맞았다). **Hyein Seo 는 쓰지 않는다** — 매장이 다른 상품 설명을
# 복사해 둔 칸이 있다(니트 미니 원피스의 meta 가 「Multi-strap, adjustable button closure …」).
SHOPIFY_META_DESC: set[str] = {"recto"}

# 상품 페이지까지 여는 매장 — 목록 API 에 없는 것이 페이지에만 있는 곳(렉토 설명 · PAF 소재·실측 탭).
# Hyein Seo 는 목록 API 글에 혼용률(159벌 중 158)과 실측표(149)가 다 있어 열지 않는다. 페이지를
# 여는 만큼 매장에 짐이 되고, 봇 이름으로 연 상품 페이지에는 매장이 429 를 준다(2026-09-23 실측).
# 2026-10-01 thug-club(소재 · 세탁 탭 + 실측 <table>) · sansan-gear(실측 창)도 실측이 페이지에만 있다 — body_html 로
# 실측표가 읽힌 상품이 589벌 · 345벌 중 0벌이었다(crawl_shopify.page_size_html 주석).
SHOPIFY_PAGES: set[str] = {"recto", "post-archive-faction", "thug-club", "sansan-gear"}

# 남의 브랜드도 같이 파는 Shopify 매장 — 이 태그(소문자)가 붙은 상품만 걷는다(편집숍은 자체 상품만 — 사람 결정 2026-09-28).
# sansan-gear 는 345벌 중 27벌이 러닝 브랜드 TOJI(vendor TOJI · 태그 toji — 「TOJI의 다용도 하프 슬리브 티셔츠」,
# CNOC 물병)다. 자체 상품 318벌에는 모두 「san san gear」 태그가 있다(협업 SAN SAN X SEALSON · YUMINHA 포함, 2026-10-01).
SHOPIFY_OWN_TAG: dict[str, str] = {"sansan-gear": "san san gear"}

# 걷기는 하지만 앱에는 아직 안 내보내는 매장 — export_app_data 가 뺀다.
# 렉토·Hyein Seo·PAF 는 첫 판에서 값·사진·품절은 찼지만 설명·소재·실측이 덜 찼다: 렉토는 진짜 상품
# 설명이 상품 페이지의 meta description 에만, PAF 는 소재·실측표가 상품 페이지의 접이식 탭
# (메타필드)에만 있어 목록 API(products.json)로는 안 온다(2026-09-23 사람: 「사이즈, 상세설명,
# 스펙 수집이 덜 된 거 같은데」). 상품 페이지까지 읽고 나면 지운다.
# 식스샵 셋(고낙·포스센스티브·일류)은 첫 수집이라 사람이 값·설명·실측을 보기 전까지 같이 묶어 두었다.
# 2026-09-24 사람이 여섯 곳을 풀었다(「6곳만 풀자. 못 채운 건 계속 채우고」) — 그때 실측 렉토 321/327 ·
# Hyein 100 · PAF 95/98 · 고낙 100 · 포스센스티브 57/59 · 일류 56/58, 소재 87~100(포스센스티브 65).
# 넘버링(카페24, 주얼리)은 메뉴가 자바스크립트라 0벌이었다가 이번에 507벌이 걷혔는데, 매장이 품절이라는
# 100벌 중 87벌이 옵션에 품절 표시가 없어 판매중으로 나간다(is_soldout 주석). 품절 판정을 사람이 정할 때까지 묶는다.
# 기준(kijun)은 공식몰을 닫았다(2026-09-27 사람: 「기준은 아예 공식몰을 종료했네.. 목록에서 뺄게」 · 「앱에서도 빼고」).
# 그때 752벌 중 판매중 22벌. 걷은 자료는 두고 앱에만 안 내보낸다 — 다시 열면 여기서 지운다.
# 2026-09-27 사람이 성별 판정 페이지에서 「목록에서 뺀다」를 누른 매장 가운데 이미 걷혀 있던 곳 —
# crump 780 · jeanbach 31 · maison-marais 1 · tripleroot 1벌. 걷은 자료는 두고 앱에만 안 내보낸다.
# 2026-09-27 밤 처음 걷는 매장 13곳과 PAGES 여덟 곳 — 그날 사람이 성별을 판정했고 「상품 수집 함 하자」고 했다. 식스샵 셋 때처럼
# 사람이 값·설명·실측을 보기 전까지 앱에 안 내보낸다. 게시 판이 수집보다 먼저 돌든 나중에 돌든 앱이 같게.
# 2026-09-30 사람이 아홉 곳을 풀었다(「너 추천대로 하고 풀어도 되는건 풀자」). 판매중 옷 기준 실측 · 소재 · 상세가 모두
# 95% 넘은 곳 — generalidea 99.6 · khakis 100 · areuban 100 · antome 100 · arend 99.6 · le 99.3 · minju-kim 96.9 ·
# alyss 95.3 · doucan 97.2(대표색만 21%). 국외 차단 여섯 곳(anglan · PAGES 의 imweb 다섯)은 데이터는 찼어도
# 해외 CI 가 주간 갱신을 못 해 품절 · 값이 9/28 에 굳어 있어 묶어 둔다.
RELEASED_0930: set[str] = {"generalidea", "khakis", "areuban", "antome", "arend", "le", "minju-kim", "alyss", "doucan"}
NEW_HOLD: set[str] = ({"egnarts", "freckle", "eudon-choi", "goen-j", "finoacinque", "merely-made", "polyteru", "anglan"}
                      | set(PAGES)) - RELEASED_0930
# anglan 은 해외 IP 를 막는 카페24 매장이라 사람 PC(국내)에서 걷어 왔다(2026-09-28, 코덱스 중계 005 · 638벌).
# CI(해외)에서는 주간 갱신이 목록을 못 받아 가드레일이 상태를 안 바꾼다 — 품절·값이 굳는다. 국내 러너(작업 #11)가 서기 전까지.
# 같은 날 PC 에서 연 나머지 다섯 곳은 imweb 이었고 PAGES 에 올렸다(paco-sply 도 imweb — 아직 안 걷음).
# 2026-10-01 사람이 남은 32곳을 판정했다(둘다 13 · 남성 4 · 여성 3 · 제외 11 · 보류 1)하고 「오늘 새로운 브랜드도 수집하자」고 했다.
# 처음 걷는 곳은 9/27 처럼 사람이 값 · 설명 · 실측을 보기 전까지 앱에 안 내보낸다.
NEW_1001: set[str] = {"rolarola", "samo-ondoh", "sansan-gear", "savage", "sieg", "studio-tomboy", "system", "thisisneverthat",
                      "thug-club", "tngt", "travel", "urago", "we11done", "welter-experiment"}
# 2026-10-02 사람이 「공개하고」 — 코덱스 018(25벌 중 23 맞음, 틀림 둘은 고침 · 설계)로 값 · 품절 · 옵션 · 실측 · 소재 · 설명을
# 본 세 곳을 푼다. 판매중 옷 실측 thisisneverthat 99.6 · thug-club 98.6 · sansan-gear 99.3%.
# rolarola(실측이 그림뿐 — OCR 중) · we11done 은 코덱스 019 뒤에. travel 은 목록에서 뺐다(위 SIXSHOP 주석).
# robots 가 * 를 막은 sieg · studio-tomboy · system(국내 한섬) · tngt 와 국외 403 인 imweb 넷은 보류 — 앞의 넷은 씨앗에서도 뺐다.
RELEASED_1002: set[str] = {"thisisneverthat", "thug-club", "sansan-gear"}
# 2026-10-03 사람이 「이제 두곳은 보류해제」 — rolarola · we11done. 코덱스 그림 비전으로 실측(rolarola 두 번 읽어 어긋난 상품은 뺐다) ·
# 혼용률을 채웠고, 이번 주간 판에서 두 곳 모두 목록이 다 걷혔다(가드레일 통과).
RELEASED_1003: set[str] = {"rolarola", "we11done"}
# 2026-10-04 사람 제보 「인더로우 문닫았네」 — 인더로우 공지가 새 브랜드 두 곳을 안내한다(레어토라 · 더 로즈, 둘 다 카페24).
# 새로 걷는 곳이라 사람이 값 · 설명 · 실측을 보기 전까지 앱에 안 내보낸다.
NEW_1004: set[str] = {"raretora", "the-rhodes"}
# 2026-12-06 대표님이 고른 추가 브랜드 98곳(카페24 82 · Shopify 6 · 식스샵 2 · 접속 거부 8). 성별 · 스타일은 초안이라
# 사람이 값 · 설명 · 실측을 보기 전까지 앱에 안 내보낸다. 아직 안 걷은 곳도 미리 묶어 둔다.
NEW_1206: set[str] = {
    "aakam",   # 12-07 대표님 「아캄도 수집」
    "2000archives", "604service", "kangjungseok", "gatherlazy", "goyowear", "goomheo", "greiige", "grailz", "na-a-nana", "nothingeverything",
    "noeud", "nocontent", "noirnine", "nyhavn", "the-pieced", "thevinylhouse", "demil", "deutero", "doy", "terre-de-cashmere", "tuomio", "lamerei",
    "rise-and-below", "laggingtools", "leterie", "lexx-finger-marche", "loeil", "le-roman", "rebold", "re-l", "lyjel-service", "replain",
    "lingseoul", "my-name-is-peter", "mystephenm", "matisse-the-curator", "mohan", "moondal", "moonsun-archive", "millo-archive", "baekro",
    "birdnote", "vacant-archive", "bonnae", "boogie-holiday", "branded", "blankroom", "blossom-h-company", "beheavyer", "saros", "surface-edition",
    "sagement", "soft-seoul", "salty-pebble", "pseudonym", "supaik", "suade", "schism-inducing", "specialguest", "sienne", "symm", "surgery",
    "sunburnproject", "sea-salt", "anoetic", "aubour", "idws", "aieul", "ifeellucky", "atelier-deldio", "artid", "albion-syndicate", "amfeast",
    "unalloyed", "anedit", "ungimmick", "emostanceclub", "aesynctx", "ax-connection", "as-if-calie", "epicenter-tourist", "enor", "enzo-blues",
    "et-demain", "oddoneout", "odlyworkshop", "orr", "overdue-flair", "aube-seoul", "oheshio", "indust", "chowoo", "karactor", "thomas-more",
    "yosuk", "kamia", "999humanity", "ignota",
}
# 2026-12-31 대표님 「레이어 브랜드 오피셜 먼저 · 검토까지 다 수집」 — 「LAYER 브랜드 공식몰 529」의 추천 · 검토 가운데 아직 안 걷은 카페24 매장.
# 성별 · 스타일은 초안이라 사람이 값 · 설명 · 실측을 보기 전까지 앱에 안 내보낸다. Shopify · 식스샵 · 접속 거부(403) 매장은 이 묶음에 없다.
NEW_1231: set[str] = {
    "0tape-0tp", "1011gallery", "108pound", "51percent", "a-ta", "aaoa", "acover", "aego-freedom-lab", "ahwe", "aimons", "amorshaee", "amou",
    "andros", "anytime-loreak", "archive-bold", "areyou-seoul", "ason", "atelier-edition", "attentionrow", "awesome-reason", "ballute", "bastong",
    "bauf", "bebof", "bellialeu", "ber-de-noir", "blackblond", "bocbok", "bohemseo", "bonanza", "bornbyhan", "burmula", "cargobros", "cellophyn",
    "cerric", "chancechance", "choiyoung", "churchillromper", "citta", "citybreeze", "commonsenseconstruct-csc", "contentment", "conunacuera",
    "cosmoss-c-sm-ss", "costume-o-clock-co-cl", "cotte", "coyseio", "cozy-tex", "cpgn-studio", "curated-parade", "current", "d-gnak", "d-prique",
    "dadgetool", "dared", "dauspice", "decet", "deinet", "dgre", "didier-wear", "dimanche", "ean-jo", "ehr", "eightvolume", "einpflanzin", "endoor",
    "enoas", "enssive", "eou", "era", "erchiva", "err-by-errorist", "ersco", "ertr", "esc-studio", "ethos", "eunoia", "eyang", "eyeer", "ezkaton",
    "f8ke-chemical-club", "fabeur", "fallett", "farandole", "farven", "ferv", "firstfloor", "fl-tta", "flareup", "flowoom",
    "for-your-eyes-only-fyeo", "formlich", "fouronesixzero", "franticservice", "fritur", "friver07", "fromwhere", "fun-from-fun", "ganisong",
    "garden-express", "ged", "gen-re", "gimmetheyoung", "gloriousseoul", "goalstudio", "good-news-in-the-morning", "greedilous", "greenbutter",
    "greyyang", "h8", "hae-a", "hae-by-haekim", "harpsichord", "havec", "haveoffduty", "hehr", "hello-sunrise", "heyste", "hishander", "holynumber7",
    "hommless", "hongwoosung", "hoopoe", "hooves", "huey", "hugyourskin", "humorous-account", "hwae", "hwi", "illio", "innir", "inodore",
    "instantfunk", "iolo", "istkunst", "itzavibe", "j-rium", "jagoryu", "jemut", "jichoi", "jinho-shou", "jisoo-lee", "jiyongkim", "jiz-louise",
    "jungdo", "kala-patthar", "kamigin", "kasakasa", "kasual-manual", "kichul", "kil", "kimaura", "kims-fresh-cotton-market", "kineto", "kleesier",
    "knd", "knitted", "kookeesee", "kyso", "lainlame", "laminez", "lanarchive", "laumi-re", "lebane", "lejeh", "lenina", "lenu-e", "les", "letter",
    "lettera", "leuni", "levar", "levdance", "llldesignstudio", "loftyopus", "losesleepover", "loulouseoul", "low-tide", "lundy", "luvistrue",
    "ma-journ-e", "malen", "mausoleum", "men-in-jungle", "mimthe-mim-the-wardrobe", "minav", "mister-child", "moia", "mongdol", "moohong", "muaga",
    "mukha", "murra-murra-aer", "mused", "muwm", "mylibrary", "nache", "ncssry", "negative-split-club", "neithers", "nervous", "newalrin", "nibgnus",
    "niceghostclub", "nieeh", "ninenuts", "nocle", "node-labs", "noise", "nonblank", "nos-couleurs", "notia", "noun", "odd-studio", "ods", "ogi",
    "onska", "ord-s", "ordinary-holiday", "ore", "oui-mais-non", "ourhope", "ouro", "pakua", "pale-jade", "parakeet", "passer", "peces", "peinture",
    "pesto", "philce", "plasticproduct", "pleasenofollow", "plzproject", "poev", "polysooem", "porterna", "posha", "poszer", "ppb", "prode-shirt",
    "q-srb-queen-s-rabbit", "qt8-garments", "quaint", "rakelack", "reasonwhy", "reculer", "repos", "revura", "rootfinder", "rotember", "roughneck",
    "roughtype", "rrace", "saengin-studios", "salon-de-yohn", "sandric", "secondsalt", "seemeand", "seen-nees", "sentes", "shakiri",
    "shin-s-letters", "shush", "siecle", "siiiido", "silentsyllable", "smoothmood", "snappy-cuddle", "sofler", "somewhere-butter",
    "somewhere-outside-sohc", "somsoc", "soonsu", "sperone", "sport-chamber", "stigma", "suamar", "sunnect", "synqia", "tamim", "tannat",
    "tansanmagnesium", "teak", "teket", "tenuve", "the-ballon", "the-knit-company", "the-lille", "the-nockin", "the-raust", "the-warld-the-w-rld",
    "theilma", "theporta", "three-to-eighty", "tillber", "toave", "tocoll", "tom-s-birthday", "tonse", "toomuchtax", "tornortied", "treemingbird",
    "trip-le-sens", "typeservice", "uglyshadow", "ulikasanctus", "universe-garment", "unknowncomenormal", "urbanstoff", "van-rohe", "veiyd",
    "vet-woman", "veteze", "viaplain", "vie-muah", "voont", "wesken", "wet-tag", "whagi", "whye-ye", "without-summer", "wmc", "wonder-visitor",
    "wooalong", "wv-project", "yearning", "yiyae", "yoogang", "young-n-sang", "your-name-here", "youthbath", "yuns", "yuthentic", "zerostreet",
    "zplish",
}
# 2026-12-31 대표님 「아캄은 넣어야돼」 — 12-07 에 걷은 아캄(판매 중 832벌)을 푼다.
RELEASED_1231: set[str] = {"aakam"}
# 2026-12-31 대표님 「오디너리피플 우선적으로 수집」 — 앱에 올릴지는 대표님 말씀이 있을 때까지 다른 새 매장과 같이 묶어 둔다.
NEW_1231 = NEW_1231 | {"ordinary-people"}
# 2027-01-01 대표님 「추천대로 해」 — 남성복 재선별 151 + 브랜드 조사(가운데 가격 10만원 이상) 옷 51, 카페24. 앱에는 대표님 말씀이 있을 때까지 묶어 둔다.
NEW_0101: set[str] = {
    "02-armoire", "206-homme", "99-is", "a-o-x", "adlielos", "akpil", "all-about-new", "ames-worldwide", "andre-shirts", "anolorcode", "anonimo-a",
    "aog-project", "archive-jtou", "arikim", "arww", "astlay", "aurokawa", "awake-movement-studio", "awend", "ayu", "balansa", "bants", "baust",
    "being-beige", "bemuse-mansion", "beokit", "birbante", "bkermin", "blackbrown", "blanc-de-noirs", "bn-from", "boovoom", "borntowin", "cavish",
    "ccomaque", "cherryquiri", "chris-c-homme", "codoubletag2", "coett", "cornerbless", "cosat-isfaction", "customus", "darling-you-are-bad",
    "de-marc", "denmade", "dilettantisme", "dirddy", "dominant", "doodlist", "doogies-supply-co", "dreemr", "duckdive", "duvik", "dwse", "edwardmax",
    "eerst", "endamiro-hone", "errors-excepted", "extraordinary", "farfutureasraw", "fatalism", "feel-enuff", "fel-atelier", "fitz-ray", "flavorism",
    "frage", "freaks-by-kimtaehoon", "gafh", "garlic-blues", "geecoon", "gimor", "glack", "grancrew", "griz", "grooverhyme", "grunden", "haanblck",
    "half-and-half", "halfboiled", "hameen", "hono", "house-never-dies", "htae", "hyunzo-ha", "ilroze", "inblank", "ioedle", "island-project",
    "jamie-west", "jangjinseok", "jdo", "jhood", "jiminlee", "joegush", "karvonthebone", "kkeee", "lab12", "labros", "lad-edition", "laurantseoul",
    "leene", "lemard", "letter-como", "leyiel", "liberalnews", "likk", "lilium", "lokward", "lores", "lovecrazywildman", "luvluvluv", "magoodgan",
    "mea", "mergo", "mezarr-de-von", "monophobia", "mttir", "mubig-archive", "mudsalt", "mush-project", "mwoong", "my-homesick", "myeunjo", "ness",
    "never-have-i-ever", "nightworkdept", "ninazare", "nine-rarities", "nitina", "nogear", "nontype", "nupeak", "oldb", "oldclassicwear-ocw-made",
    "opendoorstudio", "orleans-store", "oscitare", "ourdayz", "ournostalgia", "outside-frog", "overwhelm", "paragraph", "partofuniverse", "phermenon",
    "phos333", "physical-garments", "pinblack", "piscess", "ppobburi", "pref", "preferprefer", "qmile", "re-rhee", "reheat", "renacts", "repiner",
    "roliat", "rond-d-marrer", "rue-de-rosny", "sangmin", "seasun", "seismik", "seoul-82", "slick-and-easy", "smokeastar", "softur", "soonjeans",
    "spade-space", "spectator", "springbom", "stance-seoul", "stranger", "stunyee", "sylian-rail", "taildern", "the-end-question",
    "the-official-refuge", "the-resq-co", "the-thing-in-their-there", "theohyou", "tm3", "trwa", "undercling", "urban-workers", "uta-seoul",
    "valoren", "vanu", "vdr", "vimun", "visual-collector", "vitalsign", "vtwo", "waar", "wayyu", "weekhour", "wep", "whether-weather", "wildrock",
    "willbe-lab", "wundergeist", "yahn-sisi", "you-need-garments",
}
NEW_HOLD = (NEW_HOLD | NEW_1001 | NEW_1004 | NEW_1206 | NEW_1231 | NEW_0101) - RELEASED_1002 - RELEASED_1003 - RELEASED_1231   # thisisneverthat 은 PAGES 라 위 set(PAGES) 에서도 빼야 한다
# 2027-01-01 대표님이 사진을 보고 「빼기」로 고른 새 매장 42곳(옷 가격 가운데값 10만원 미만 120곳 중). 원본은 남기고 앱 · 판독에서 뺀다.
# NEW_HOLD 를 풀 때도 이 목록은 같이 풀지 않는다.
DROPPED_0101: set[str] = {
    "acover", "archive-bold", "attentionrow", "blackblond", "bonanza", "cargobros", "chancechance", "cpgn-studio", "dadgetool", "eightvolume", "eou",
    "goalstudio", "greyyang", "hello-sunrise", "itzavibe", "jemut", "kasual-manual", "kimaura", "knd", "knitted", "kookeesee", "lainlame", "laminez",
    "lejeh", "mongdol", "negative-split-club", "odd-studio", "ogi", "parakeet", "pesto", "qt8-garments", "rotember", "shin-s-letters",
    "snappy-cuddle", "stigma", "tamim", "the-warld-the-w-rld", "universe-garment", "veteze", "wv-project", "zerostreet", "zplish",
}
# 「제외」 판정 가운데 이미 걷혀 있던 곳 — rocket-x-lunch(10-01) · bourie(9/27 판정인데 빠져 있었다, 950벌 전부 품절). 앱에만 안 내보낸다.
# 2차 매장 넣기/빼기(2027-01-02) — 대표가 사진을 보고 「빼기」로 고른 곳. 수집은 두되 앱에는 싣지 않는다.
DROPPED_0102: set[str] = {
    "a-o-x", "adlielos", "all-about-new", "ames-worldwide", "andre-shirts", "anolorcode", "aog-project",
    "awake-movement-studio", "balansa", "baust", "birbante", "bkermin", "blackbrown", "borntowin", "de-marc",
    "dominant", "duckdive", "duvik", "dwse", "errors-excepted", "feel-enuff", "garlic-blues", "geecoon",
    "gimor", "griz", "halfboiled", "island-project", "joegush", "kkeee", "lab12", "letter-como", "levdance",
    "lokward", "luvluvluv", "magoodgan", "mergo", "mttir", "my-homesick", "never-have-i-ever", "ninazare",
    "nogear", "onska", "ourdayz", "outside-frog", "overwhelm", "paragraph", "phermenon", "physical-garments",
    "piscess", "rond-d-marrer", "seismik", "stunyee", "the-end-question", "undercling", "vtwo", "waar",
    "weekhour", "wildrock", "willbe-lab",
}

APP_HOLD: set[str] = {"numbering", "kijun", "crump", "jeanbach", "maison-marais", "tripleroot",
                      "rocket-x-lunch", "bourie"} | NEW_HOLD | DROPPED_0101 | DROPPED_0102
