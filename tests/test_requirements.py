"""요구사항 대상 시험 (TC-R01 ~ TC-R14) — 시스템 수준의 인수 기준.

과제 2 의 요구사항(FR·NFR·IR·CR)과 '대표 판정 시험 사례'(TC-01~15)를, 유닛을 모두 이은
시험용 하니스(fcw.harness)에 넣어 확인한다. 입력은 센서 레코드와 영상 감지 목록이고,
기대 결과는 요구사항이 말하는 출력(등급·사유·경고 명령·기록)뿐이다. 내부 구조는 보지 않는다.
"""
import json
import time
import unittest

from fcw.harness import Harness
from fcw.models import EventType, ReasonCode, RiskLevel, SensorStatus, WarningCommand
from tests.helpers import det, sample

N, C, W, U = RiskLevel.NORMAL, RiskLevel.CAUTION, RiskLevel.DANGER, RiskLevel.UNKNOWN


def one(sample_, dets=(), start=0, now=100):
    """새 시나리오에서 레코드 1건을 처리한 결과."""
    h = Harness(start_ms=start)
    return h, h.cycle(now, sample_, list(dets) if dets is not None else None)


def cycles(h):
    return [json.loads(l) for l in h.writer.lines if '"kind":"CYCLE"' in l]


class TestRequirements(unittest.TestCase):

    def test_TC_R01_위험_등급_경계값(self):
        """FR-10, FR-12 (과제 2 의 TC-01~04) | TTC 3.0 → 주의, 3.1 → 정상, 1.5 → 위험, 1.6 → 주의."""
        for d, expected, reason in [(30, C, ReasonCode.TTC_WARNING), (31, N, ReasonCode.TTC_SAFE),
                                    (15, W, ReasonCode.TTC_CRITICAL), (16, C, ReasonCode.TTC_WARNING)]:
            with self.subTest(distance=d):
                _, cmd = one(sample(d, 10), [det()])
                self.assertEqual((cmd.level, cmd.reason), (expected, reason))

    def test_TC_R02_비접근은_TTC_없이_정상(self):
        """FR-11 (TC-05, 06) | 상대속도 0 과 음수(멀어짐)는 TTC 를 계산하지 않고 정상."""
        for speed in (0, -5):
            with self.subTest(speed=speed):
                _, cmd = one(sample(20, speed), [det()])
                self.assertEqual((cmd.level, cmd.reason, cmd.ttc_s), (N, ReasonCode.NOT_APPROACHING, None))

    def test_TC_R03_무효_센서값은_판단_불가(self):
        """FR-07, FR-13, FR-17 (TC-07, 08, 10) | 거리 0·결측·200.1 m, 센서 FAULT → 판단 불가, 정상 아님."""
        invalid = [sample(0, 10), sample(None, 10), sample("200.1", 10),
                   sample(30, 10, status=SensorStatus.FAULT)]
        for s in invalid:
            with self.subTest(distance=s.distance_m, status=s.status):
                h, cmd = one(s, [det()])
                self.assertEqual((cmd.level, cmd.reason), (U, ReasonCode.INPUT_INVALID))
                self.assertNotEqual(cmd.level, N)
                self.assertEqual(int(cmd.level), 3)                 # 정상(0)과 다른 별도 코드 (FR-17)
                self.assertTrue(h.sink.of_type(EventType.INPUT_MISSING))

    def test_TC_R04_센서_갱신이_끊기면_판단_불가(self):
        """FR-08 (TC-09) | 마지막 수신 후 500 ms 까지는 판단 유지, 600 ms 에는 판단 불가."""
        h = Harness()
        h.cycle(100, sample(30, 10), [det()])
        self.assertIsNone(h.tick(600))                              # 500 ms 경과: 아직 만료 아님
        cmd = h.tick(700)                                           # 600 ms 경과
        self.assertEqual((cmd.level, cmd.reason), (U, ReasonCode.INPUT_INVALID))
        self.assertTrue(h.sink.of_type(EventType.INPUT_MISSING))
        cmd = h.cycle(800, sample(40, 10), [det()])                 # 센서가 돌아오면 일반 규칙
        self.assertEqual(cmd.level, N)

    def test_TC_R05_대상이_없으면_경고_없이_정상(self):
        """FR-05, FR-15 (TC-11) | 영상 대상 없음 + lead_present=false → 정상, 경고 미생성."""
        h, cmd = one(sample(None, None, lead=False), [])
        self.assertEqual((cmd.level, cmd.reason, cmd.ttc_s), (N, ReasonCode.NO_TARGET, None))
        self.assertIsNone(cmd.color)                                # 경고 색 없음
        self.assertEqual(cmd.message, "정상")
        self.assertFalse(h.sink.of_type(EventType.STATE_CHANGE))    # 상태 변화도 없음

    def test_TC_R06_감지_실패는_정상으로_넘기지_않는다(self):
        """FR-13, FR-20 (TC-15) | 영상 대상 없음 + lead_present=true, 20 m → 판단 불가 + DETECT_FAIL."""
        h, cmd = one(sample(20, 10), [])
        self.assertEqual((cmd.level, cmd.reason), (U, ReasonCode.DETECT_MISMATCH))
        events = h.sink.of_type(EventType.DETECT_FAIL)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].source, "F4")
        # 반대로 영상에는 있는데 센서가 '없음'이어도(오검출) 정상이 아니다
        _, cmd = one(sample(None, None, lead=False), [det()])
        self.assertEqual((cmd.level, cmd.reason), (U, ReasonCode.DETECT_MISMATCH))

    def test_TC_R07_위험_경고는_해제_여유가_없으면_유지(self):
        """FR-16 (TC-12) | 위험 뒤 TTC 1.7 s 가 3 s 지속 → 위험 유지 (1.7 − 1.5 = 0.2 < 0.3)."""
        h = Harness()
        self.assertEqual(h.cycle(100, sample(14, 10), [det()]).level, W)      # TTC 1.4
        for k in range(1, 31):
            cmd = h.cycle(100 + 100 * k, sample(17, 10), [det()])            # TTC 1.7
            self.assertEqual(cmd.level, W, msg=f"t={100 + 100 * k}")

    def test_TC_R08_위험_경고는_1초_뒤_주의로_해제(self):
        """FR-16 (TC-13) | 위험 뒤 TTC 1.9 s 가 1.0 s 지속 → 주의(1). 그 전에는 위험."""
        h = Harness()
        h.cycle(100, sample(14, 10), [det()])
        levels = {}
        for t in range(200, 1301, 100):                              # TTC 1.9 가 200 ms 부터
            levels[t] = h.cycle(t, sample(19, 10), [det()]).level
        self.assertEqual(levels[1100], W)                            # 0.9 s 지속
        self.assertEqual(levels[1200], C)                            # 1.0 s 지속 → 해제
        self.assertEqual(cycles(h)[-1]["warning_level"], 1)

    def test_TC_R09_같은_시나리오는_같은_결과(self):
        """NFR-04 (TC-14) | 같은 시나리오를 두 번 실행하면 판정·경고 코드 기록이 완전히 일치."""
        script = ([(100 * k, sample(30 - k, 10), [det()]) for k in range(1, 20)]
                  + [(2100, sample(0, 10), [det()]), (2200, sample(40, 10), []),
                     (2300, sample(20, 10), [det()])])

        def run():
            h = Harness()
            for t, s, d in script:
                h.cycle(t, s, d)
            h.tick(3000)
            return "\n".join(h.writer.lines).encode("utf-8")

        a, b = run(), run()
        self.assertGreater(len(a), 1000)
        self.assertEqual(a, b)

    def test_TC_R10_임계값_설정과_거부(self):
        """FR-14 | 범위 밖·P-02 ≥ P-01 은 거부하고 오류 이벤트, 범위 안은 다음 판정부터 반영."""
        h = Harness()
        self.assertFalse(h.params.set("P-01", 6)[0])
        self.assertFalse(h.params.set("P-02", 3.5)[0])
        self.assertEqual(len(h.sink.of_type(EventType.CONFIG_ERROR)), 2)
        self.assertEqual(h.cycle(100, sample(25, 10), [det()]).level, C)       # TTC 2.5, 기본 임계값
        self.assertTrue(h.params.set("P-01", 2.0)[0])
        self.assertEqual(h.cycle(200, sample(25, 10), [det()]).level, N)       # 바뀐 임계값

    def test_TC_R11_경고_명령은_HMI_규약을_따른다(self):
        """IR-01, NFR-06, FR-15 | 등급 코드·사유·TTC(소수 첫째 자리)·타임스탬프·문구, 주의 황색·위험 적색."""
        _, caution = one(sample("22.5", 10), [det()])                          # TTC 2.25 → 2.3
        self.assertEqual((caution.level, caution.reason, caution.ttc_s.as_tuple().exponent),
                         (C, ReasonCode.TTC_WARNING, -1))
        self.assertEqual((str(caution.ttc_s), caution.timestamp_ms, caution.color), ("2.3", 100, "황색"))
        _, danger = one(sample(12, 10), [det()])
        self.assertEqual((danger.level, danger.color), (W, "적색"))
        self.assertNotEqual(caution.message, danger.message)
        _, unknown = one(sample(0, 10), [det()])
        self.assertEqual(unknown.color, "회색")
        _, normal = one(sample(60, 10), [det()])                               # 정상: 경고 없이 코드 0
        self.assertEqual((int(normal.level), normal.color), (0, None))

    def test_TC_R12_판정_기록은_줄_단위_구조화_형식(self):
        """FR-20, NFR-05, IR-02 | 모든 판정 주기에 기록 1건, 시각·거리·속도·TTC·등급·경고 코드 포함, 줄마다 JSON."""
        h = Harness()
        steps = [(100, sample(30, 10)), (200, sample(14, 10)), (300, sample(0, 10)), (400, sample(25, 10))]
        for t, s in steps:
            h.cycle(t, s, [det()])
        rows = cycles(h)
        self.assertEqual(len(rows), len(steps))                                # 판정 주기마다 정확히 1건
        required = {"seq", "kind", "timestamp_ms", "distance_m", "closing_speed_mps",
                    "ttc_s", "judge_level", "reason", "warning_level"}
        for row in rows:
            self.assertTrue(required <= set(row))
        self.assertEqual([r["timestamp_ms"] for r in rows], [100, 200, 300, 400])
        for line in h.writer.lines:                                            # 줄 하나 = 객체 하나
            self.assertIsInstance(json.loads(line), dict)

    def test_TC_R13_차량_제어_명령이_없고_입력_출처가_구분된다(self):
        """CR-01, CR-02 | 출력에 제동·가속·조향 필드가 없고, 기록은 입력 출처를 SIMULATOR 로 밝힌다."""
        fields = set(WarningCommand.__dataclass_fields__)
        self.assertEqual(fields, {"level", "reason", "ttc_s", "timestamp_ms", "message", "color"})
        for banned in ("brake", "accel", "throttle", "steer", "torque"):
            self.assertFalse(any(banned in f for f in fields))
        h = Harness()
        h.cycle(100, sample(20, 10), [det()])
        self.assertTrue(all(r["input_source"] == "SIMULATOR" for r in cycles(h)))


    def test_TC_R14_경고_지연은_100ms_이내(self):
        """NFR-01 | 센서값 수신~경고 명령 생성 시간의 95 백분위가 P-12(100 ms) 이내 (영상 추론은 별도 경로)."""
        h = Harness()
        s, d = sample(20, 10), [det()]
        times = []
        for k in range(1, 2001):
            t0 = time.perf_counter()
            h.cycle(100 * k, s, d)
            times.append((time.perf_counter() - t0) * 1000)
        times.sort()
        p95 = times[int(len(times) * 0.95) - 1]
        self.assertLess(p95, 100, msg=f"p95 = {p95:.3f} ms")


if __name__ == "__main__":
    unittest.main()
