"""요구사항 → 기능·구성요소(·전이·코드·시험) 연결을 trace_matrix.csv 한 장으로 만든다."""
import argparse
import csv
import json
from pathlib import Path

from avspec.search import read_jsonl

COLS = ["req_id", "req_type", "verify_method", "function_ids", "component_ids",
        "transition_ids", "code_symbols", "test_ids", "status"]


def links(arch):
    """요구사항 ID → {"function": [...], "component": [...]} — req_ids로 인용한 요소가 곧 연결이다."""
    out = {}
    for kind, key in (("function", "functions"), ("component", "components")):
        for el in arch[key]:
            for r in el["req_ids"]:
                out.setdefault(r, {}).setdefault(kind, []).append(el["id"])
    return out


def status(req, linked):
    if not linked:
        return "uncovered"
    if req["verify_method"] in ("analysis", "inspection"):
        return "linked"
    # shortcut: 시험 결과(junit.xml)는 7단계에서 생긴다 — 그때 failed·verified 분기를 더한다
    return "untested"


def build(reqs, arch):
    by_req = links(arch)
    rows = []
    # summary가 소프트웨어 요구사항 48개 기준이라 행렬도 SRS만 담는다 — CON·SYS는 type·verify_method가 비어 있다
    for r in (x for x in reqs if x["level"] == "srs"):
        l = by_req.get(r["id"], {})
        fns, comps = sorted(set(l.get("function", []))), sorted(set(l.get("component", [])))
        rows.append({
            "req_id": r["id"], "req_type": r["type"], "verify_method": r["verify_method"],
            "function_ids": ";".join(fns), "component_ids": ";".join(comps),
            # 전이·코드·시험 열은 5~7단계 산출물이 생긴 뒤 --model 등을 더해 채운다
            "transition_ids": "", "code_symbols": "", "test_ids": "",
            "status": status(r, fns or comps),
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()

    reqs = read_jsonl(Path(a.spec) / "requirements.jsonl")
    arch = json.loads((Path(a.arch) / "architecture.json").read_text(encoding="utf-8"))
    rows = build(reqs, arch)

    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "trace_matrix.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("rows=%d " % len(rows) + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
