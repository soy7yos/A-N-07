"""live로 두 번 만든 architecture.json의 구조(요소 ID와 req_ids)가 얼마나 같은지 live_check.json에 기록한다."""
import argparse
import json
from pathlib import Path

import yaml

from avspec.search import read_jsonl


def elements(arch_dir):
    arch = json.loads((arch_dir / "architecture.json").read_text(encoding="utf-8"))
    return {(e["id"], tuple(e["req_ids"])) for e in arch["functions"] + arch["components"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--runs", required=True, type=Path, nargs=2, help="live 출력 폴더 두 개")
    ap.add_argument("--output", required=True, type=Path)
    a = ap.parse_args()

    run_a, run_b = (elements(d) for d in a.runs)
    union = run_a | run_b
    logs = [r for d in a.runs for r in read_jsonl(d / "generation_log.jsonl")]
    report = {
        "runs": len(a.runs),
        "settings": {**yaml.safe_load(a.config.read_text(encoding="utf-8"))["options"],
                     "format": "json_schema"},
        "schema_failures": sum(not r["schema_ok"] for r in logs),
        # 요소 ID와 req_ids가 둘 다 같은 요소의 비율(합집합 기준) — 응답 문장(name 등)은 달라도 된다
        "structure_match": len(run_a & run_b) / len(union) if union else 1.0,
        "only_in_first": sorted(e[0] for e in run_a - run_b),
        "only_in_second": sorted(e[0] for e in run_b - run_a),
    }
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8", newline="\n")
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
