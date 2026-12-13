"""avagent의 검사 규칙(스키마·인용·ID·replay)을 LLM 없이 확인한다."""
import pytest

from avagent.arch import citation_errors, make_id
from avagent.llm import ReplayMiss, call_llm, shape_errors

BY_ID = {"srs:SRS-008": {"ref_id": "SRS-008"}, "srs:SRS-009": {"ref_id": "SRS-009"}}
KNOWN = {"SRS-008", "SRS-009"}


def el(req_ids, evidence):
    return {"req_ids": req_ids, "evidence_chunks": evidence}


def test_shape_errors_catches_missing_key_and_enum():
    schema = {"type": "object", "required": ["ids"],
              "properties": {"ids": {"type": "array", "items": {"type": "string", "enum": ["A"]}}}}
    assert shape_errors({"ids": ["A"]}, schema) == []
    assert shape_errors({}, schema) == ["$.ids: 없음"]
    assert shape_errors({"ids": ["B"]}, schema) == ["$.ids[0]: 허용 목록에 없는 값 B"]
    schema["properties"]["ids"]["maxItems"] = 1
    assert shape_errors({"ids": ["A", "A"]}, schema) == ["$.ids: 1개 초과"]


def test_citation_rules():
    retrieved = ["srs:SRS-008"]
    assert citation_errors(el(["SRS-008"], ["srs:SRS-008"]), retrieved, BY_ID, KNOWN) == []
    assert citation_errors(el([], []), retrieved, BY_ID, KNOWN) == ["req_ids 비어 있음"]
    # 근거가 검색 결과 밖이면 그 근거로는 요구사항을 뒷받침하지 못한다
    assert len(citation_errors(el(["SRS-009"], ["srs:SRS-009"]), retrieved, BY_ID, KNOWN)) == 2
    assert citation_errors(el(["SRS-099"], ["srs:SRS-008"]), retrieved, BY_ID, KNOWN) == ["없는 요구사항 ID ['SRS-099']"]


def test_make_id_uses_lowest_srs_and_counts_up():
    used = set()
    assert make_id("FN", ["SRS-039", "SRS-008"], used) == "FN-0081"
    assert make_id("FN", ["SRS-008"], used) == "FN-0082"


def test_replay_miss_does_not_call(tmp_path):
    ctx = {"cfg": {"model": "m", "options": {}, "max_retries": 0, "operator": "t", "host": "http://invalid"},
           "mode": "replay", "cache_dir": tmp_path, "log": []}
    with pytest.raises(ReplayMiss):
        call_llm(ctx, "c", "p", [{"role": "user", "content": "x"}], {"type": "string"}, [])
    assert ctx["log"] == []
