"""명세 패키지(CSV 3개 + yaml 2개)를 읽어 requirements.jsonl과 parse_report.json을 만든다."""
import argparse
import csv
import json
import sys
from pathlib import Path

import yaml

TYPES = {"function", "interface", "performance", "safety", "state"}
VERIFY = {"test", "analysis", "inspection"}
FRAME_MS = 20  # 출력 규격 요구사항 1: 센서 주기는 프레임 주기 20 ms의 정수배여야 한다

# (파일 이름, level, ID 열 이름) — 세 CSV는 ID 열 이름만 다르고 나머지 열은 같은 뜻이다
CSV_FILES = [
    ("conops.csv", "con", "con_id"),
    ("system_requirements.csv", "sys", "sys_id"),
    ("software_requirements.csv", "srs", "srs_id"),
]


def read_rows(spec):
    """세 CSV를 요구사항 하나당 dict 하나로 모은다. 없는 열은 None으로 채운다."""
    rows = []
    for name, level, id_col in CSV_FILES:
        with open(spec / name, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows.append({
                    "id": r[id_col],
                    "level": level,
                    "parent": r.get("parent") or None,
                    "text": r["text"],
                    "type": r.get("type") or None,
                    "phase": r.get("phase") or None,
                    "verify_method": r.get("verify_method") or None,
                })
    return rows


def run_checks(spec):
    """검사 8가지를 돌려 검사 결과 목록, 요구사항 목록, 수량을 돌려준다."""
    checks = []

    def add(name, ok, detail):
        checks.append({"name": name, "passed": ok, "detail": detail})

    # 1. 파일 읽힘 — 하나라도 못 읽으면 뒤 검사는 의미가 없어 여기서 멈춘다
    try:
        rows = read_rows(spec)
        iface = yaml.safe_load((spec / "interfaces.yaml").read_text(encoding="utf-8"))
        hw = yaml.safe_load((spec / "hardware.yaml").read_text(encoding="utf-8"))
        add("files_readable", True, "CSV 3개, yaml 2개")
    except (OSError, KeyError, yaml.YAMLError) as e:
        add("files_readable", False, str(e))
        return checks, [], {}

    # 2. ID 고유성
    seen, dup = set(), []
    for r in rows:
        if r["id"] in seen:
            dup.append(r["id"])
        seen.add(r["id"])
    add("unique_ids", not dup, f"중복 {dup}" if dup else f"{len(rows)}건 모두 고유")

    # 3. 존재하지 않는 부모 0개
    orphans = [f'{r["id"]}->{r["parent"]}' for r in rows if r["parent"] and r["parent"] not in seen]
    add("parents_exist", not orphans, f"없는 부모 {orphans}" if orphans else "모든 부모가 존재")

    # 4·5. type, verify_method 값 — 그 열이 있는 줄(SRS)만 본다
    bad_type = [f'{r["id"]}={r["type"]}' for r in rows if r["type"] is not None and r["type"] not in TYPES]
    add("type_values", not bad_type, f"알 수 없는 type {bad_type}" if bad_type else "5가지 값 안")
    bad_vm = [f'{r["id"]}={r["verify_method"]}' for r in rows
              if r["verify_method"] is not None and r["verify_method"] not in VERIFY]
    add("verify_method_values", not bad_vm, f"알 수 없는 verify_method {bad_vm}" if bad_vm else "3가지 값 안")

    # 6. 메시지 필드마다 단위와 범위가 있는지 (interfaces.yaml)
    messages = iface.get("messages", [])
    missing = [f'{m["message_id"]}.{fld["name"]}:{k}'
               for m in messages for fld in m.get("fields", [])
               for k in ("unit", "range") if fld.get(k) in (None, "")]
    add("field_unit_range", not missing, f"없음 {missing}" if missing else "모든 필드에 단위·범위")

    # 7. 센서 주기가 프레임 주기의 정수배인지 (hardware.yaml)
    sensors = hw.get("sensors", [])
    off = [f'{s["sensor_id"]}={s["period_ms"]}ms' for s in sensors if s["period_ms"] % FRAME_MS]
    add("sensor_period", not off, f"{FRAME_MS}ms 배수 아님 {off}" if off else f"모두 {FRAME_MS}ms의 정수배")

    # 8. 수량 줄
    n = {lv: sum(r["level"] == lv for r in rows) for lv in ("con", "sys", "srs")}
    n["messages"], n["sensors"] = len(messages), len(sensors)
    add("counts", all(v > 0 for v in n.values()), " ".join(f"{k}={v}" for k, v in n.items()))
    return checks, rows, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    a = ap.parse_args()

    checks, rows, counts = run_checks(a.input)
    for c in checks:
        print(f'[{"Pass" if c["passed"] else "Fail"}] {c["name"]}: {c["detail"]}')

    passed = all(c["passed"] for c in checks)
    a.output.mkdir(parents=True, exist_ok=True)
    # sort_keys·고정 순서로 써서 같은 입력이면 같은 파일이 나온다(2단계 재현성 검사의 바탕)
    with open(a.output / "requirements.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")
    report = {"counts": counts, "checks": checks, "passed": passed}
    (a.output / "parse_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
