# A-N-07 에비오닉스 AI 에이전트 — 요구사항에서 아키텍처·추적까지

가상 소형 로켓 비행 컴퓨터의 명세 패키지를 읽어 요구사항을 구조화하고, 검색 지식베이스를 만들고, 로컬 LLM으로 논리 아키텍처를 생성한 뒤, 요구사항과 생성 결과를 추적해 충돌·누락·불일치와 오류를 찾는다.

이 repo는 시범 체험으로 **1~4단계까지** 진행했다. 5~8단계(상태 전이 모델, 코드 생성, 시험, 평가 게이트)는 하지 않았다.

| 단계 | 모듈 | 결과물 | 확인한 값 |
|---|---|---|---|
| 1 명세 구조화 | `avspec.parse` | `outputs/spec/` | 요구 76건(CON 12·SYS 16·SRS 48), 검사 8종 Pass, 오류 명세는 Fail 4종 |
| 2 검색 지식베이스 | `avspec.index` · `avspec.search` | `outputs/index/` · `outputs/search_dev/` | 청크 91개, 질의 30개 중 26개 적중(recall@5 0.867) |
| 3 논리 아키텍처 | `avagent.arch` · `avagent.llm` | `outputs/arch/` · `llm_cache/` | 기능 18·구성요소 5, SRS 44/48 연결, 거부 요소 2 |
| 4 추적·문제 찾기 | `avtrace.build` · `check` · `classify` | `outputs/trace/` | 미연결 SRS 4, 누락 4·불일치 3·충돌 후보 7, 오류 10건 |

## 환경 설정

