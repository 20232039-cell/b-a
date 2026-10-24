"""코트 디테일 사진 판독(2026-12-03) — 라펠 · 어깨 · 여밈 · 질감 같은 무드를 정하는 디테일을 사진으로 읽는다.

손으로만 돈다(.github/workflows/coat-detail.yml). 목록 파일(데이터 저장소)의 상품마다 사진 최대 3장을 받아 배치로 보내고,
끝나면 결과 · 쓴 비용을 목록 옆에 쓴다. 목록 줄에 `lab`(설명 글에 적힌 디테일)이 있으면 항목별로 맞음 · 모름 · 틀림을 센다.
어림 비용이 --max-usd 를 넘으면 보내지 않는다.

    python scripts/coat_detail.py --list data/llm/coat_detail/pilot/items_noimg.jsonl --max-usd 15
"""
from __future__ import annotations
import argparse, base64, io, json, sys, time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import attr_review as ar
import detail_dicts

PRICE = ar.PRICE          # 배치(반값) 기준 $/1M 토큰 (입력, 출력)
SYSTEM = """너는 패션 쇼핑 앱의 코트 디테일 판독자다. 상품 사진(1~3장)을 보고 코트의 디테일을 정해진 값 중에서 고른다.
사진에서 분명히 보이는 것만 답한다. 가려져 있거나 각도 때문에 확신이 없으면 "unsure" 를 고른다 — 추측보다 unsure 가 낫다.
모델이 코트 안에 다른 옷을 입었으면 코트만 본다. 상품명은 참고만 하고, 판정은 사진으로 한다.

값 설명 (사전 v2, 2026-12-05 — 기장은 사이즈표 총장을 쓰므로 여기서는 보조로만 읽는다. 포켓 · 로브는 사진으로 가르기 어려워 뺐다)
- garment(이 옷이 정말 코트인가): coat = 코트(트렌치 · 발마칸 · 맥 · 더플 · 피코트 포함) / blazer_jacket = 블레이저 · 자켓 · 점퍼에 가까움(짧고 재킷 구조) /
  fur_shearling = 퍼 자켓 · 무스탕에 가까움 / other = 그 밖(가디건 · 베스트 · 케이프 등)
- lapel(깃): notched = 윗깃과 라펠 사이가 V 자로 파인 테일러드 깃 / peaked = 라펠 끝이 위로 뾰족하게 솟은 깃 / shawl = 끊김 없이 둥글게 이어진 숄칼라 /
  balmacaan = 아래로 접혀 내려온 작은 셔츠형 깃(발마칸 · 맥코트형). 깃 끝이 아래를 향하고 깃과 몸판 사이에 접힌 선이 보인다. 윗단추를 잠가 세워 입었어도 접힌 깃이면 이것 /
  stand = 접히지 않고 띠처럼 목을 따라 서 있는 깃(스탠드 칼라 · 하이넥 · 퍼널넥). 접힌 선이 없다 /
  collarless = 깃 없음(노카라) / hood = 후드 / other = 그 밖(퍼 칼라 · 와이드 셔츠 칼라 등)
  balmacaan 과 stand 가 헷갈리면: 깃이 접혀 겹쳐 있는가(balmacaan) 한 겹으로 서 있는가(stand)를 본다. 사진으로 가를 수 없으면 unsure.
- shoulder(어깨 · 소매 달림): set_in = 어깨 끝에서 둥글게 소매가 달린 일반 소매 / raglan = 목 부근에서 겨드랑이로 사선 봉제선이 내려가는 래글런 /
  drop = 소매 봉제선이 어깨 끝보다 팔 쪽으로 처진 드롭숄더
- shoulder_pad: yes = 어깨가 각지고 평평하게 서 있어 패드가 든 것으로 보임 / no = 어깨가 자연스럽게 흘러내림
- closure(여밈 — 무엇으로 잠그는가만 본다. 벨트가 있어도 단추가 보이면 단추 기준): single = 단추 한 줄 / double = 단추 두 줄(더블 브레스티드) /
  hidden = 앞단추가 덮여 보이지 않는 히든 여밈 / toggle = 떡볶이 단추(토글) / zip = 지퍼 / snap = 똑딱이 /
  belt_only = 단추 · 지퍼 없이 벨트로만 묶음 / open = 여밈 없이 열어 입는 형
- belt: yes = 허리 벨트가 있음(달려 있거나 함께 나옴)
- length(기장, 모델 착용 기준): half = 엉덩이~허벅지 / knee = 무릎 언저리 / long = 무릎 아래~종아리 / maxi = 발목 가까이
- texture(겉감 표면): smooth = 매끈한 울 · 캐시미어 · 개버딘 / hairy = 털이 일어난 헤어리 · 알파카 · 모헤어 · 셰기 / boucle = 부클(곱슬 고리) /
  tweed_herringbone = 트위드 · 헤링본 · 체크 짜임 / cotton_coated = 면 개버딘 · 코팅(트렌치 · 맥코트) / leather_suede = 가죽 · 스웨이드 /
  shearling_fur = 무스탕 · 퍼 / quilted = 퀼팅 · 패딩 / other"""
