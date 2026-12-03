# FCW(전방 충돌 경고) 제어기 — 과제 4 코드

과제 3 상세 설계의 유닛 5개(U-01~U-05)를 Python 3.11 표준 라이브러리만으로 구현하고,
요구사항·설계·구현 대상의 시험 49개를 붙였다. 외부 패키지가 없다 (CR-03, NFR-08).

## 실행

```powershell
python run_tests.py     # 시험 전체 (요구사항 → 설계 → 구현). 모두 통과하면 종료 코드 0
python demo.py          # 가상 시나리오 → 판정 기록(JSON Lines) 출력, 두 번 실행해 재현성 확인
```

## 구성

| 파일 | 내용 |
|------|------|
| `fcw/sensor_validator.py` | U-01 SensorValidator — 센서 유효성·만료 (FR-07, FR-08) |
| `fcw/target_selector.py` | U-02 TargetSelector — 평가 대상 선정 (FR-03~05) |
| `fcw/risk_judge.py` | U-03 RiskJudge — TTC 계산·위험 판정 (FR-10~13) |
| `fcw/warning_controller.py` | U-04 WarningController — 경고 유지·해제·명령 (FR-15~17, IR-01) |
| `fcw/diagnostic_logger.py` | U-05 DiagnosticLogger — 진단·판정 기록 (FR-20, NFR-05, IR-02) |
| `fcw/models.py`, `fcw/common.py` | 공통 자료형, ParameterStore(수치 기준표), DiagnosticSink |
| `fcw/harness.py` | 시험·시연용 최소 연결 (설계의 FcwPipeline 이 아님) |
| `tests/test_requirements.py` | 요구사항 대상 TC-R01~R14 |
| `tests/test_design.py` | 설계 대상 TC-D01~D12 |
| `tests/test_implementation.py` | 구현 대상 TC-I01~I23 |

메서드 이름은 파이썬 관례에 맞춰 설계의 camelCase 를 snake_case 로 옮겼다
(`checkExpiry` → `check_expiry`, `recordCycle` → `record_cycle`, `buildCommand` → `build_command`).

## 결과 (시험결과.txt)

49개 통과 · 구문+분기 커버리지 99% · 시연 출력은 `시연_출력.jsonl`
