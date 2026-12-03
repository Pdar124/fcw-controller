# FCW 제어기 — 유닛 구현과 시험

**FCW(Forward Collision Warning, 전방 충돌 경고) 제어기**의 상세 설계 유닛 5개를 Python으로 구현하고,
요구사항·설계·구현을 각각 겨냥한 시험 사례 49개를 붙인 저장소입니다.
소프트웨어공학(영남대 1194-03) 과제 4의 코드 결과물이며, 과제 1~3에서 정한 범위·요구사항·설계를 따릅니다.

- Python 3.11 이상, **표준 라이브러리만** 사용합니다 (CR-03, NFR-08). `pip install`이 필요 없습니다.
- 시험 49개 모두 통과, 구문+분기 커버리지 99 %, 심은 결함 17종 모두 검출.

## 한눈에 보기

선행 차량과의 거리와 접근 속도로 **TTC(충돌까지 남은 시간) = 거리 ÷ 접근 속도**를 구해 위험 등급을 정하고,
경고 명령(등급·색·문구)과 판정 기록을 내놓습니다.

| 등급 | 코드 | 조건 (초기값) | 표시 |
|------|:----:|---------------|------|
| 정상 | 0 | TTC > 3.0 s (P-01), 또는 선행 차량 없음 | 정상 |
| 주의 | 1 | 1.5 s (P-02) < TTC ≤ 3.0 s | 황색 |
| 위험 | 2 | TTC ≤ 1.5 s | 적색 |
| 판단 불가 | 3 | 센서 무효·만료, 영상 유실, 감지 오류, 연계 실패 | 회색 |

위험 경고는 깜박이지 않도록 **최소 1.0 s 유지(P-08)**하고, 해제 여유 0.3 s(P-09)를 만족한 상태가
**1.0 s 지속(P-10)**되어야만 풀립니다. 판단 불가는 유지 시간과 무관하게 즉시 우선합니다.

## 구조

```
센서 레코드 ─▶ U-01 SensorValidator ─┐
                                      ├─▶ U-03 RiskJudge ─▶ U-04 WarningController ─▶ 경고 명령
감지 결과 ───▶ U-02 TargetSelector ──┘            │                  │
                                                   └──────┬───────────┘
                                                          ▼
                                                 U-05 DiagnosticLogger ─▶ 판정 기록(JSON Lines)
```

설계는 파이프-필터 + 계층 + 저장소 구조입니다. 유닛은 서로를 직접 부르지 않고
입력 자료 → 유닛 → 출력 자료로만 이어지며, 파라미터는 `ParameterStore`에서 호출 시점에 읽습니다
(그래서 `SET_PARAM` 변경이 다음 판정부터 반영됩니다).

| 유닛 | 파일 | 책임 | 관련 요구사항 |
|------|------|------|---------------|
| U-01 `SensorValidator` | `fcw/sensor_validator.py` | 센서 유효성(거리 0 초과~200 m, 속도 ±60 m/s)과 만료(500 ms 초과) 판정 | FR-07, FR-08 |
| U-02 `TargetSelector` | `fcw/target_selector.py` | 신뢰도 기준 이상이면서 자차 차로(ROI) 안에 있는 가장 가까운 대상 선정 | FR-03~05 |
| U-03 `RiskJudge` | `fcw/risk_judge.py` | TTC 계산(소수 둘째 자리 반올림)과 위험 등급 판정 | FR-10~13 |
| U-04 `WarningController` | `fcw/warning_controller.py` | 경고 진입·유지·해제 상태 관리, 경고 명령 생성 (**유일한 상태 유닛**) | FR-15~17, IR-01 |
| U-05 `DiagnosticLogger` | `fcw/diagnostic_logger.py` | 판정·이벤트를 JSON Lines로 기록, 링 버퍼 10,000줄, 출력 오류 복구 | FR-20, NFR-05, IR-02 |

공통 코드:

