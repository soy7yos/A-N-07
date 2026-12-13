from avtrace.check import conflicts, interface_mismatches, unrefined

IFACE = {"messages": [{"message_id": "M", "period_ms": 20,
                       "fields": [{"name": "x_v", "unit": "V", "range": [0, 12]}]}]}
HW = {"sensors": [{"output_message": "M", "period_ms": 40}]}


def test_unrefined():
    reqs = [{"id": "SYS-001", "level": "sys", "parent": "CON-001"},
            {"id": "SYS-002", "level": "sys", "parent": "CON-001"},
            {"id": "SRS-001", "level": "srs", "parent": "SYS-001"}]
    assert unrefined(reqs) == ["SYS-002"]


def test_conflicts_need_same_field_and_unit():
    srs = [{"id": "SRS-001", "text": "x_v 가 5.0 V 미만"}, {"id": "SRS-002", "text": "x_v 기준은 6.0 V"},
           {"id": "SRS-003", "text": "x_v 를 100 ms 마다"}, {"id": "SRS-004", "text": "다른 값 5.0 V"}]
    assert [(c["req_a"], c["req_b"]) for c in conflicts(srs, IFACE)] == [("SRS-001", "SRS-002")]


def test_interface_mismatches():
    srs = [{"id": "SRS-001", "text": "M 은 40 ms 주기로 받는다"}, {"id": "SRS-002", "text": "M 의 x_v 는 mV 단위"},
           {"id": "SRS-003", "text": "x_v 는 0 V 부터 24 V 까지"}, {"id": "SRS-004", "text": "x_v 가 20 V 이상"}]
    got = [(m["source_b"], m["field"]) for m in interface_mismatches(srs, IFACE, HW)]
    assert got == [("hardware.yaml", "period_ms"), ("SRS-001", "period_ms"), ("SRS-002", "x_v"),
                   ("SRS-003", "x_v"), ("SRS-004", "x_v")]
