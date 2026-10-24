"""「비슷한 옷」 사진 채점(2026-12-05) — 기준 옷 1벌과 후보 여러 벌의 대표 사진을 보고 후보마다 0~3점.

사람 검수(data/eval/coat_review)와 같은 조건이다: 기준 옷 · 후보 모두 대표 사진 한 장, 브랜드 · 상품명은 주지 않는다.
채점 기준(지시문)은 데이터 저장소의 글 파일로 받는다 — 품목마다 사람이 정한 기준이 달라서 코드에 박지 않는다.
손으로만 돈다(.github/workflows/sim-judge.yml). 어림 비용이 --max-usd 를 넘으면 보내지 않는다.

    python scripts/sim_judge.py --list data/eval/coat_review/judge_items.jsonl --prompt data/eval/coat_review/judge_prompt_v2.md --name v2

목록 한 줄: {"aid": 기준 상품 id, "cands": [후보 상품 id, …]}   결과: 목록 옆 judge_<name>.jsonl — {"aid", "g": {후보 id: 점수}, "unclear": [후보 id]}
"""
from __future__ import annotations
import argparse, json, sys, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import attr_review as ar

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["grades", "unclear"],
          "properties": {"grades": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["k", "s"],
                                                               "properties": {"k": {"type": "string"}, "s": {"type": "integer", "enum": [0, 1, 2, 3]}}}},
                         "unclear": {"type": "array", "items": {"type": "string"}}}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--model", default=ar.MODEL)
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--max-usd", type=float, default=10.0)
    ap.add_argument("--name", default="judge")
    ap.add_argument("--hours", type=float, default=4.5)
    ap.add_argument("--lengths", action="store_true", help="사진 옆에 사이즈표 총장(cm)을 적어 준다 — 평면 사진으로는 기장을 못 가르는 것을 메운다")
    args = ap.parse_args()
    lp = ar.ROOT / args.list
    items = [json.loads(l) for l in lp.open(encoding="utf-8")]
    system = (ar.ROOT / args.prompt).read_text(encoding="utf-8")
    byid = {f'{r["brand_slug"]}-{r["product_no"]}': r for r in ar.load_csv()}
    import requests
    sess = requests.Session(); sess.headers["User-Agent"] = "Mozilla/5.0"
    tl = {}
    if args.lengths:
        import statistics
        sz = json.loads((ar.DATA / "product_sizes.json").read_text(encoding="utf-8"))
        for p_, r in byid.items():
            v = [x for x in (((sz.get(r["source_url"]) or {}).get("sizes") or {}).get("총장") or []) if isinstance(x, (int, float)) and 30 < x < 170]
            if v:
                tl[p_] = statistics.median(v)
        del sz
    lab = lambda p_: f" (총장 {tl[p_]:.0f}cm)" if p_ in tl else (" (총장 모름)" if args.lengths else "")
    need = sorted({p for it in items for p in [it["aid"]] + it["cands"] if p in byid})
    img = dict(zip(need, ThreadPoolExecutor(16).map(lambda p: ar.fetch_img(byid[p]["image_url"], sess), need)))
    reqs = []
    for n, it in enumerate(items):
        if not img.get(it["aid"]):
            continue
        cs = [c for c in it["cands"] if img.get(c)]
        if not cs:
            continue
        pic = lambda b: {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b}}
        content = [{"type": "text", "text": "기준 옷" + lab(it["aid"])}, pic(img[it["aid"]])]
        keys = {}
        for k, c in enumerate(cs, 1):
            key = f"k{k:02d}"; keys[key] = c
            content += [{"type": "text", "text": f"후보 {key}" + lab(c)}, pic(img[c])]
        content.append({"type": "text", "text": f"후보 {len(cs)}벌을 모두 채점해 JSON 으로 답하라. k 는 후보 이름(k01 …), s 는 점수."})
        reqs.append((f"a{n:05d}", it["aid"], keys, content))
    pin, pout = ar.PRICE.get(args.model, ar.PRICE[ar.MODEL])
    est = sum((len(c) // 2) * 1100 + 2500 for *_, c in reqs) * pin / 1e6 + len(reqs) * 3000 * pout / 1e6
    print(f"기준 옷 {len(reqs)}/{len(items)} · 후보 {sum(len(k) for _, _, k, _ in reqs)} · 비용 어림 ${est:.2f} (상한 ${args.max_usd})", flush=True)
    if est > args.max_usd:
        print("어림 비용이 상한을 넘어 보내지 않는다"); return 1
    import anthropic
    from anthropic.types.messages.batch_create_params import Request
    client = anthropic.Anthropic()
    mk = lambda content: {"model": args.model, "max_tokens": 6000, "output_config": {"effort": args.effort, "format": {"type": "json_schema", "schema": SCHEMA}},
                          "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}], "messages": [{"role": "user", "content": content}]}
    bids = []
    for k in range(0, len(reqs), 150):                    # 요청 하나에 사진이 열세 장 안팎(1MB 가까이) — 배치 256MB 아래로 나눈다
        b = client.messages.batches.create(requests=[Request(custom_id=cid, params=mk(content)) for cid, _, _, content in reqs[k:k + 150]])
        bids.append(b.id); print("배치", b.id, flush=True)
    deadline = time.time() + args.hours * 3600
    while True:
        bs = [client.messages.batches.retrieve(x) for x in bids]
        if all(b.processing_status == "ended" for b in bs):
            break
        if time.time() > deadline:
            print("기다릴 시간이 다 됐다 — 배치는 그대로 두고 끝낸다"); return 1
        print(f"  끝 {sum(b.request_counts.succeeded for b in bs)} · 처리 중 {sum(b.request_counts.processing for b in bs)}", flush=True)
        time.sleep(60)
    meta = {cid: (aid, keys) for cid, aid, keys, _ in reqs}
    use = Counter(); out = []; bad = 0
    for r in (x for bid in bids for x in client.messages.batches.results(bid)):
        aid, keys = meta[r.custom_id]
        if r.result.type != "succeeded":
            bad += 1; continue
        m = r.result.message; u = m.usage
        use["in"] += u.input_tokens; use["out"] += u.output_tokens
        use["cache_read"] += u.cache_read_input_tokens or 0; use["cache_write"] += u.cache_creation_input_tokens or 0
        try:
            o = json.loads(next(x.text for x in m.content if x.type == "text"))
        except Exception:
            bad += 1; continue
        unclear = {k for k in o.get("unclear", []) if k in keys}
        out.append({"aid": aid, "model": args.model, "effort": args.effort,
                    "g": {keys[x["k"]]: x["s"] for x in o.get("grades", []) if x.get("k") in keys and x["k"] not in unclear},
                    "unclear": [keys[k] for k in sorted(unclear)]})
    cost = (use["in"] * pin + use["out"] * pout + use["cache_read"] * pin * 0.1 + use["cache_write"] * pin * 1.25) / 1e6
    stem = lp.parent / f"judge_{args.name}"
    with open(f"{stem}.jsonl", "w", encoding="utf-8") as f:
        for o in out:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
    Path(f"{stem}.summary.json").write_text(json.dumps({"batches": bids, "model": args.model, "effort": args.effort, "prompt": args.prompt,
                                                         "n": len(reqs), "succeeded": len(out), "failed": bad, "usage": dict(use), "usd": round(cost, 2),
                                                         "dist": dict(Counter(v for o in out for v in o["g"].values()))}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"끝 · 성공 {len(out)}/{len(reqs)} · 쓴 비용 ${cost:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
