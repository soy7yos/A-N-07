"""SRS를 근거로 논리 아키텍처(기능 FN-·구성요소 LC-·연결)를 LLM으로 만들고, 인용을 코드로 검사한다."""
import argparse
import json
import sys
from pathlib import Path

import yaml

from avagent.llm import ReplayMiss, call_llm
from avspec.search import read_jsonl, search

STR_LIST = {"type": "array", "items": {"type": "string"}, "maxItems": 5}


def id_list(allowed, max_items):
    # 구조화 출력의 enum으로 ID 칸에는 목록 안의 값만 쓰게 한다 — 첫 시험에서 7B 모델이
    # "[srs:SRS-008]"처럼 괄호째 적거나 "S009"로 잘못 적어 기능이 전부 거부됐다(3단계 측정).
    # maxItems는 같은 ID를 끝없이 되풀이하다 출력 한도에서 잘리는 것을 막는다(live 1회차 26호출 중 12건)
    return {"type": "array", "items": {"type": "string", "enum": sorted(allowed)}, "maxItems": max_items}


def fn_schema(chunk_ids, srs_ids):
    return {"type": "object", "required": ["functions"], "properties": {"functions": {"type": "array", "items": {
        "type": "object", "required": ["name", "req_ids", "inputs", "outputs", "evidence_chunks"],
        "properties": {"name": {"type": "string"}, "req_ids": id_list(srs_ids, 3), "inputs": STR_LIST,
                       "outputs": STR_LIST, "evidence_chunks": id_list(chunk_ids, 4)}}}}}


def lc_schema(fn_ids, msg_ids):
    comp = {"type": "object", "required": ["name", "function_ids", "produces", "consumes"],
            "properties": {"name": {"type": "string"}, "function_ids": id_list(fn_ids, len(fn_ids)),
                           "produces": id_list(msg_ids, len(msg_ids)),
                           "consumes": id_list(msg_ids, len(msg_ids))}}
    return {"type": "object", "required": ["components"],
            "properties": {"components": {"type": "array", "items": comp, "maxItems": 6}}}


FN_SYSTEM = ("당신은 소형 로켓 비행 제어 소프트웨어의 아키텍트입니다. 주어진 청크만 근거로, 상위 요구사항을 "
             "실현하는 논리 기능을 제안하세요. 기능 하나는 SRS 1~3건을 묶고, 청크에 나온 SRS가 모두 어느 "
             "기능엔가 인용되게 합니다. req_ids에는 SRS ID를, evidence_chunks에는 그 SRS가 담긴 청크의 "
             "chunk_id를 적습니다. name은 짧은 한국어, inputs·outputs는 메시지 ID나 내부 데이터 이름입니다. "
             "JSON만 답하세요.")
LC_SYSTEM = ("당신은 소형 로켓 비행 제어 소프트웨어의 아키텍트입니다. 주어진 기능들을 역할이 비슷한 것끼리 "
             "3~6개의 논리 구성요소로 묶으세요. 모든 기능이 정확히 한 구성요소에 들어가야 하고, "
             "구성요소마다 기능이 하나 이상 있어야 합니다. "
             "function_ids에는 FN- ID를, produces·consumes에는 그 구성요소가 내보내거나 받는 메시지 ID를 "
             "목록에 있는 것만 적습니다. name은 짧은 한국어입니다. JSON만 답하세요.")


def chunk_lines(ids, by_id):
    return "\n".join(f"[{c}] {by_id[c]['text']}" for c in ids)


def citation_errors(el, retrieved, by_id, known_reqs):
    """출력 규격의 인용 규칙: req_ids는 실제 요구사항이고, 근거 청크의 ref_id 안에 있고, 근거는 그 호출의 검색 결과 안에 있다."""
    errs = []
    if not el["req_ids"]:
        errs.append("req_ids 비어 있음")
    if outside := [c for c in el["evidence_chunks"] if c not in retrieved]:
        errs.append(f"검색 결과에 없는 근거 {outside}")
    if unknown := [r for r in el["req_ids"] if r not in known_reqs]:
        errs.append(f"없는 요구사항 ID {unknown}")
    refs = {by_id[c]["ref_id"] for c in el["evidence_chunks"] if c in retrieved}
    if unbacked := [r for r in el["req_ids"] if r in known_reqs and r not in refs]:
        errs.append(f"근거 청크에 없는 요구사항 {unbacked}")
    return errs