- Python 3.11 이상(작성 환경 3.14.4). Mac에서는 아래 `python`을 `python3`로 바꿔 친다
- 패키지 설치: `pip install -r requirements.txt` (pyyaml·numpy·scikit-learn·pytest, 버전 고정)
- LLM: 로컬 [ollama](https://ollama.com) + `qwen2.5:7b`. **3단계를 `replay`로 돌리면 ollama가 없어도 된다** — 기록된 응답이 `llm_cache/`에 있다
- API 키가 없어 `.env`도 필요 없다. LLM 설정은 `configs/agent.yaml`(temperature 0, seed 42)

## 실행 명령어 순서

repo 루트에서 위에서 아래로 실행한다. 각 명령은 앞 명령의 출력 폴더를 입력으로 쓴다.

```bash
# 1단계: 명세 구조화 (정상 명세 → exit 0, 오류 명세 → exit 1)
python -m avspec.parse --input spec_pkg --output outputs/spec
python -m avspec.parse --input spec_pkg_invalid --output outputs/spec_invalid

# 2단계: 색인과 검색
python -m avspec.index --input outputs/spec --output outputs/index
python -m avspec.search --index outputs/index --queries data/queries_dev.jsonl --top-k 5 --output outputs/search_dev

# 3단계: 논리 아키텍처 (replay = 기록된 LLM 응답만 사용)
python -m avagent.arch --config configs/agent.yaml --index outputs/index --llm replay --output outputs/arch

# 4단계: 추적 행렬, 충돌·누락·불일치, 오류 분류
python -m avtrace.build --spec outputs/spec --arch outputs/arch --output outputs/trace
python -m avtrace.check --spec outputs/spec --arch outputs/arch --output outputs/trace
python -m avtrace.classify --spec outputs/spec --search outputs/search_dev --arch outputs/arch --output outputs/trace

# 단위 시험
python -m pytest tests -q
```

LLM을 실제로 다시 부르려면 3단계에서 `--llm live`로 바꾼다(ollama 실행 필요, CPU에서 호출 20번에 수십 분). live 두 번의 구조 비교는 `python -m avagent.live_check --config configs/agent.yaml --runs outputs/arch outputs/live2/arch --output outputs/live_check.json`.

## `python -m avspec.parse` 실행 결과

```text
$ python -m avspec.parse --input spec_pkg --output outputs/spec
[Pass] files_readable: CSV 3개, yaml 2개
[Pass] unique_ids: 76건 모두 고유
[Pass] parents_exist: 모든 부모가 존재
[Pass] type_values: 5가지 값 안
[Pass] verify_method_values: 3가지 값 안
[Pass] field_unit_range: 모든 필드에 단위·범위
[Pass] sensor_period: 모두 20ms의 정수배
[Pass] counts: con=12 sys=16 srs=48 messages=10 sensors=4
exit=0
```

`spec_pkg_invalid`에서는 `unique_ids`·`parents_exist`·`type_values`·`field_unit_range` 네 항목이 `[Fail]`이고 종료 코드가 1이다. 실패하면 종료 코드를 1로 내서, 출력을 읽지 않는 다음 단계나 자동화도 거기서 멈추게 했다.

## 같은 결과가 나오는지 확인하는 법

- 모든 출력은 정렬해서 쓰므로 같은 입력이면 같은 파일이 나온다. 두 번 실행해 SHA256을 비교한 값이 `logs/step_N_*.txt`에 있다
- 3단계 `replay`는 프롬프트의 SHA256으로 `llm_cache/`에서 응답을 꺼낸다. 기록에 없는 프롬프트면 LLM을 부르지 않고 exit 2로 멈춘다
- 기대 출력: 4단계 `trace_report.json` SHA256 `FC80F4B4…`, `trace_matrix.csv` `E0777668…`, `error_log.csv` `6F6FF34D…`

## 설계 선택

- **검색은 TF-IDF(char 2~4gram)**: 한국어 요구 문장은 조사 때문에 단어 단위 일치가 잘 안 된다. 글자 조각 단위가 결과를 매번 같게 내면서 설명하기도 쉽다
- **LLM 호출은 `avagent/llm.py`의 함수 하나에서만**: live는 응답을 캐시에 저장하고 replay는 캐시에서만 꺼낸다. 호출 지점이 하나라 기록·재현을 한 곳에서 보장한다
- **LLM 생성 요소는 검사를 통과한 것만 사용**: 스키마 검사와 인용 ID 확인(검색으로 가져온 근거에 없는 ID를 인용하면 거부)을 거쳐 `rejected_elements.json`에 따로 남긴다
- **충돌·불일치는 코드 규칙으로**: 같은 변수·같은 단위인데 값이 다른 쌍을 충돌 후보로 본다. 결과가 늘 같고 판정 근거를 설명할 수 있다. 한계로 단위 없는 enum 필드 충돌은 규칙이 못 잡아 검토에서 사람이 추가했다

## 제공 자료 사용 방식

- `spec_pkg/`(요구 CSV 3개·인터페이스·하드웨어 yaml), `spec_pkg_invalid/`, `data/queries_dev.jsonl`은 받은 그대로 두고 읽기만 했다
- `data/scenarios_dev/`와 `plant/`는 7단계용이라 이번 범위에서는 쓰지 않았다
- 실제 기관의 명세·장비 이름·비행 데이터는 쓰지 않았다

## 담당과 검토

| 패키지·문서 | 담당 | 검토 |
|---|---|---|
| `avspec/` | soy7yos | soy7yos |
| `avagent/` | soy7yos | soy7yos |
| `avtrace/` | soy7yos | soy7yos |
| `docs/REPORT.md` (판단 기록) | soy7yos | soy7yos |

혼자 진행한 시범이라 생성 실행자와 검토자가 같다. 원래는 다른 사람이 검토해야 하므로 이 점은 한계로 남긴다. 위험·심각도, 충돌 채택 값, 누락 보완 등 판단 기록은 [`docs/REPORT.md`](docs/REPORT.md)에 있다.

## 로그

| 파일 | 내용 |
|---|---|
| `logs/step_1_parse.txt` | 정상·오류 명세 검사 결과와 종료 코드 |
| `logs/step_2_search.txt` | 색인·검색 결과, 놓친 질의 4개, 두 번 실행 해시 |
| `logs/step_3_arch.txt` | live 두 번·replay 두 번, 캐시 없을 때 exit 2, pytest |
| `logs/step_4_trace.txt` | 추적·검사·분류 결과, 두 번 실행 해시, pytest 9 passed |
