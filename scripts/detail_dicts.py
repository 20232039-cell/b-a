"""품목별 디테일 사전(2026-12-31) — 코트 디테일 판독(coat_detail.py)을 상의 · 니트 · 바지 · 아우터로 넓힌다.
코트에서 깃 · 여밈 · 어깨를 읽어 「비슷한 옷」 점수에 넣었더니 1위가 비슷한 비율이 74 → 90% 가 됐다(2026-12-06). 같은 일을 다른 품목에 한다.
칸은 사진으로 가를 수 있고, 비슷한 옷을 가르는 데 쓰이는 것만 둔다. 기장은 사이즈표 총장이 더 정확해 큰 갈래만 읽는다.
목록 경로의 폴더 이름이 tops · knit · pants · outer 로 시작하면 그 사전을 쓴다(없으면 코트)."""
E = lambda *v: {"type": "string", "enum": list(v) + ["unsure"]}
M = lambda *v: {"type": "array", "items": {"type": "string", "enum": list(v)}}
HEAD = """너는 패션 쇼핑 앱의 {what} 디테일 판독자다. 상품 사진(1~3장)을 보고 디테일을 정해진 값 중에서 고른다.
사진에서 분명히 보이는 것만 답한다. 가려져 있거나 각도 때문에 확신이 없으면 "unsure" 를 고른다 — 추측보다 unsure 가 낫다.
모델이 여러 옷을 입었으면 상품명이 가리키는 옷만 본다. 상품명은 어느 옷인지 찾는 데만 쓰고, 판정은 사진으로 한다.
details 는 보이는 것만 모두 고른다(없으면 빈 배열).

값 설명
"""
TOPS = HEAD.format(what="상의(티셔츠 · 스웨트 · 후드 · 슬리브리스)") + """- garment: tee = 반팔 티 / longsleeve_tee = 긴팔 티 / sweatshirt = 맨투맨 / hoodie = 후드(풀오버) / zip_hoodie = 후드집업 · 집업 스웨트 /
  polo = 깃 있는 피케 · 럭비 / sleeveless = 민소매 · 탱크 · 캐미솔 · 튜브탑 / blouse_shirt = 셔츠 · 블라우스에 가까움 / knit = 니트에 가까움 / other
- neck: crew = 둥근 목 / v / henley = 앞단추 달린 둥근 목 / mock = 낮게 올라온 목 / turtle = 접어 입는 높은 목 / collar = 깃 / hood /
  boat = 옆으로 넓게 파임 · 오프숄더 / square = 네모 · U 자로 깊게 파임 / strap = 끈 · 홀터 / other
- shoulder: set_in = 어깨 끝에서 소매가 달림 / raglan = 목에서 겨드랑이로 사선 봉제선 / drop = 봉제선이 팔 쪽으로 처짐 / none = 소매 없음
- fit: slim = 몸에 붙음 / regular / oversized = 품과 어깨가 넉넉함
- body_length: crop = 허리선 위 · 배가 보임 / regular / long = 엉덩이를 덮음
- graphic_size: none = 무지 / small = 가슴 · 밑단의 작은 로고 · 자수 / large = 앞판 · 등판을 채우는 그림 · 글자 / allover = 전체 무늬(스트라이프 · 타이다이 · 패턴)
- graphic_type: none / logo_text = 로고 · 글자 / illustration = 그림 · 사진 · 캐릭터 / stripe / pattern = 체크 · 꽃 · 타이다이 등 / other
- wash: clean = 새것처럼 고른 색 / dyed = 피그먼트 · 가먼트 다잉으로 바랜 색 / distressed = 데미지 · 얼룩 · 크게 바랜 빈티지 가공
- fabric: jersey = 얇은 면 저지 / sweat = 두꺼운 스웨트 · 기모 / rib = 골지 / mesh_sheer = 메시 · 비침 / waffle = 와플 · 써멀 / terry_velour = 테리 · 벨루어 / other
- details: layered = 겹쳐 입은 듯한 레이어드 / cutout = 구멍 · 트임 / shirring = 셔링 · 주름 / lace = 레이스 · 프릴 / zip = 지퍼(하프집업 포함) /
  buttons = 단추 여밈 / pocket = 가슴 · 캥거루 포켓 / ringer = 목 · 소매 배색 립 / raw_hem = 컷팅된 밑단 / back_print = 등판 프린트 / stud = 스터드 · 금속 장식 / ribbon = 리본 · 끈"""