def make_id(prefix, req_ids, used):
    # 응답 순서가 바뀌어도 ID가 덜 흔들리도록 번호를 "가장 작은 인용 SRS 번호 + 순번"으로 정한다.
    # 1부터 차례로 매기면 앞에 요소 하나만 늘어도 뒤 ID가 전부 밀린다
    nums = sorted(int(r[4:]) for r in req_ids if r.startswith("SRS-")) or [0]
    seq = 1
    while f"{prefix}-{nums[0]:03d}{seq}" in used:
        seq += 1
    used.add(f"{prefix}-{nums[0]:03d}{seq}")
    return f"{prefix}-{nums[0]:03d}{seq}"


def gen_functions(ctx, reqs, chunks, by_id, known, rejected):
    srs = [r for r in reqs if r["level"] == "srs"]
    text_of = {r["id"]: r["text"] for r in reqs}
    functions, used, seen = [], set(), set()
    # 부모 SYS마다 한 번씩 부른다 — 한 번에 48건을 다 주면 7B 모델이 형식을 자주 깨서 호출을 작게 나눴다
    for parent in sorted({r["parent"] for r in srs}):
        # SYS 문장으로 TF-IDF 검색하면 자식 SRS가 48건 중 5건만 잡혀서(3단계 측정),
        # 자식 SRS 청크는 부모 ID로 바로 찾고 TF-IDF는 운용 개념·메시지 같은 맥락만 덧붙인다
        kids = [f"srs:{r['id']}" for r in srs if r["parent"] == parent]
        ctx_ids = search(chunks, [{"query_id": parent, "query": text_of[parent], "gold_ids": []}],
                         ctx["cfg"]["context_top_k"])[0]["retrieved_ids"]
        # 첫 호출 뒤 인용되지 않은 SRS가 남으면 그것만 담아 한 번 더 부른다 — 시험에서 SRS 7건 중
        # 3건만 인용하고 끝낸 묶음이 있었다(3단계 측정)
        for call_id in (f"arch-fn-{parent}", f"arch-fn-{parent}-gap"):
            retrieved = kids + [c for c in ctx_ids if c not in kids]
            messages = [{"role": "system", "content": FN_SYSTEM},
                        {"role": "user", "content": f"상위 요구사항 {parent}: {text_of[parent]}\n\n청크:\n"
                                                    + chunk_lines(retrieved, by_id)}]
            srs_ids = [by_id[c]["ref_id"] for c in kids]
            cid, resp = call_llm(ctx, call_id, "functions", messages, fn_schema(retrieved, srs_ids), retrieved)
            for el in (resp or {"functions": []})["functions"]:
                if errs := citation_errors(el, retrieved, by_id, known):
                    rejected.append({"call_id": cid, "kind": "function", "element": el, "reasons": errs})
                    continue
                req_ids = sorted(set(el["req_ids"]))
                if tuple(req_ids) in seen:  # 다른 호출이 같은 요구사항 묶음으로 이미 만든 기능
                    continue
                seen.add(tuple(req_ids))
                functions.append({"id": make_id("FN", req_ids, used), "call_id": cid, "name": el["name"],
                                  "req_ids": req_ids, "inputs": el["inputs"], "outputs": el["outputs"],
                                  "evidence_chunks": sorted(set(el["evidence_chunks"]))})
            cited = {f"srs:{r}" for f in functions for r in f["req_ids"]}
            kids = [c for c in kids if c not in cited]
            if not kids:
                break
    return functions


