"""모든 LLM 호출이 지나는 단 한 곳. live는 ollama를 부르고 응답을 캐시에 쓰며, replay는 캐시만 읽는다."""
import hashlib
import json
import urllib.request


class ReplayMiss(Exception):
    """replay에서 캐시에 없는 프롬프트를 만남 — 호출하지 않고 멈춘다."""


def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def shape_errors(obj, schema, path="$"):
    """ollama에 넘긴 것과 같은 JSON 스키마(object·array·maxItems·string·enum만)로 응답을 다시 검사한다."""
    t = schema["type"]
    if t == "object":
        if not isinstance(obj, dict):
            return [f"{path}: object 아님"]
        errs = [f"{path}.{k}: 없음" for k in schema["required"] if k not in obj]
        for k, sub in schema["properties"].items():
            if k in obj:
                errs += shape_errors(obj[k], sub, f"{path}.{k}")
        return errs
    if t == "array":
        if not isinstance(obj, list):
            return [f"{path}: array 아님"]
        errs = [f"{path}: {schema['maxItems']}개 초과"] if len(obj) > schema.get("maxItems", len(obj)) else []
        return errs + [e for i, v in enumerate(obj) for e in shape_errors(v, schema["items"], f"{path}[{i}]")]
    if not isinstance(obj, str):
        return [f"{path}: string 아님"]
    return [f"{path}: 허용 목록에 없는 값 {obj}"] if "enum" in schema and obj not in schema["enum"] else []


def _ask(ctx, messages, schema):
    """프롬프트 하나 → (prompt_sha256, 응답 글). 캐시 키는 모델·메시지·스키마·설정 전부의 해시다."""
    req = {"model": ctx["cfg"]["model"], "messages": messages, "format": schema,
           "options": ctx["cfg"]["options"], "stream": False}
    key = sha256(json.dumps(req, ensure_ascii=False, sort_keys=True))
    path = ctx["cache_dir"] / f"{key}.json"
    if ctx["mode"] == "replay":
        if not path.exists():
            raise ReplayMiss(key)
        return key, json.loads(path.read_text(encoding="utf-8"))["response"]
    http = urllib.request.Request(ctx["cfg"]["host"] + "/api/chat", data=json.dumps(req).encode("utf-8"),
                                  headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(http, timeout=ctx["cfg"]["timeout_s"]) as f:
        text = json.loads(f.read())["message"]["content"]
    ctx["cache_dir"].mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"prompt_sha256": key, "request": req, "response": text},
                               ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                    encoding="utf-8", newline="\n")
    return key, text


def call_llm(ctx, call_id, purpose, messages, schema, retrieved_ids):
    """호출 → 스키마 검사 → 어긋나면 오류를 알려 다시 묻기. 통과한 응답(dict)이나 None을 돌려준다.

    temperature 0에서는 같은 프롬프트를 다시 보내도 같은 답이 오므로, 재시도는 앞 응답과
    오류를 덧붙인 새 프롬프트로 보낸다. 이 프롬프트도 캐시되어 replay가 같은 길을 그대로 밟는다.
    """
    for attempt in range(ctx["cfg"]["max_retries"] + 1):
        cid = call_id if attempt == 0 else f"{call_id}-r{attempt}"
        key, text = _ask(ctx, messages, schema)
        try:
            obj = json.loads(text)
            errs = shape_errors(obj, schema)
        except json.JSONDecodeError as e:
            obj, errs = None, [f"JSON 아님: {e}"]
        ctx["log"].append({
            "call_id": cid, "prompt_sha256": key, "retrieved_ids": retrieved_ids,
            "response_sha256": sha256(text), "mode": ctx["mode"], "operator": ctx["cfg"]["operator"],
            "purpose": purpose, "model": ctx["cfg"]["model"], "params": ctx["cfg"]["options"],
            "schema_ok": not errs, "schema_errors": errs[:5],
        })
        if not errs:
            return cid, obj
        messages = messages + [{"role": "assistant", "content": text},
                               {"role": "user", "content": "응답이 스키마에 맞지 않습니다: " + "; ".join(errs[:5])
                                + ". 같은 스키마로 JSON만 다시 답하세요."}]
    return None, None
