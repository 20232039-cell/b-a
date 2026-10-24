"""품목별 디테일 사전 — 구조화 출력이 받는 꼴인지, 설명에 값이 빠짐없이 적혔는지, 목록 경로로 사전을 고르는지."""
import pytest

import coat_detail
import detail_dicts as dd


@pytest.mark.parametrize("kind", sorted(dd.KINDS))
def test_schema_shape_and_every_value_is_explained(kind):
    _, system, schema = dd.KINDS[kind]
    assert schema["additionalProperties"] is False and schema["required"] == list(schema["properties"])
    for name, prop in schema["properties"].items():
        assert f"- {name}" in system
        values = prop["enum"] if prop["type"] == "string" else prop["items"]["enum"]
        assert len(values) == len(set(values))
        if prop["type"] == "string":
            assert values[-1] == "unsure"
        for v in values:
            assert v == "unsure" or v in system, (kind, name, v)


@pytest.mark.parametrize("path,kind", [
    ("data/llm/coat_detail/tops_pilot/items_noimg.jsonl", "tops"), ("data/llm/coat_detail/knit_full/items_noimg.jsonl", "knit"),
    ("data/llm/coat_detail/pants_pilot/items_noimg.jsonl", "pants"), ("data/llm/coat_detail/outer_pilot/items_noimg.jsonl", "outer"),
    ("data/llm/coat_detail/pilot/items_noimg.jsonl", ""), ("data/llm/coat_detail/full/items_noimg.jsonl", ""), ("items.jsonl", "")])
def test_kind_from_list_folder(path, kind):
    assert dd.kind_of(path) == kind


def test_params_use_the_kind_dictionary_and_coat_stays_default():
    coat = coat_detail.params("m", "medium", "코트", ["x"])
    assert coat["system"][0]["text"] == coat_detail.SYSTEM and coat["output_config"]["format"]["schema"] is coat_detail.SCHEMA
    knit = coat_detail.params("m", "medium", "니트", ["x"], "knit")
    assert knit["system"][0]["text"] == dd.KNIT and "gauge" in knit["output_config"]["format"]["schema"]["properties"]
    assert "니트 디테일" in knit["messages"][0]["content"][-1]["text"]


def test_batches_are_cut_by_photo_bytes_and_count():
    reqs = [({"cid": str(i)}, ["x" * 60_000_000]) for i in range(5)] + [({"cid": "s%d" % i}, ["x"]) for i in range(900)]
    parts = list(coat_detail.chunks(reqs))
    assert [c for p in parts for c, _ in p] == [c for c, _ in reqs]
    assert all(sum(len(x) for _, im in p for x in im) <= 150_000_000 and len(p) <= 800 for p in parts)
    assert len(parts[0]) == 2 and len(parts) == 4


def test_other_vendor_request_uses_same_dictionary_and_strict_schema():
    for kind in ("", "tops", "knit", "pants", "outer"):
        b = coat_detail.oai_body("gpt-6.3-astra", "medium", "테스트 옷", ["AAAA", "BBBB"], kind)
        sc = b["response_format"]["json_schema"]
        assert sc["strict"] is True and sc["schema"]["additionalProperties"] is False
        assert sorted(sc["schema"]["required"]) == sorted(sc["schema"]["properties"])          # strict 는 모든 칸이 필수여야 한다
        assert b["messages"][0]["role"] == "system" and len(b["messages"][0]["content"]) > 500
        imgs = [c for c in b["messages"][1]["content"] if c["type"] == "image_url"]
        assert len(imgs) == 2 and imgs[0]["image_url"]["url"].startswith("data:image/jpeg;base64,AAAA")
    assert coat_detail.is_oai("gpt-6.3-astra") and not coat_detail.is_oai("claude-opus-5-5")


def test_other_vendor_results_parse_to_the_same_shape_and_cost():
    import json
    ok = {"custom_id": "a", "response": {"status_code": 200, "body": {"usage": {"prompt_tokens": 1000, "completion_tokens": 100, "prompt_tokens_details": {"cached_tokens": 400}},
          "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({"garment": "tee"})}}]}}}
    bad = {"custom_id": "b", "response": {"status_code": 400, "body": {"error": {"message": "x"}}}}
    junk = {"custom_id": "c", "response": {"status_code": 200, "body": {"usage": {}, "choices": [{"message": {"content": "not json"}}]}}}
    res, use = coat_detail.oai_parse([json.dumps(ok), "", json.dumps(bad), json.dumps(junk)])
    assert res["a"]["out"] == {"garment": "tee"} and res["a"]["type"] == "succeeded"
    assert res["b"]["type"] == "errored" and "out" not in res["b"] and res["c"]["raw"] == "not json"
    assert dict(use) == {"in": 1000, "out": 100, "cache_read": 400}
    assert abs(coat_detail.oai_cost("gpt-6.3-astra", use) - (600 * 4 + 400 * 0.2 + 100 * 20) / 1e6) < 1e-12


def test_many_lists_and_models_run_together(monkeypatch):
    import sys
    seen = []
    monkeypatch.setattr(coat_detail, "run_one", lambda a: seen.append((a.list, a.model, a.name)) or (1 if "pants" in a.list else 0))
    monkeypatch.setattr(sys, "argv", ["x", "--list", "d/tops_pilot/i.jsonl, d/pants_pilot/i.jsonl", "--model", "gpt-6.3-astra,gpt-6.2-sol", "--name", "t"])
    assert coat_detail.main() == 1
    assert sorted(seen) == [("d/pants_pilot/i.jsonl", "gpt-6.2-sol", "t_sol"), ("d/pants_pilot/i.jsonl", "gpt-6.3-astra", "t_astra"),
                            ("d/tops_pilot/i.jsonl", "gpt-6.2-sol", "t_sol"), ("d/tops_pilot/i.jsonl", "gpt-6.3-astra", "t_astra")]
    seen.clear()
    monkeypatch.setattr(sys, "argv", ["x", "--list", "d/tops_pilot/i.jsonl"])
    assert coat_detail.main() == 0 and seen == [("d/tops_pilot/i.jsonl", coat_detail.ar.MODEL, "")]