TOPS_S = {"garment": E("tee", "longsleeve_tee", "sweatshirt", "hoodie", "zip_hoodie", "polo", "sleeveless", "blouse_shirt", "knit", "other"),
          "neck": E("crew", "v", "henley", "mock", "turtle", "collar", "hood", "boat", "square", "strap", "other"),
          "shoulder": E("set_in", "raglan", "drop", "none"), "fit": E("slim", "regular", "oversized"), "body_length": E("crop", "regular", "long"),
          "graphic_size": E("none", "small", "large", "allover"), "graphic_type": E("none", "logo_text", "illustration", "stripe", "pattern", "other"),
          "wash": E("clean", "dyed", "distressed"), "fabric": E("jersey", "sweat", "rib", "mesh_sheer", "waffle", "terry_velour", "other"),
          "details": M("layered", "cutout", "shirring", "lace", "zip", "buttons", "pocket", "ringer", "raw_hem", "back_print", "stud", "ribbon")}
KNIT = HEAD.format(what="니트") + """- garment: pullover = 풀오버 스웨터 / cardigan = 앞이 열리는 가디건 / vest = 니트 조끼 / zip_up = 지퍼로 여는 니트 / polo = 깃 있는 니트 /
  knit_top = 반팔 · 민소매 니트 탑 / other
- neck: crew / v / turtle = 접어 입는 높은 목 / mock = 낮게 올라온 목 · 하프넥 / collar = 깃 / hood / boat = 옆으로 넓게 파임 · 오프숄더 / square / other
- gauge(짜임 굵기): fine = 올이 가늘어 표면이 매끈함 / mid / chunky = 올이 굵고 두툼함
- stitch(짜임): plain = 민무늬 평편 / rib = 골지 / cable = 꽈배기 / textured = 와플 · 벌집 · 올록볼록한 조직 / openwork = 구멍 뚫린 짜임 · 메시 · 포인텔 /
  jacquard = 무늬를 짜 넣음(자카드 · 인타르시아) / crochet = 코바늘 / other
- surface: smooth / hairy = 털이 일어남(모헤어 · 알파카 · 앙고라) / boucle = 곱슬 고리 / fleece = 플리스 · 뽀글이
- pattern: solid = 한 색 / melange = 여러 색 실이 섞인 보카시 / stripe / argyle / fairisle = 노르딕 · 페어아일 / colorblock = 배색 블록 / graphic = 로고 · 그림 / other
- fit: slim / regular / oversized
- body_length: crop / regular / long
- shoulder: set_in / raglan / drop / none = 소매 없음
- closure: none = 여밈 없음 / button / zip / tie = 끈 · 리본 / open = 여밈 없이 열어 입음
- details: distressed = 올 풀림 · 데미지 / cutout / layered / lace = 레이스 · 프릴 / ribbon / pocket / contrast_trim = 배색 테두리 · 라인 / off_shoulder / two_way_zip / fringe = 술 / stud = 스터드 · 금속 · 비즈 장식"""
KNIT_S = {"garment": E("pullover", "cardigan", "vest", "zip_up", "polo", "knit_top", "other"),
          "neck": E("crew", "v", "turtle", "mock", "collar", "hood", "boat", "square", "other"), "gauge": E("fine", "mid", "chunky"),
          "stitch": E("plain", "rib", "cable", "textured", "openwork", "jacquard", "crochet", "other"), "surface": E("smooth", "hairy", "boucle", "fleece"),
          "pattern": E("solid", "melange", "stripe", "argyle", "fairisle", "colorblock", "graphic", "other"), "fit": E("slim", "regular", "oversized"),
          "body_length": E("crop", "regular", "long"), "shoulder": E("set_in", "raglan", "drop", "none"), "closure": E("none", "button", "zip", "tie", "open"),
          "details": M("distressed", "cutout", "layered", "lace", "ribbon", "pocket", "contrast_trim", "off_shoulder", "two_way_zip", "fringe", "stud")}
