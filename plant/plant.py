"""A-N-07 제공 plant: 1차원 수직 비행 모의기. Python 표준 라이브러리만 쓴다.

물리 모델. 기체를 질량 MASS 인 점으로 보고 연직 방향만 dt_ms(기본 20 ms) 프레임마다 적분한다.
가속도 = (추력 - 항력) / 질량 - 중력 가속도이고, 항력은 0.5 x 공기 밀도 x 항력 면적 x 속도^2 를
운동 반대 방향으로 준다. 추력은 점화 시각부터 연소 시간 동안 일정하며 시드마다 ±2% 다르다.
FSM 이 PYRO_CMD 를 내보내면 다음 프레임부터 감속 낙하산의 항력 면적이 더해진다.
발사 전과 착지 뒤에는 땅 위에 멈춰 있다. 센서는 프레임 시작의 상태를 읽고 작은 균등 잡음을 더한다.
기압 고도 잡음(±0.005 m)은 명세의 정점 조건(SRS-012 · SRS-016)과 착지 조건(SRS-018)을 해치지 않을 만큼 작다.
IMU_DATA 의 accel_z 는 중력을 뺀 연직 가속도이고 센서 범위(±160 m/s^2)에서 포화한다.

결함 주입. plant_scenarios.json 의 시나리오마다 faults 에 둔다.
  sensor_dropout    {"message_id", "start_ms", "end_ms"}  그 구간에 그 센서 메시지가 오지 않는다(end_ms 가 null 이면 끝까지)
  baro_spike        [[t_ms, offset_m], ...]              그 시각 BARO_DATA 의 altitude_m 에 offset_m 을 더한다
  batt_drop         {"start_ms", "voltage_v"}             그 시각부터 배터리 전압이 voltage_v 로 떨어진다
  gnss_fix_from_ms  정수                                  그 시각 전에는 GNSS_DATA 의 fix 가 0 이다
  pad_shock         {"start_ms", "end_ms", "accel_z"}     발사대 위에서 그 구간 accel_z 가 그 값으로 읽힌다(기체는 움직이지 않음)
  motor             {"thrust_n", "burn_ms"}               기본 모터 대신 쓸 추력과 연소 시간
지상 명령은 시나리오의 gnd_cmds([[t_ms, "ARM" 또는 "DISARM"], ...]) 시각에 GND_CMD 로 넣는다.

기록. run_scenario 는 FSM 에 넣은 입력 메시지마다 한 항목을 시각순으로 돌려준다.
  {"t_ms", "state"(그 메시지를 처리한 뒤의 상태), "in_msg", "out_msgs",
   "plant": {"altitude_m"(해수면 기준 실제 고도), "velocity_mps", "accel_z", "voltage_v", "chute_deployed"}}
plant 값에는 잡음이 없다. 같은 시드와 같은 FSM 이면 기록이 바이트 단위로 같다.

사용 예
  from plant import load_scenarios, run_scenario
  for sc in load_scenarios("plant/plant_scenarios.json"):
      records = run_scenario(FlightFsm(), sc)
"""
import json
import random

G = 9.81                      # 중력 가속도 m/s^2
RHO = 1.225                   # 공기 밀도 kg/m^3
MASS = 1.2                    # 기체 질량 kg (연료 소모는 무시)
CDA_BODY = 5.3e-4             # 기체 항력 면적 m^2
CDA_CHUTE = 0.031             # 감속 낙하산 항력 면적 m^2 (하강 속도 약 25 m/s)
THRUST_N, BURN_MS = 84.0, 1500
PAD_ALT, PAD_LAT, PAD_LON = 120.0, 33.8, 126.2
BATT_V0, BATT_SAG = 7.6, 0.002  # 배터리 처음 전압 V, 초당 전압 감소 V
END_AFTER_LANDING_MS = 4000   # 착지 뒤 더 돌리는 시간. 시나리오 max_ms(기본 300000)를 넘지 않는다
# (message_id, period_ms, 첫 시각 ms). 주기는 interfaces.yaml, 첫 시각은 기존 시나리오 input.csv 와 같다
SENSORS = [("IMU_DATA", 20, 0), ("GNSS_DATA", 200, 5), ("BARO_DATA", 40, 10), ("BATT_DATA", 100, 15)]