E = lambda *v: {"type": "string", "enum": list(v) + ["unsure"]}
SCHEMA = {"type": "object", "additionalProperties": False,
  "required": ["garment", "lapel", "shoulder", "shoulder_pad", "closure", "belt", "length", "texture"],
  "properties": {"garment": E("coat", "blazer_jacket", "fur_shearling", "other"),
    "lapel": E("notched", "peaked", "shawl", "balmacaan", "stand", "collarless", "hood", "other"),
    "shoulder": E("set_in", "raglan", "drop"), "shoulder_pad": E("yes", "no"),
    "closure": E("single", "double", "hidden", "toggle", "zip", "snap", "belt_only", "open"), "belt": E("yes", "no"),
    "length": E("half", "knee", "long", "maxi"),
    "texture": E("smooth", "hairy", "boucle", "tweed_herringbone", "cotton_coated", "leather_suede", "shearling_fur", "quilted", "other")}}


def params(model, effort, name, imgs, kind=""):
    # kind — 품목별 사전(detail_dicts.KINDS). 비면 코트 사전.
    label, system, schema = detail_dicts.KINDS[kind] if kind else ("코트", SYSTEM, SCHEMA)
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}} for b in imgs]
    content.append({"type": "text", "text": f"상품명: {name}\n위 사진의 {label} 디테일을 판독해 JSON 으로 답하라."})
    return {"model": model, "max_tokens": 4000, "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}},
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": content}]}


# ── 다른 회사 모델(이름이 claude 로 시작하지 않는 것) — 같은 사전 · 같은 사진을 배치로 보낸다 ──────────
OAI = "https://api.openai.com/v1"
# 배치 단가(달러 / 100만 토큰): 입력 · 출력 · 캐시된 입력 — 공식 가격표 2026-12-31
OAI_PRICE = {"gpt-6.3-astra": (4.0, 20.0, 0.2), "gpt-6.2-astra": (4.0, 20.0, 0.2), "gpt-6.2-sol": (1.0, 5.0, 0.05),
             "gpt-6.1-sol": (1.0, 5.0, 0.05), "gpt-6.1-terra": (0.5, 2.5, 0.025)}


def is_oai(model) -> bool:
    return not model.startswith("claude")


def oai_body(model, effort, name, imgs, kind=""):
    label, system, schema = detail_dicts.KINDS[kind] if kind else ("코트", SYSTEM, SCHEMA)
    content = [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b, "detail": "high"}} for b in imgs]
    content.append({"type": "text", "text": f"상품명: {name}\n위 사진의 {label} 디테일을 판독해 JSON 으로 답하라."})
    return {"model": model, "reasoning_effort": effort,
            "response_format": {"type": "json_schema", "json_schema": {"name": "detail", "strict": True, "schema": schema}},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}


def oai_cost(model, use) -> float:
    pin, pout, pc = OAI_PRICE[model]
    return ((use["in"] - use["cache_read"]) * pin + use["cache_read"] * pc + use["out"] * pout) / 1e6


def oai_get(api, url, tries=8):
    for i in range(tries):
        try:
            r = api.get(url, timeout=300); r.raise_for_status(); return r
        except Exception as e:
            print(f"  다시 시도 {i + 1}: {type(e).__name__}", flush=True); time.sleep(min(300, 15 * 2 ** i))
    raise RuntimeError(f"{url} 를 못 받았다")