PANTS = HEAD.format(what="바지(슬랙스 · 데님 · 카고 · 스웨트 · 쇼츠)") + """- garment: slacks = 울 · 폴리 정장 바지 / jeans = 데님 / cargo = 옆 주머니 달린 카고 / sweat = 스웨트 · 조거 / track = 나일론 · 저지 트랙 /
  cotton = 치노 · 면 바지 / leather = 가죽 · 코팅 / legging = 레깅스 / other
- leg(다리 통): skinny / slim = 슬림 스트레이트 / straight = 일자 / wide = 넓은 일자 / balloon = 아주 넓거나 둥글게 부푼 통 / curved = 안쪽으로 휘는 배럴 · 커브드 /
  bootcut = 무릎 아래로 넓어짐 · 플레어 / tapered = 발목으로 좁아짐
- rise(밑위): low / mid / high — 허리선이 안 보이면 unsure
- length: shorts = 허벅지 / bermuda = 무릎 언저리 / cropped = 종아리 · 발목 위 / full = 발등 / stacked = 길어서 발목에 주름이 쌓임
- waist: belt_loop = 벨트 고리 · 단추 / elastic = 밴딩 / drawstring = 밴딩에 끈 / other
- front(앞주름): flat = 주름 없음 / one_tuck / two_tuck — 상의에 가리면 unsure
- pattern: solid = 무늬 없음 / stripe = 줄무늬 · 핀스트라이프 / check = 체크 / camo = 카모 / other = 꽃 · 타이다이 등
- wash(데님일 때만. 데님이 아니면 not_denim): raw = 워싱 없는 진청 / mid = 중청 / light = 연청 / black = 흑청 · 회색 / tinted = 누렇게 · 더럽게 물든 워싱 / colored = 색 데님
- distress: none / fade = 허벅지 물 빠짐 · 캣워싱 / damage = 찢김 · 올 풀림 / coated = 왁스 · 페인트 · 코팅
- hem(밑단): plain / raw = 컷팅 / cuff = 접단 · 롤업 / slit = 트임 / zip_snap = 지퍼 · 똑딱이 / string = 끈 조임
- details: cargo_pocket / carpenter = 망치 고리 · 공구 포켓 / double_knee = 무릎 덧댐 / side_line = 옆선 줄 · 배색 / seam = 앞 절개선 · 핀턱 스티치 /
  patchwork / pleats_many = 주름이 여러 개 / stud = 스터드 · 금속 장식 / belt = 달린 벨트 · 끈 / embroidery = 자수 · 프린트"""
PANTS_S = {"garment": E("slacks", "jeans", "cargo", "sweat", "track", "cotton", "leather", "legging", "other"),
           "leg": E("skinny", "slim", "straight", "wide", "balloon", "curved", "bootcut", "tapered"), "rise": E("low", "mid", "high"),
           "length": E("shorts", "bermuda", "cropped", "full", "stacked"), "waist": E("belt_loop", "elastic", "drawstring", "other"),
           "front": E("flat", "one_tuck", "two_tuck"), "pattern": E("solid", "stripe", "check", "camo", "other"), "wash": E("not_denim", "raw", "mid", "light", "black", "tinted", "colored"),
           "distress": E("none", "fade", "damage", "coated"), "hem": E("plain", "raw", "cuff", "slit", "zip_snap", "string"),
           "details": M("cargo_pocket", "carpenter", "double_knee", "side_line", "seam", "patchwork", "pleats_many", "stud", "belt", "embroidery")}
