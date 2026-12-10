"""불변식 점검용 결함 변형. FaultyFsm(FAULTY_DEFECTS 의 이름 하나)은 FlightFsm 과 같은 호출 규약(step · state)을 따른다."""
FAULTY_DEFECTS = ["defect_a", "defect_b", "defect_c"]
_BASE = [(3100, "BOOST"), (4600, "COAST"), (15500, "APOGEE"), (17500, "DESCENT"), (19500, "RECOVERY")]
_VARIANTS = {
    "defect_a": (_BASE, [8000]),
    "defect_b": (_BASE, [16000, 16800]),
    "defect_c": (_BASE[:4] + [(30000, "RECOVERY")], []),
}


class FaultyFsm:
    def __init__(self, defect):
        if defect not in FAULTY_DEFECTS:
            raise ValueError(f"결함 이름은 {FAULTY_DEFECTS} 가운데 하나: {defect!r}")
        self.defect = defect
        self.state = "PAD"
        self._schedule, pyro_ms = _VARIANTS[defect]
        self._pyro_ms = list(pyro_ms)
        self._next = 0

    def step(self, msg):
        t, out = msg["t_ms"], []
        while self._next < len(self._schedule) and t >= self._schedule[self._next][0]:
            to = self._schedule[self._next][1]
            out.append({"message_id": "STATE_EVT", "payload": {"from_state": self.state, "to_state": to}})
            self.state = to
            self._next += 1
        while self._pyro_ms and t >= self._pyro_ms[0]:
            self._pyro_ms.pop(0)
            out.append({"message_id": "PYRO_CMD", "payload": {"channel": "DROGUE", "duration_ms": 1000}})
        return out