def gen_components(ctx, functions, chunks, by_id, known, rejected):
    fn_by_id = {f["id"]: f for f in functions}
    msg_ids = [c["ref_id"] for c in chunks if c["kind"] == "msg"]
    fn_chunks = sorted({c for f in functions for c in f["evidence_chunks"]})
    retrieved = [f"msg:{m}" for m in msg_ids] + fn_chunks
    fn_lines = "\n".join(f"{f['id']} {f['name']} {f['req_ids']}" for f in functions)
    messages = [{"role": "system", "content": LC_SYSTEM},
                {"role": "user", "content": f"기능:\n{fn_lines}\n\n청크:\n" + chunk_lines(retrieved, by_id)}]
    cid, resp = call_llm(ctx, "arch-lc", "components", messages, lc_schema(fn_by_id, msg_ids), retrieved)
    if resp is None:
        return [], []
    comps, used, io, placed = [], set(), {}, set()
    for el in resp["components"]:
        bad = [f for f in el["function_ids"] if f not in fn_by_id] + \
              [m for m in el["produces"] + el["consumes"] if m not in msg_ids]
        # 기능은 정확히 한 구성요소에 — live 1회차에서 같은 기능을 여러 구성요소에 겹쳐 담았다.
        # 응답 순서대로 처음 담은 구성요소에만 남기고, 남는 기능이 없으면 그 구성요소를 거부한다
        fids = sorted(set(el["function_ids"]) - placed)
        if bad or not fids:
            rejected.append({"call_id": cid, "kind": "component", "element": el,
                             "reasons": [f"없는 ID {bad}" if bad else "새로 담은 기능 없음"]})
            continue
        placed |= set(fids)
        mids = sorted(set(el["produces"] + el["consumes"]))
        # 구성요소의 근거는 묶인 기능들의 근거와 주고받는 메시지 청크를 합친 것이다
        comp = {"call_id": cid, "name": el["name"], "function_ids": fids,
                "req_ids": sorted({r for f in fids for r in fn_by_id[f]["req_ids"]}), "message_ids": mids,
                "evidence_chunks": sorted({c for f in fids for c in fn_by_id[f]["evidence_chunks"]}
                                          | {f"msg:{m}" for m in mids})}
        if errs := citation_errors(comp, retrieved, by_id, known):
            rejected.append({"call_id": cid, "kind": "component", "element": el, "reasons": errs})
            continue
        comp["id"] = make_id("LC", comp["req_ids"], used)
        io[comp["id"]] = (set(el["produces"]), set(el["consumes"]))
        comps.append(comp)
    # 연결은 응답이 적은 내보냄·받음에서 코드가 만든다: A가 내보내는 메시지를 B가 받으면 A→B
    links = sorted({(a, b, m) for a, (out, _) in io.items() for b, (_, inp) in io.items()
                    for m in out & inp if a != b})
    return comps, [{"from": a, "to": b, "message_id": m} for a, b, m in links]


def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                    encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--index", required=True, type=Path)
    ap.add_argument("--llm", required=True, choices=["live", "replay"])
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--cache-dir", type=Path, default=Path("llm_cache"))
    a = ap.parse_args()

    cfg = yaml.safe_load(a.config.read_text(encoding="utf-8"))
    chunks = read_jsonl(a.index / "chunks.jsonl")
    by_id = {c["chunk_id"]: c for c in chunks}
    reqs = read_jsonl(Path(cfg["spec"]) / "requirements.jsonl")
    known = {r["id"] for r in reqs}
    ctx = {"cfg": cfg, "mode": a.llm, "cache_dir": a.cache_dir, "log": []}
    rejected = []
    try:
        functions = gen_functions(ctx, reqs, chunks, by_id, known, rejected)
        components, links = gen_components(ctx, functions, chunks, by_id, known, rejected)
    except ReplayMiss as e:
        print(f"replay 실패: 캐시에 없는 prompt_sha256 {e} (호출하지 않음)", file=sys.stderr)
        sys.exit(2)

    a.output.mkdir(parents=True, exist_ok=True)
    dump(a.output / "architecture.json",
         {"functions": sorted(functions, key=lambda f: f["id"]),
          "components": sorted(components, key=lambda c: c["id"]), "links": links})
    dump(a.output / "rejected_elements.json", rejected)
    with open(a.output / "generation_log.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for rec in ctx["log"]:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
    srs_linked = {r for f in functions for r in f["req_ids"] if r.startswith("SRS-")}
    srs_total = sum(r["level"] == "srs" for r in reqs)
    print(f"mode={a.llm} calls={len(ctx['log'])} schema_failures={sum(not r['schema_ok'] for r in ctx['log'])} "
          f"functions={len(functions)} components={len(components)} links={len(links)} "
          f"rejected={len(rejected)} srs_linked={len(srs_linked)}/{srs_total}")


if __name__ == "__main__":
    main()