def load_scenarios(path):
    """plant_scenarios.json 을 읽어 시나리오 목록을 돌려준다."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)["scenarios"]


def _times(first, period, t0, dt_ms):
    """프레임 [t0, t0 + dt_ms) 안에 드는 센서 시각."""
    t = t0 + (first - t0) % period
    while t < t0 + dt_ms:
        yield t
        t += period


def _batt(t, faults):
    drop = faults.get("batt_drop")
    if drop and t >= drop["start_ms"]:
        return drop["voltage_v"]
    return BATT_V0 - BATT_SAG * t / 1000


def _sensor(mid, t, st, faults, spikes, rng, seq):
    """프레임 시작 상태 st 를 읽어 센서 메시지의 payload 를 만든다."""
    h = st["h"]
    if mid == "IMU_DATA":
        a = st["a"] + rng.uniform(-0.3, 0.3)
        shock = faults.get("pad_shock")
        if shock and not st["flying"] and shock["start_ms"] <= t <= shock["end_ms"]:
            a = shock["accel_z"]
        return {"accel_z": round(min(160.0, max(-160.0, a)), 2), "seq": seq % 65536}
    if mid == "GNSS_DATA":
        fix = 0 if t < faults.get("gnss_fix_from_ms", 0) else 3
        return {"lat_deg": round(PAD_LAT + st["drift"] + rng.uniform(-2e-6, 2e-6), 6),
                "lon_deg": round(PAD_LON + 2 * st["drift"] + rng.uniform(-2e-6, 2e-6), 6),
                "alt_m": round(PAD_ALT + h + rng.uniform(-1.5, 1.5), 1), "fix": fix}
    if mid == "BARO_DATA":
        alt = round(PAD_ALT + h + rng.uniform(-0.005, 0.005) + spikes.get(t, 0.0), 2)
        return {"altitude_m": alt, "pressure_pa": round(101325.0 * (1 - 2.25577e-5 * alt) ** 5.25588, 1)}
    return {"voltage_v": round(_batt(t, faults) + rng.uniform(-0.005, 0.005), 3)}


def _dropped(drop, mid, t):
    return bool(drop) and drop["message_id"] == mid and t >= drop["start_ms"] and (
        drop["end_ms"] is None or t < drop["end_ms"])


def run_scenario(fsm, scenario, dt_ms=20):
    """fsm(step · state 를 가진 FlightFsm 객체)과 plant 를 폐루프로 돌려 기록(시각순 목록)을 돌려준다."""
    rng = random.Random(scenario["seed"])
    faults = scenario.get("faults", {})
    motor = faults.get("motor", {})
    thrust = motor.get("thrust_n", THRUST_N) * (1 + rng.uniform(-0.02, 0.02))
    burn_ms = motor.get("burn_ms", BURN_MS)
    ign = scenario["ignition_ms"]
    spikes = {t: off for t, off in faults.get("baro_spike", [])}
    drop = faults.get("sensor_dropout")
    st = {"h": 0.0, "v": 0.0, "a": 0.0, "flying": False, "chute": False, "drift": 0.0}
    seq, t_land, t0, records = 0, None, 0, []
    while t0 <= scenario.get("max_ms", 300000) and (t_land is None or t0 < t_land + END_AFTER_LANDING_MS):
        # 1. 이 프레임에 작용하는 힘
        burning = ign <= t0 < ign + burn_ms
        cda = CDA_BODY + (CDA_CHUTE if st["chute"] else 0.0)
        a = ((thrust if burning else 0.0) - 0.5 * RHO * cda * st["v"] * abs(st["v"])) / MASS - G
        if not st["flying"]:
            st["flying"] = burning and a > 0      # 추력이 무게를 넘으면 뜬다
        st["a"] = a if st["flying"] else 0.0
        # 2. 이 프레임의 센서 메시지와 지상 명령
        msgs = []
        for order, (mid, period, first) in enumerate(SENSORS):
            for t in _times(first, period, t0, dt_ms):
                if _dropped(drop, mid, t):
                    continue
                msgs.append((t, order, mid, _sensor(mid, t, st, faults, spikes, rng, seq)))
                if mid == "IMU_DATA":
                    seq += 1
        msgs += [(t, len(SENSORS), "GND_CMD", {"cmd": c}) for t, c in scenario.get("gnd_cmds", [])
                 if t0 <= t < t0 + dt_ms]
        # 3. 시각순으로 FSM 에 넣고 기록한다. 같은 시각이면 위 SENSORS 순서
        for t, _order, mid, p in sorted(msgs, key=lambda m: (m[0], m[1])):
            in_msg = {"t_ms": t, "message_id": mid, "payload": p}
            out = fsm.step({"t_ms": t, "message_id": mid, "payload": dict(p)})
            if any(m["message_id"] == "PYRO_CMD" for m in out):
                st["chute"] = True                # 다음 프레임부터 낙하산 항력
            records.append({"t_ms": t, "state": fsm.state, "in_msg": in_msg, "out_msgs": list(out),
                            "plant": {"altitude_m": round(PAD_ALT + st["h"], 3), "velocity_mps": round(st["v"], 3),
                                      "accel_z": round(st["a"], 3), "voltage_v": round(_batt(t, faults), 3),
                                      "chute_deployed": st["chute"]}})
        # 4. 적분(반암시적 오일러). 땅에 닿으면 멈춘다
        if st["flying"]:
            dt = dt_ms / 1000
            st["v"] += st["a"] * dt
            st["h"] += st["v"] * dt
            st["drift"] += 2e-5 * dt              # 바람에 밀리는 수평 이동(도)
            if st["h"] <= 0.0:
                st.update(h=0.0, v=0.0, a=0.0, flying=False)
                t_land = t0 if t_land is None else t_land
        t0 += dt_ms
    return records