OUTER = HEAD.format(what="아우터(자켓 · 점퍼 · 패딩 — 코트가 아닌 겉옷)") + """- garment: blazer = 테일러드 자켓 / bomber = 밑단 · 소매가 립인 블루종 · MA-1 / harrington = 깃 있는 짧은 면 점퍼 / trucker = 데님 · 트러커 자켓 /
  work = 초어 · 워크 자켓 / field = 주머니 여러 개인 필드 · 사파리 · 밀리터리 / biker = 라이더 · 레이싱 가죽 자켓 / windbreaker = 나일론 바람막이 · 트랙탑 /
  puffer = 패딩 · 다운 · 퀼팅 점퍼(충전재로 부푼 옷은 깃 모양과 상관없이 이것) / fleece = 플리스 / tweed = 트위드 · 가디건형 자켓 / varsity = 바시티 / shirt_jacket = 셔츠형 겉옷 / vest = 조끼 /
  fur = 퍼 · 무스탕 / coat = 코트에 가까움 / other
- collar(잠그지 않고 펼쳤을 때의 깃 모양): notched = 테일러드 깃 / shirt = 아래로 접힌 깃(해링턴 · 트러커 · 워크 자켓의 깃, 퍼 · 시어링이 덮인 접힌 깃 포함) / stand = 접히지 않고 서 있는 깃 · 하이넥 / rib = 립 밴드 깃(봄버) / hood / collarless / shawl / other
- closure: single = 단추 한 줄 / double = 단추 두 줄 / zip / snap = 똑딱이 / hidden = 덮여 안 보임 / toggle / open
- length: crop = 허리 위 / regular = 허리~골반 / half = 엉덩이를 덮음 / long = 허벅지 아래
- fit: slim / regular / oversized
- shoulder: set_in / raglan / drop / none = 소매 없음
- texture(몸판 겉감 기준 — 깃 · 안감 · 배색 부분은 보지 않는다. 체크 무늬 울은 짜임이 도드라질 때만 tweed, 아니면 wool): wool = 매끈한 울 · 정장감 / tweed = 트위드 · 부클 · 체크 짜임 / cotton = 면 트윌 · 캔버스 / denim / nylon = 나일론 · 기능성 / leather / suede /
  fleece / quilted = 퀼팅 · 패딩 / fur = 퍼 · 시어링 / corduroy / knit / other
- wash: clean / washed = 바랜 워싱 · 피그먼트 / distressed = 데미지 · 얼룩 · 코팅
- details: big_pocket = 큰 덧주머니 / belt / patch = 와펜 · 자수 패치 / contrast_collar = 깃만 다른 소재 · 색 / zip_detail = 장식 지퍼 / drawstring = 밑단 · 허리 끈 /
  detachable = 탈부착(후드 · 소매 · 퍼) / fur_trim = 퍼 테두리 / stud / lining_visible = 체크 등 안감이 보임"""
OUTER_S = {"garment": E("blazer", "bomber", "harrington", "trucker", "work", "field", "biker", "windbreaker", "puffer", "fleece", "tweed", "varsity",
                        "shirt_jacket", "vest", "fur", "coat", "other"),
           "collar": E("notched", "shirt", "stand", "rib", "hood", "collarless", "shawl", "other"),
           "closure": E("single", "double", "zip", "snap", "hidden", "toggle", "open"), "length": E("crop", "regular", "half", "long"),
           "fit": E("slim", "regular", "oversized"), "shoulder": E("set_in", "raglan", "drop", "none"),
           "texture": E("wool", "tweed", "cotton", "denim", "nylon", "leather", "suede", "fleece", "quilted", "fur", "corduroy", "knit", "other"),
           "wash": E("clean", "washed", "distressed"),
           "details": M("big_pocket", "belt", "patch", "contrast_collar", "zip_detail", "drawstring", "detachable", "fur_trim", "stud", "lining_visible")}


def _schema(props):
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


KINDS = {"tops": ("상의", TOPS, _schema(TOPS_S)), "knit": ("니트", KNIT, _schema(KNIT_S)),
         "pants": ("바지", PANTS, _schema(PANTS_S)), "outer": ("아우터", OUTER, _schema(OUTER_S))}


def kind_of(list_path) -> str:
    """목록이 놓인 폴더 이름으로 사전을 고른다 — tops_pilot → tops. 맞는 것이 없으면 ''(코트)."""
    name = str(list_path).replace("\\", "/").split("/")[-2] if "/" in str(list_path).replace("\\", "/") else ""
    return next((k for k in KINDS if name.startswith(k)), "")
