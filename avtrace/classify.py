"""검색·생성 단계의 오류를 네 유형으로 나눠 error_log.csv에 모은다(유형 규칙은 출력 규격 요구사항 5)."""
import argparse
import csv
import json
from pathlib import Path

from avagent.arch import citation_errors
from avspec.search import read_jsonl
from avtrace.build import links

COLS = ["error_id", "artifact_id", "error_type", "evidence", "detected_by"]


def classify(results, reqs, chunks, arch, rejected, log):
    rows = []

    def add(artifact, etype, evidence):
        rows.append({"error_id": f"E-{len(rows) + 1:03d}", "artifact_id": artifact,
                     "error_type": etype, "evidence": evidence, "detected_by": "rule"})

    for q in results:
        if not q["hit"]:
            add(q["query_id"], "검색 실패", f"정답 {q['gold_ids']} 이 상위 5개 {q['retrieved_refs']} 에 없음")

    linked = links(arch)
    for r in reqs:
        if r["level"] == "srs" and r["id"] not in linked:
            add(r["id"], "요구사항 누락", "어떤 기능·구성요소의 req_ids에도 없음")

    # 걸러 낸 요소는 ID를 받기 전에 빠져서 "호출ID#순번"으로 가리킨다
    for n, rej in enumerate(rejected, 1):
        add(f"{rej['call_id']}#{n}", "추론 오류", "; ".join(rej["reasons"]))

    # 남은 요소도 같은 인용 규칙으로 다시 검사한다 — 생성 때 검사를 빠져나간 요소가 없는지 독립으로 확인
    retrieved = {e["call_id"]: set(e["retrieved_ids"]) for e in log}
    by_id = {c["chunk_id"]: c for c in chunks}
    known = {r["id"] for r in reqs}
    for el in arch["functions"] + arch["components"]:
        if errs := citation_errors(el, retrieved.get(el["call_id"], set()), by_id, known):
            add(el["id"], "추론 오류", "; ".join(errs))
    # shortcut: 수치 비교(요구 문장 값 ↔ 요소 값)는 값을 가진 전이가 생기는 5단계 상태 모델부터 한다.
    # 기능·구성요소에는 수치 칸이 없다

    for e in log:
        if not e["schema_ok"]:
            add(e["call_id"], "형식 오류", "; ".join(e["schema_errors"]))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--search", required=True)
    ap.add_argument("--arch", required=True)
    ap.add_argument("--index", default="outputs/index")
    ap.add_argument("--output", required=True)
    a = ap.parse_args()

    arch_dir = Path(a.arch)
    rows = classify(
        read_jsonl(Path(a.search) / "retrieval_results.jsonl"),
        read_jsonl(Path(a.spec) / "requirements.jsonl"),
        read_jsonl(Path(a.index) / "chunks.jsonl"),
        json.loads((arch_dir / "architecture.json").read_text(encoding="utf-8")),
        json.loads((arch_dir / "rejected_elements.json").read_text(encoding="utf-8")),
        read_jsonl(arch_dir / "generation_log.jsonl"),
    )

    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "error_log.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    counts = {}
    for r in rows:
        counts[r["error_type"]] = counts.get(r["error_type"], 0) + 1
    print("errors=%d " % len(rows) + " ".join(f"{k}={v}" for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