def oai_parse(lines):
    """배치 결과 줄 → ({cid: 결과}, 토큰 합계). 결과 모양은 Claude 판과 같다(type · out · raw · err)."""
    res, use = {}, Counter()
    for l in lines:
        if not l.strip():
            continue
        o = json.loads(l); resp = o.get("response") or {}; row = {"cid": o["custom_id"]}
        if resp.get("status_code") == 200:
            bd = resp["body"]; u = bd.get("usage") or {}
            use["in"] += u.get("prompt_tokens", 0); use["out"] += u.get("completion_tokens", 0)
            use["cache_read"] += (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            ch = (bd.get("choices") or [{}])[0]; txt = (ch.get("message") or {}).get("content") or ""
            row["type"] = "succeeded"; row["stop"] = ch.get("finish_reason")
            try:
                row["out"] = json.loads(txt)
            except Exception:
                row["raw"] = txt[:500]
        else:
            row["type"] = "errored"; row["err"] = json.dumps(o.get("error") or resp.get("body"), ensure_ascii=False)[:300]
        res[row["cid"]] = row
    return res, use


def oai_run(args, reqs, kind, stem):
    """보내고 · 기다리고 · 받는다. (결과, 토큰 합계, 배치 id 들) — 시간이 다 되면 None."""
    import os, requests
    api = requests.Session(); api.headers["Authorization"] = f"Bearer {os.environ['OPENAI_API_KEY']}"
    bids = []
    for part in chunks(reqs, max_bytes=140_000_000, max_n=5000):   # 입력 파일 200MB · 요청 5만 개 한도
        body = "\n".join(json.dumps({"custom_id": it["cid"], "method": "POST", "url": "/v1/chat/completions",
                                     "body": oai_body(args.model, args.effort, it["name"], im, kind)}, ensure_ascii=False) for it, im in part)
        f = api.post(f"{OAI}/files", files={"file": ("b.jsonl", body.encode())}, data={"purpose": "batch"}, timeout=900)
        if f.status_code >= 400:
            print("파일 올리기 실패", f.status_code, f.text[:300]); f.raise_for_status()
        b = api.post(f"{OAI}/batches", json={"input_file_id": f.json()["id"], "endpoint": "/v1/chat/completions", "completion_window": "24h"}, timeout=120)
        if b.status_code >= 400:
            print("배치 만들기 실패", b.status_code, b.text[:300]); b.raise_for_status()
        bids.append(b.json()["id"]); print("배치", bids[-1], len(part), flush=True)
    Path(f"{stem}.batch.json").write_text(json.dumps({"batches": bids, "model": args.model, "effort": args.effort, "n": len(reqs)}) + "\n")
    deadline = time.time() + args.hours * 3600
    while True:
        st = [oai_get(api, f"{OAI}/batches/{x}").json() for x in bids]
        if all(s.get("status") in ("completed", "failed", "expired", "cancelled") for s in st):
            break
        if time.time() > deadline:
            print("기다릴 시간이 다 됐다 — 배치는 그대로 두고 끝낸다"); return None
        print("  " + " · ".join(f"{s.get('status')} {(s.get('request_counts') or {}).get('completed')}" for s in st), flush=True)
        time.sleep(60)
    res, use = {}, Counter()
    for s in st:
        if s.get("status") != "completed":
            print(f"배치 {s['id']} {s.get('status')} — {json.dumps(s.get('errors'), ensure_ascii=False)[:300]}")
        for key in ("output_file_id", "error_file_id"):
            if s.get(key):
                r, u = oai_parse(oai_get(api, f"{OAI}/files/{s[key]}/content").text.splitlines())
                res.update(r); use.update(u)
    return res, use, bids


def chunks(reqs, max_bytes=150_000_000, max_n=800):
    """배치 하나는 256MB 를 못 넘는다 — 사진(base64) 크기를 더해 가며 150MB · 800개 안에서 끊는다.
    개수로만 끊었더니 사진이 큰 품목(니트 4,587벌 · 사진 12,077장)에서 첫 배치가 413 으로 거절됐다(2026-12-31)."""
    part, size = [], 0
    for it, im in reqs:
        n = sum(len(x) for x in im) + 4000
        if part and (size + n > max_bytes or len(part) >= max_n):
            yield part
            part, size = [], 0
        part.append((it, im)); size += n
    if part:
        yield part


def grade(items, res):
    tot, conf = defaultdict(Counter), defaultdict(Counter)
    for it in items:
        out = (res.get(it["cid"]) or {}).get("out")
        if not out:
            continue
        for a, want in (it.get("lab") or {}).items():
            got = out.get(a)
            tot[(a, want)]["맞음" if got == want else ("모름" if got == "unsure" else "틀림")] += 1
            conf[(a, want)][got] += 1
    rows = []
    for (a, w), c in sorted(tot.items()):
        dec = c["맞음"] + c["틀림"]
        rows.append({"item": a, "want": w, "n": sum(c.values()), "ok": c["맞음"], "unsure": c["모름"], "wrong": c["틀림"],
                     "acc_decided": round(c["맞음"] / dec, 3) if dec else None,
                     "wrong_as": {g: k for g, k in conf[(a, w)].most_common() if g not in (w, "unsure")}})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", required=True)
    ap.add_argument("--model", default=ar.MODEL)
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--max-usd", type=float, default=15.0)
    ap.add_argument("--name", default="")
    ap.add_argument("--hours", type=float, default=4.5)
    args = ap.parse_args()
    # 목록 · 모델을 쉼표로 여러 개 주면 한꺼번에 보내고 함께 기다린다 — 하나씩 보내면 배치 대기 시간이 판 수만큼 쌓인다(2026-12-31).
    lists = [x.strip() for x in args.list.split(",") if x.strip()]
    models = [x.strip() for x in args.model.split(",") if x.strip()]
    if len(lists) * len(models) == 1:
        return run_one(args)
    jobs = [argparse.Namespace(**{**vars(args), "list": l, "model": m,
                                  "name": args.name if len(models) == 1 else "_".join(x for x in (args.name, m.split("-")[-1]) if x)})
            for l in lists for m in models]
    with ThreadPoolExecutor(len(jobs)) as ex:
        rcs = list(ex.map(run_safe, jobs))
    print("판별 결과", dict(zip([f"{j.list.split('/')[-2]}·{j.model}" for j in jobs], rcs)))
    return max(rcs)


def run_safe(args):
    try:
        return run_one(args) or 0
    except Exception as e:      # 한 판이 죽어도 나머지 판의 결과는 받는다
        print(f"[{args.list} · {args.model}] 예외: {e!r}", flush=True)
        return 1


def run_one(args):
    lp = ar.ROOT / args.list
    items = [json.loads(l) for l in lp.open(encoding="utf-8")]
    kind = detail_dicts.kind_of(args.list)
    schema = detail_dicts.KINDS[kind][2] if kind else SCHEMA
    print(f"사전: {kind or 'coat'}", flush=True)
    rows = ar.load_csv(); byu = {r["source_url"]: r for r in rows}
    gal, shp = ar.crawl_gallery(), ar.gallery_shapes()
    import requests
    sess = requests.Session(); sess.headers["User-Agent"] = "Mozilla/5.0"
    ar.IMG_SIDE = 1024                                    # 라펠 · 봉제선을 보려면 속성 판독(768)보다 크게
    def imgs(it):
        r = byu.get(it["u"])
        return it["cid"], (ar.images_for(r, gal, shp, sess)[:3] if r else [])
    got = dict(ThreadPoolExecutor(16).map(imgs, items))
    reqs = [(it, got[it["cid"]]) for it in items if got.get(it["cid"])]
    print(f"목록 {len(items)}벌 · 사진 받은 {len(reqs)}벌 · 사진 {sum(len(i) for _, i in reqs)}장", flush=True)
    oai = is_oai(args.model)
    if oai and args.model not in OAI_PRICE:
        print(f"단가를 모르는 모델: {args.model}"); return 1
    pin, pout = OAI_PRICE[args.model][:2] if oai else PRICE.get(args.model, PRICE[ar.MODEL])
    est = len(reqs) * (sum(len(i) for _, i in reqs) / len(reqs) * 1500 + 1800 + 1500 * pout / pin) * pin / 1e6
    print(f"비용 어림 ${est:.2f} (상한 ${args.max_usd})", flush=True)
    if est > args.max_usd:
        print("어림 비용이 상한을 넘어 보내지 않는다"); return 1
    stem = lp.parent / f"{lp.stem.replace('items_noimg', 'result')}{('_' + args.name) if args.name else ''}"
    if oai:
        got3 = oai_run(args, reqs, kind, stem)
        if got3 is None:
            return 1
        res, use, bids = got3
        cost = oai_cost(args.model, use)
        return finish(args, items, res, use, bids, cost, stem, kind, schema)
    import anthropic
    from anthropic.types.messages.batch_create_params import Request
    client = anthropic.Anthropic()
    bids = []
    for part in chunks(reqs):
        b = client.messages.batches.create(requests=[Request(custom_id=it["cid"], params=params(args.model, args.effort, it["name"], im, kind)) for it, im in part])
        bids.append(b.id); print("배치", b.id, len(part), flush=True)
    Path(f"{stem}.batch.json").write_text(json.dumps({"batches": bids, "model": args.model, "effort": args.effort, "n": len(reqs)}) + "\n")
    deadline = time.time() + args.hours * 3600
    while True:
        bs = [client.messages.batches.retrieve(x) for x in bids]
        if all(b.processing_status == "ended" for b in bs):
            break
        if time.time() > deadline:
            print("기다릴 시간이 다 됐다 — 배치는 그대로 두고 끝낸다"); return 1
        print(f"  끝 {sum(b.request_counts.succeeded for b in bs)} · 처리 중 {sum(b.request_counts.processing for b in bs)}", flush=True)
        time.sleep(60)
    res, use = {}, Counter()
    for r in (x for bid in bids for x in client.messages.batches.results(bid)):
        o = {"cid": r.custom_id, "type": r.result.type}
        if r.result.type == "succeeded":
            m = r.result.message; u = m.usage
            use["in"] += u.input_tokens; use["out"] += u.output_tokens
            use["cache_read"] += u.cache_read_input_tokens or 0; use["cache_write"] += u.cache_creation_input_tokens or 0
            txt = next((x.text for x in m.content if x.type == "text"), "")
            o["stop"] = m.stop_reason
            try:
                o["out"] = json.loads(txt)
            except Exception:
                o["raw"] = txt[:500]
        else:
            o["err"] = str(getattr(r.result, "error", ""))[:300]
        res[r.custom_id] = o
    cost = (use["in"] * pin + use["out"] * pout + use["cache_read"] * pin * 0.1 + use["cache_write"] * pin * 1.25) / 1e6
    return finish(args, items, res, use, bids, cost, stem, kind, schema)


def finish(args, items, res, use, bids, cost, stem, kind, schema):
    with open(f"{stem}.jsonl", "w", encoding="utf-8") as f:
        for it in items:
            if it["cid"] in res:
                f.write(json.dumps({**res[it["cid"]], "u": it["u"]}, ensure_ascii=False) + "\n")
    ok = [o for o in res.values() if o.get("out")]
    summ = {"batches": bids, "model": args.model, "effort": args.effort, "n": len(res), "succeeded": len(ok),
            "usage": dict(use), "usd": round(cost, 2), "usd_per_item": round(cost / max(1, len(res)), 4),
            "grade": grade(items, res),
            "kind": kind or "coat",
            "dist": {a: dict(Counter(v for o in ok for v in (o["out"].get(a) if isinstance(o["out"].get(a), list) else [o["out"].get(a)])).most_common())
                     for a in schema["required"]}}
    Path(f"{stem}.summary.json").write_text(json.dumps(summ, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"끝 · 성공 {len(ok)}/{len(res)} · 쓴 비용 ${cost:.2f}")
    for g in summ["grade"]:
        print(f"  {g['item']:12s} {g['want']:11s} {g['n']:3d}벌 맞음 {g['ok']:3d} 모름 {g['unsure']:3d} 틀림 {g['wrong']:3d} · 확정 정확도 {g['acc_decided']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