| 파일 | 내용 |
|------|------|
| `fcw/models.py` | 열거형(등급·사유 코드 등)과 값 객체(불변 dataclass), 차로 다각형 판정 `LaneRoi` |
| `fcw/common.py` | `ParameterStore`(수치 기준표 P-01~P-16, 범위·관계 검사), `DiagnosticSink` |
| `fcw/harness.py` | 시험·시연용 최소 연결. 설계의 `FcwPipeline`이 **아니며**, 유닛을 흐름대로 이어 붙이는 얇은 코드입니다 |

### 구현 메모

- **정확한 수치**: TTC는 `decimal.Decimal`(HALF_UP)로 계산해 부동소수점 오차를 막고,
  차로 다각형 판정은 `Fraction`으로 경계 위의 점도 정확히 가립니다.
- **예외 없이 처리**: 모든 유닛은 잘못된 입력에 예외를 던지지 않고 반환 값의 오류 표시와
  `DiagnosticEvent`로 알립니다 (NFR-03). NaN·무한대·불리언·문자열도 `MALFORMED`로 처리합니다.
- **시간 단위**: 시각과 P-06·P-07은 ms, P-08·P-10은 초입니다. `ParameterStore.get_ms()`가 초를 ms로 환산해
  비교합니다 (아래 [설계 문서와 달라진 점](#설계-문서와-달라진-점) 참고).
- 메서드 이름은 파이썬 관례에 맞춰 설계의 camelCase를 snake_case로 옮겼습니다
  (`checkExpiry` → `check_expiry`, `recordCycle` → `record_cycle`, `buildCommand` → `build_command`).

## 실행

```powershell
python run_tests.py                  # 시험 49개 전체 (요구사항 → 설계 → 구현). 모두 통과하면 종료 코드 0
python demo.py                       # 가상 시나리오를 돌려 판정 기록을 화면에 출력 (두 번 실행해 재현성 확인)
python demo.py out.jsonl             # 판정 기록을 파일로 저장
python tools/mutation_check.py       # 코드에 결함 17종을 하나씩 심어 시험이 잡는지 확인
```

### 사용 예

```python
from decimal import Decimal as D
from fcw.harness import Harness
from fcw.models import BBox, Detection, SensorSample, SensorStatus

h = Harness()                                   # 유닛 5개와 파라미터 저장소를 연결
sample = SensorSample(timestamp_ms=100, lead_present=True,
                      distance_m=D("20"), closing_speed_mps=D("10"),
                      status=SensorStatus.OK, malformed=False)
car = Detection(BBox(D(280), D(300), D(360), D(400)), D("0.9"))   # 자차 차로 안의 차량, 신뢰도 0.9
cmd = h.cycle(100, sample, dets=[car])          # 센서 레코드가 도착한 한 주기
print(cmd.level.name, cmd.reason.name, cmd.ttc_s)   # TTC = 20 / 10 = 2.0 s → CAUTION

h.tick(700)                                     # 센서가 끊긴 P-14 틱: 만료되면 '판단 불가'
print("\n".join(h.writer.lines))                # JSON Lines 판정 기록
```

시연 시나리오(`demo.py`)는 `접근 → 주의 → 위험 → TTC 소폭 회복(위험 유지) → 해제 → 센서 끊김(판단 불가) → 복귀`를 거치고,
그 기록이 [`시연_출력.jsonl`](시연_출력.jsonl)(44줄)에 있습니다. 한 줄의 모양은 다음과 같습니다.

```json
{"seq":1,"kind":"CYCLE","timestamp_ms":100,"distance_m":57.0,"closing_speed_mps":10.0,"ttc_s":5.70,"judge_level":0,"reason":"TTC_SAFE","warning_level":0,"input_source":"SIMULATOR"}
{"seq":18,"kind":"EVENT","timestamp_ms":1700,"event_type":"STATE_CHANGE","source":"F5","detail":"CAUTION->DANGER TTC_CRITICAL"}
```

## 시험

시험은 V-모델의 대응을 따라 세 가지 대상으로 나눴고, 사례마다 ID가 붙어 있습니다.

| 대상 | ID | 수 | 수준 | 파일 | 내용 |
|------|----|:--:|------|------|------|
| 요구사항 | `TC-R01`~`R14` | 14 | 시스템·인수 | `tests/test_requirements.py` | 과제 2의 시험 사례 TC-01~15를 실행. NFR-01(처리 지연 p95 ≤ 100 ms) 포함 |
| 설계 | `TC-D01`~`D12` | 12 | 통합·계약 | `tests/test_design.py` | 상태도 전이 전수, 유닛 간 결합도(AST로 import 검사), 시간 파라미터 단위 일치 등 |
| 구현 | `TC-I01`~`I23` | 23 | 단위·화이트박스 | `tests/test_implementation.py` | 경계값, 반올림, 타이머 초기화, 출력 오류 복구, 링 버퍼 등 |

사용한 기법: 경계값 분석(만료 500 ms, 거리 0·200 m, TTC 1.5·3.0 s 등), 상태 전이 커버리지, 결정표, 변이 검사.

### 결과

[`시험결과.txt`](시험결과.txt)에 사례별 결과와 커버리지가 있습니다.

| 항목 | 결과 |
|------|------|
| 시험 | 49개 중 **49개 통과**, 실패·오류 0 |
| 커버리지 (coverage.py, 구문+분기) | 550문장·118분기 **99 %** — 유닛 5개 파일은 100 %. 부분 분기 2곳은 `common._reject`의 `sink=None`과 `harness`의 `video_valid` 명시 경로 |
| 변이 검사 | 심은 결함 **17종 모두 검출** (경계 ≤→<, ≥→>, 반올림 방식, 타이머 초기화 제거 등) |
| 처리 지연 (NFR-01) | p50 0.12 ms, p95 0.32 ms (기준 100 ms) |
| 요구사항 추적 | 38개 요구사항 중 24개를 시험. 나머지 14개는 이번에 구현하지 않은 구성요소(어댑터, 감지 모델, 영상·센서 동기화기 등)의 몫 |

커버리지를 다시 재려면 `pip install coverage` 후 다음을 실행합니다.

```powershell
coverage run --branch run_tests.py
coverage report -m --include="fcw/*"      # 구현 코드(fcw/)만 집계
```

## 설계 문서와 달라진 점

구현하며 이전 단계 문서와 어긋나는 점 두 가지를 찾아 문서를 고쳤고, 이 코드는 고친 쪽을 따릅니다.

1. **시간 파라미터 단위** — 과제 3 의사코드가 ms 단위 시각과 초 단위 P-08·P-10을 그대로 비교했습니다.
   코드는 `get_ms()`로 환산해 비교합니다 (TC-D10).
2. **해제 여유 경계** — 과제 2의 TC-12 설명 "1.8 s 이하"는 FR-16("P-02를 P-09 이상 초과")과 맞지 않았습니다.
   TTC가 정확히 1.8 s면 1.8 − 1.5 = 0.3이므로 해제 조건을 충족하며, 코드는 FR-16을 따릅니다 (TC-I13의 1.8 s 해제 / 1.79 s 유지).

## 범위와 한계

- 구현한 것은 **유닛 5개와 시험용 하니스**입니다. 영상 입력 어댑터, 차량 감지 모델(VehicleDetector),
  영상·센서 동기화(FrameSensorSynchronizer), 전체 파이프라인(FcwPipeline)은 과제 조건에 따라 구현하지 않았고,
  하니스가 이미 맞춰진 입력을 가정해 대신합니다.
- 시험은 문서의 명세와 코드가 일치하는지 보는 **Verification**입니다. TTC 1.5 s·3.0 s 같은 임계값이
  실제 운전 상황에 적절한지(Validation)는 다음 단계의 과제입니다.

## 폴더 구조

```
fcw/                      구현 (유닛 5개 + 공통 + 하니스)
tests/                    시험 49개 (TC-R / TC-D / TC-I) + 보조 함수
tools/mutation_check.py   변이 검사
run_tests.py              사례 ID별 결과 실행기
demo.py                   시연 시나리오
시험결과.txt              실행 결과와 커버리지
시연_출력.jsonl           시연 판정 기록
```
