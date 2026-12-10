# 제공 자료 안내

'4. 기능 요구 사항'이 가리키는 명세와 개발용 자료, plant 모델, 단계별 출력 규격을 모은 자료이다. 이 안내 파일은 학습자 저장소의 `README.md`(산출물 4)와 이름만 같은 다른 파일이다. 학습자가 작성할 코드와 프롬프트, 판정 규칙, 불변식은 들어 있지 않다.

| 이름 | 내용 | 쓰는 요구사항 |
| --- | --- | --- |
| `spec_pkg/` | 가상 소형 관측 로켓의 명세 한 세트(`conops.csv`, `system_requirements.csv`, `software_requirements.csv`, `interfaces.yaml`, `hardware.yaml`) | 1부터 12 |
| `spec_pkg_invalid/` | 오류를 심은 같은 형식의 명세 | 1 |
| `data/queries_dev.jsonl` | 개발용 질의 30개와 정답 청크 | 2, 5, 10 |
| `data/scenarios_dev/` | 개발용 비행 시나리오 6개(`input.csv`, `expected.json`) | 9, 10, 12 |
| `plant/` | plant 모델 `plant.py`, 개발용 plant 시나리오 6개 `plant_scenarios.json`, 불변식이 허위 통과가 아닌지 확인하는 결함 변형(`defect_a`, `defect_b`, `defect_c`)을 주는 `faulty_fsm.py`. 모두 Python 표준 라이브러리만 쓴다 | 7, 9, 10, 12 |
| `출력_규격.md` | 단계가 만드는 파일의 키와 형식, 상태 판정, 오류 유형 분류 기준, 검사 항목, 판단 기록 표의 열 이름, 안전 속성 함수와 직접 작성한 시험의 규약, 폐루프 보고 형식, 평가 게이트 표. 요구사항 번호별 절 | 1부터 12 |

- 이 자료에 없는 값은 직접 정한다. 예를 들면 청크에 담는 `text` 구성, 프롬프트, 충돌과 누락과 불일치를 판정하는 규칙, 충돌 해소에서 채택할 값, 누락을 보완할 하위 요구사항, `guard`와 `action`을 표현하는 방식, 불변식 내용, 요구 기반 시험 절차와 판정 기준, 검토 정책 세부 항목이다.
- `출력_규격.md`의 키와 파일 이름은 코드와 테스트에서 그대로 사용한다. 값을 바꾸면 평가자가 같은 명령어로 결과를 대조하지 못한다.
- `spec_pkg/`, `spec_pkg_invalid/`, `data/`, `plant/`는 저장소 최상위에 받은 그대로 두고 손으로 고치지 않는다. plant 모델을 고치면 폐루프 결과가 생성 코드의 동작 대신 바뀐 plant의 동작을 보여 준다.
- 명세와 plant 모델에 적힌 수치는 학습 목적으로 정한 값이며 실제 장비 성능이나 인증 기준으로 사용할 수 없다.

## plant 사용 예

`plant.py`의 공개 함수는 시나리오 파일을 읽는 `load_scenarios(path)`와, FSM 객체 하나와 시나리오 하나를 받아 20 ms 프레임마다 비행을 계산하며 센서 메시지를 `FlightFsm.step`에 넣고 내보낸 `PYRO_CMD`를 낙하산 항력에 반영한 기록(입력 메시지마다 `t_ms`, `state`, `in_msg`, `out_msgs`, `plant` 값)을 돌려주는 `run_scenario(fsm, scenario, dt_ms=20)` 둘이며, 저장소 최상위에서 아래처럼 `plant/` 폴더를 모듈 검색 경로에 더해 불러 사용한다. `faulty_fsm.py`는 결함 이름 목록 `FAULTY_DEFECTS`와 `FaultyFsm(defect)`를 주며, `FaultyFsm`은 `FlightFsm`과 같은 `step`, `state` 규약이라 같은 `run_scenario`에 넣고, 결함마다 쓸 시나리오는 `plant_scenarios.json` 맨 위의 `faulty_checks`가 정한다. plant 시나리오의 결함 종류(`sensor_dropout`, `baro_spike`, `batt_drop`, `gnss_fix_from_ms`, `pad_shock`, `motor`)의 뜻은 `plant.py` 첫머리 설명에 있다. `scenarios` 게이트는 평가용 plant 시나리오에서도 정상 FSM이 위반 없이 통과하는 시나리오 수를 보므로, 불변식의 임계값은 개발용 시나리오에 꼭 맞추지 말고 여유를 둔다. 결함 변형은 시각표로 움직여 여러 불변식을 함께 위반할 수 있으니, `by_invariant`로 불변식마다 어느 결함을 가려내는지 확인한다.

```python
import json
import sys
sys.path.insert(0, "plant")                    # --plant 로 받은 폴더
from plant import load_scenarios, run_scenario
from faulty_fsm import FAULTY_DEFECTS, FaultyFsm
from generated.flight_fsm import FlightFsm

scenarios = load_scenarios("plant/plant_scenarios.json")
checks = json.load(open("plant/plant_scenarios.json", encoding="utf-8"))["faulty_checks"]
by_id = {sc["scenario_id"]: sc for sc in scenarios}
for sc in scenarios:
    records = run_scenario(FlightFsm(), sc)    # 시각순 기록 목록
    print(sc["scenario_id"], len(records), records[-1]["state"])
for defect in FAULTY_DEFECTS:                  # 결함마다 faulty_checks 가 정한 시나리오로 실행
    records = run_scenario(FaultyFsm(defect), by_id[checks[defect]])
```
