"""구현 대상 시험 (TC-I01 ~ TC-I23) — 코드 수준 단위 시험.

과제 3 의 유닛별 '단위 시험 기준'(UT-01-1 ~ UT-05-7)을 실행 가능한 시험으로 옮기고,
코드를 보고 알 수 있는 분기(비정상 입력, 반올림 방식, 다각형 경계, 버퍼 한계)를 더했다.
"""
import json
import os
import tempfile
import unittest
from decimal import Decimal as D

from fcw import (DiagnosticLogger, FileLineWriter, ListSink, MemoryLineWriter,
                 ParameterStore, RiskJudge, SensorValidator, TargetSelector,
                 WarningController)
from fcw.harness import DEFAULT_ROI
from fcw.models import (BBox, CycleRecord, Detection, DiagnosticEvent, EventType,
                        InvalidReason, LaneRoi, ReasonCode, RiskLevel, SensorStatus)
from tests.helpers import det, feed, fused, jd, sample, unknown


def make_validator(start=0):
    sink = ListSink()
    v = SensorValidator(ParameterStore(sink), sink)
    v.reset(start)
    return v, sink


def make_selector():
    sink = ListSink()
    return TargetSelector(DEFAULT_ROI, ParameterStore(sink), sink), sink


def make_judge():
    sink = ListSink()
    return RiskJudge(ParameterStore(sink), sink), sink


def make_warning():
    sink = ListSink()
    params = ParameterStore(sink)
    return WarningController(params, sink), sink, params


# ============================================================ U-01 SensorValidator
class TestSensorValidator(unittest.TestCase):

    def test_TC_I01_정상_경로와_선행차량_없음(self):
        """UT-01-1, UT-01-7 | 정상 레코드·lead=false(거리·속도 공란)는 유효."""
        v, sink = make_validator()
        r = v.validate(sample(30, 10), 100)
        self.assertTrue(r.valid)
        self.assertEqual(r.reason, InvalidReason.NONE)
        r = v.validate(sample(None, None, lead=False), 200)
        self.assertTrue(r.valid)
        self.assertEqual(sink.events, [])

    def test_TC_I02_거리와_속도의_경계값(self):
        """UT-01-2, 01-3, 01-4 | 0 m·결측, 200.0/200.1 m, 60.0/60.1 m/s."""
        v, sink = make_validator()
        cases = [
            (sample(0, 10), False, InvalidReason.DISTANCE_RANGE),
            (sample(None, 10), False, InvalidReason.MALFORMED),
            (sample("0.01", 10), True, InvalidReason.NONE),
            (sample("200.0", 10), True, InvalidReason.NONE),
            (sample("200.1", 10), False, InvalidReason.DISTANCE_RANGE),
            (sample(30, "60.0"), True, InvalidReason.NONE),
            (sample(30, "60.1"), False, InvalidReason.SPEED_RANGE),
            (sample(30, "-60.1"), False, InvalidReason.SPEED_RANGE),
            (sample(30, None), False, InvalidReason.MALFORMED),
        ]
        for s, valid, reason in cases:
            with self.subTest(dist=s.distance_m, speed=s.closing_speed_mps):
                r = v.validate(s, 100)
                self.assertEqual((r.valid, r.reason), (valid, reason))
        # 범위 오류도 event_type 은 INPUT_MISSING, 세부 사유는 detail (설계 결정 4)
        self.assertTrue(all(e.event_type == EventType.INPUT_MISSING for e in sink.events))
        self.assertIn("DISTANCE_RANGE", [e.detail for e in sink.events])

    def test_TC_I03_상태_불량과_비정상_입력(self):
        """UT-01-5 + 방어 분기 | FAULT/DEGRADED, 형식 오류, NaN·문자열은 예외 없이 무효."""
        v, _ = make_validator()
        for st in (SensorStatus.FAULT, SensorStatus.DEGRADED):
            with self.subTest(status=st):
                r = v.validate(sample(30, 10, status=st), 100)
                self.assertEqual((r.valid, r.reason), (False, InvalidReason.STATUS_NOT_OK))
        self.assertEqual(v.validate(sample(30, 10, malformed=True), 100).reason,
                         InvalidReason.MALFORMED)
        self.assertEqual(v.validate(sample(30, 10, status=None), 100).reason,
                         InvalidReason.MALFORMED)
        self.assertEqual(v.validate(sample(30, 10, lead=None), 100).reason,
                         InvalidReason.MALFORMED)
        self.assertEqual(v.validate(None, 100).reason, InvalidReason.MALFORMED)
        bad = sample(30, 10)
        for value in (float("nan"), "abc", float("inf"), True):
            with self.subTest(value=value):
                broken = type(bad)(0, True, value, D(10), SensorStatus.OK)
                self.assertEqual(v.validate(broken, 100).reason, InvalidReason.MALFORMED)

    def test_TC_I04_만료_경계와_1회_보고(self):
        """UT-01-6, UT-01-8 | 500 ms 는 만료 아님, 600 ms 는 만료, 이벤트는 1건."""
        v, sink = make_validator()
        v.validate(sample(30, 10), 1000)
        self.assertIsNone(v.check_expiry(1500))               # 정확히 500 ms
        self.assertIsNone(v.check_expiry(1000))
        self.assertEqual(v.check_expiry(1501).reason, InvalidReason.EXPIRED)
        for now in (1600, 1700, 1800):                        # 연속 호출
            r = v.check_expiry(now)
            self.assertEqual((r.valid, r.reason, r.sample), (False, InvalidReason.EXPIRED, None))
        self.assertEqual(len(sink.of_type(EventType.INPUT_MISSING)), 1)
        # 새 레코드가 오면 다시 감시가 시작되고, 다음 만료는 새로 보고된다
        v.validate(sample(30, 10), 2000)
        self.assertIsNone(v.check_expiry(2400))
        self.assertIsNotNone(v.check_expiry(2600))
        self.assertEqual(len(sink.of_type(EventType.INPUT_MISSING)), 2)


# ============================================================ U-02 TargetSelector
class TestTargetSelector(unittest.TestCase):

    def test_TC_I05_신뢰도_경계_대상없음_감지오류(self):
        """UT-02-1, 02-2, 02-7 | 0.49 제외/0.50 선정, 대상 없음, dets=None."""
        sel, sink = make_selector()
        r = sel.select(1, 100, [])
        self.assertEqual((r.present, r.detector_fault), (False, False))
        self.assertFalse(sel.select(2, 100, [det(conf="0.49")]).present)
        self.assertTrue(sel.select(3, 100, [det(conf="0.50")]).present)
        self.assertEqual(sink.events, [])
        r = sel.select(4, 100, None)
        self.assertEqual((r.present, r.detector_fault), (False, True))
        self.assertEqual(len(sink.of_type(EventType.DETECT_FAIL)), 1)

    def test_TC_I06_가장_가까운_차량과_차로_조건(self):
        """UT-02-3, 02-4 | y2 가 큰 쪽 선정, 차로 밖 차량은 제외."""
        sel, _ = make_selector()
        near, far = det(y1=300, y2=400), det(y1=280, y2=380)
        self.assertEqual(sel.select(1, 0, [far, near]).bbox.y2, 400)
        out_of_lane = det(x1=10, x2=60, y1=380, y2=470)       # y2 는 가장 크지만 차로 밖
        r = sel.select(2, 0, [out_of_lane, far])
        self.assertTrue(r.present)
        self.assertEqual(r.bbox.y2, 380)
        self.assertFalse(sel.select(3, 0, [out_of_lane]).present)

    def test_TC_I07_동점_규칙과_결정성(self):
        """UT-02-5, 02-6, 02-8 | y2 같으면 신뢰도, 모두 같으면 먼저 온 차량, 반복 호출 동일."""
        sel, _ = make_selector()
        a, b = det(conf="0.8"), det(conf="0.9")
        self.assertEqual(sel.select(1, 0, [a, b]).confidence, D("0.9"))
        self.assertEqual(sel.select(1, 0, [b, a]).confidence, D("0.9"))
        first = det(x1=280, x2=360, conf="0.8")
        second = det(x1=300, x2=380, conf="0.8")               # y2·신뢰도 같음, x 만 다름
        self.assertEqual(sel.select(1, 0, [first, second]).bbox.x1, 280)
        self.assertEqual(sel.select(1, 0, [second, first]).bbox.x1, 300)
        dets = [a, b]
        self.assertEqual(sel.select(7, 0, dets), sel.select(7, 0, dets))

    def test_TC_I08_차로_다각형_경계와_잘못된_상자(self):
        """white-box | LaneRoi.contains 의 변·꼭짓점·바깥, 비정상 경계 상자 무시."""
        roi = DEFAULT_ROI
        cases = [((320, 300), True), ((260, 240), True),      # 안쪽, 꼭짓점
                 ((320, 240), True), ((320, 480), True),      # 윗변·아랫변 위
                 ((190, 360), True),                          # 왼쪽 빗변 위 (120,480)-(260,240)
                 ((100, 300), False), ((320, 239), False), ((320, 481), False)]
        for (x, y), expected in cases:
            with self.subTest(point=(x, y)):
                self.assertEqual(roi.contains(x, y), expected)
        self.assertFalse(LaneRoi(((D(0), D(0)), (D(1), D(1)))).contains(0, 0))  # 점 2개는 다각형 아님
        sel, _ = make_selector()
        self.assertFalse(sel.select(1, 0, [det(x1=360, x2=280)]).present)       # x1 > x2
        self.assertFalse(sel.select(1, 0, [det(y1=400, y2=300)]).present)       # y1 > y2
        no_coord = Detection(BBox(None, D(300), D(360), D(400)), D("0.9"))      # 좌표 결측
        no_box = Detection(None, D("0.9"))                                      # 상자 자체가 없음
        self.assertFalse(sel.select(1, 0, [no_coord, no_box]).present)


# ============================================================ U-03 RiskJudge
class TestRiskJudge(unittest.TestCase):

    def test_TC_I09_TTC_경계값과_비접근(self):
        """UT-03-1 ~ 03-5 | 3.0/3.1/1.5/1.6 s 경계, 속도 0 과 음수는 비접근."""
        judge, _ = make_judge()
        cases = [
            ((30, 10), RiskLevel.CAUTION, ReasonCode.TTC_WARNING, D("3.00")),
            ((31, 10), RiskLevel.NORMAL, ReasonCode.TTC_SAFE, D("3.10")),
            ((15, 10), RiskLevel.DANGER, ReasonCode.TTC_CRITICAL, D("1.50")),
            ((16, 10), RiskLevel.CAUTION, ReasonCode.TTC_WARNING, D("1.60")),
            ((20, 0), RiskLevel.NORMAL, ReasonCode.NOT_APPROACHING, None),
            ((20, -5), RiskLevel.NORMAL, ReasonCode.NOT_APPROACHING, None),
        ]
        for (d, v), level, reason, ttc in cases:
            with self.subTest(dist=d, speed=v):
                r = judge.judge(fused(d, v))
                self.assertEqual((r.level, r.reason, r.ttc_s), (level, reason, ttc))

    def test_TC_I10_TTC_반올림은_HALF_UP(self):
        """UT-03-9 + white-box | 14.96/10 → 1.50(위험), 15.05/10 → 1.51(주의, HALF_EVEN 이면 1.50)."""
        judge, _ = make_judge()
        r = judge.judge(fused("14.96", 10))
        self.assertEqual((r.ttc_s, r.level), (D("1.50"), RiskLevel.DANGER))
        r = judge.judge(fused("15.05", 10))
        self.assertEqual((r.ttc_s, r.level), (D("1.51"), RiskLevel.CAUTION))
        self.assertEqual(RiskJudge.compute_ttc(D("1"), D("3")), D("0.33"))
        self.assertEqual(RiskJudge.compute_ttc(D("2"), D("3")), D("0.67"))
        # 부동소수점이었다면 오차가 날 수 있는 값도 십진수라 정확하다
        self.assertEqual(RiskJudge.compute_ttc(D("0.3"), D("0.1")), D("3.00"))

    def test_TC_I11_판정_규칙의_우선순위(self):
        """UT-03-6, 03-7, 03-8, 03-10 | 1행(무효) > 2행(불일치) > 3행(대상 없음)."""
        judge, _ = make_judge()
        for d in (0, "200.1"):
            with self.subTest(sensor_invalid=d):
                r = judge.judge(fused(d, 10, valid=False))
                self.assertEqual((r.level, r.reason), (RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID))
        r = judge.judge(fused(20, 10, video_valid=False))                 # 센서 정상이어도 1행 우선
        self.assertEqual((r.level, r.reason), (RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID))
        r = judge.judge(fused(20, 10, sync_ok=False))
        self.assertEqual(r.reason, ReasonCode.INPUT_INVALID)
        r = judge.judge(fused(lead=False, present=False))
        self.assertEqual((r.level, r.reason, r.ttc_s), (RiskLevel.NORMAL, ReasonCode.NO_TARGET, None))
        r = judge.judge(fused(20, 10, present=False))                      # 센서 있음·영상 없음
        self.assertEqual((r.level, r.reason), (RiskLevel.UNKNOWN, ReasonCode.DETECT_MISMATCH))
        r = judge.judge(fused(lead=False, present=True))                   # 센서 없음·영상 있음
        self.assertEqual((r.level, r.reason), (RiskLevel.UNKNOWN, ReasonCode.DETECT_MISMATCH))
        # 어떤 입력 오류도 정상(NORMAL)으로 판정되지 않는다 (FR-13)
        r = judge.judge(fused(lead=False, present=False, valid=False))
        self.assertEqual(r.level, RiskLevel.UNKNOWN)
        # 방어 분기: 유효 표시인데 거리·속도가 비어 있으면(계약 위반) 정상이 아니라 판단 불가
        r = judge.judge(fused(None, None, lead=True, present=True))
        self.assertEqual((r.level, r.reason), (RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID))

    def test_TC_I12_DETECT_FAIL_1회_보고와_결정성(self):
        """UT-03-8, 03-11 | 불일치가 이어져도 보고 1건, 같은 입력은 같은 결과(evaluate 는 순수)."""
        judge, sink = make_judge()
        for _ in range(3):
            judge.judge(fused(20, 10, present=False))
        self.assertEqual(len(sink.of_type(EventType.DETECT_FAIL)), 1)
        judge.judge(fused(30, 10))                                         # 정상 판정이 끼면
        judge.judge(fused(20, 10, present=False))                          # 새로 나타난 불일치는 다시 보고
        self.assertEqual(len(sink.of_type(EventType.DETECT_FAIL)), 2)
        n = len(sink.events)
        x = fused(30, 10)
        self.assertEqual(judge.evaluate(x), judge.evaluate(x))
        self.assertEqual(len(sink.events), n)                              # evaluate 는 부수 효과 없음

    def test_TC_I21_바뀐_임계값은_다음_판정부터(self):
        """white-box | classify 는 호출 시점에 ParameterStore 를 읽는다."""
        sink = ListSink()
        params = ParameterStore(sink)
        judge = RiskJudge(params, sink)
        self.assertEqual(judge.judge(fused(25, 10)).level, RiskLevel.CAUTION)   # TTC 2.5
        self.assertTrue(params.set("P-01", 2)[0])
        self.assertEqual(judge.judge(fused(25, 10)).level, RiskLevel.NORMAL)


# ============================================================ U-04 WarningController
class TestWarningController(unittest.TestCase):

    def test_TC_I13_위험_진입_유지_해제(self):
        """UT-04-1, 04-2, 04-3 | 즉시 진입, 1.7 s 는 유지, 1.9 s 는 1.0 s 뒤 해제."""
        w, sink, _ = make_warning()
        cmd = w.update(jd("1.4", 0))
        self.assertEqual(cmd.level, RiskLevel.DANGER)
        self.assertEqual([e.detail for e in sink.of_type(EventType.STATE_CHANGE)],
                         ["NORMAL->DANGER TTC_CRITICAL"])
        levels = feed(w, "1.7", 100, 3100)                    # 1.7 − 1.5 = 0.2 < 0.3
        self.assertTrue(all(l == RiskLevel.DANGER for l in levels.values()))

        w2, _, _ = make_warning()
        w2.update(jd("1.4", 0))
        levels = feed(w2, "1.9", 100, 1100)                   # 1.9 − 1.5 = 0.4 ≥ 0.3
        self.assertEqual(levels[1000], RiskLevel.DANGER)
        self.assertEqual(levels[1100], RiskLevel.CAUTION)     # 100 ms 부터 1.0 s 지속 → 1100 ms 해제
        self.assertTrue(all(l == RiskLevel.DANGER for t, l in levels.items() if t < 1100))

        # 해제 여유 경계: 1.8 − 1.5 = 0.3 은 'P-09 이상'이므로 해제 조건 충족, 1.79 는 미충족 (FR-16)
        w3, _, _ = make_warning()
        w3.update(jd("1.4", 0))
        self.assertEqual(feed(w3, "1.8", 100, 1100)[1100], RiskLevel.CAUTION)
        w4, _, _ = make_warning()
        w4.update(jd("1.4", 0))
        self.assertTrue(all(l == RiskLevel.DANGER for l in feed(w4, "1.79", 100, 3100).values()))

    def test_TC_I14_타이머_초기화_최소_유지_무한대(self):
        """UT-04-4, 04-6, 04-7 | 조건이 깨지면 처음부터, P-08=3.0 s, TTC 정의 안 됨(무한대)."""
        w, _, _ = make_warning()
        w.update(jd("1.4", 0))
        feed(w, "1.9", 100, 900)                              # 0.9 s 지속
        self.assertEqual(w.update(jd("1.7", 1000)).level, RiskLevel.DANGER)   # 조건 깨짐 → 초기화
        levels = feed(w, "1.9", 1100, 2100)
        self.assertEqual(levels[2000], RiskLevel.DANGER)      # 1100 부터 다시 센다
        self.assertEqual(levels[2100], RiskLevel.CAUTION)

        w, _, params = make_warning()                         # P-08 최소 유지
        self.assertTrue(params.set("P-08", 3)[0])
        w.update(jd("1.4", 0))
        levels = feed(w, "2.5", 100, 3000)
        self.assertEqual(levels[2900], RiskLevel.DANGER)
        self.assertEqual(levels[3000], RiskLevel.CAUTION)     # 진입 3.0 s 뒤에야 해제

        w, _, _ = make_warning()                              # 대상 없음 = TTC 무한대
        w.update(jd("1.4", 0))
        levels = {t: w.update(jd(None, t)).level for t in range(100, 1101, 100)}
        self.assertEqual(levels[1000], RiskLevel.DANGER)
        self.assertEqual(levels[1100], RiskLevel.NORMAL)

    def test_TC_I15_판단_불가는_즉시_우선(self):
        """UT-04-5, 04-9 | 위험 중에도 즉시 3, 이후 정상이면 바로 0, 같은 열은 같은 출력."""
        def run():
            w, _, _ = make_warning()
            out = [w.update(jd("1.4", 0)).level, w.update(unknown(100)).level,
                   w.update(jd("5.0", 200)).level]
            return w, out
        w, out = run()
        self.assertEqual(out, [RiskLevel.DANGER, RiskLevel.UNKNOWN, RiskLevel.NORMAL])
        self.assertEqual(out, run()[1])                       # 재현성
        self.assertEqual(w.out_level, RiskLevel.NORMAL)       # 읽기 전용 접근자
        # 판단 불가가 위험 유지 타이머를 버렸으므로 새 위험 진입부터 다시 센다
        w.update(jd("1.4", 300))
        levels = feed(w, "1.9", 400, 1400)
        self.assertEqual(levels[1300], RiskLevel.DANGER)
        self.assertEqual(levels[1400], RiskLevel.CAUTION)

    def test_TC_I16_경고_문구_색상_TTC_자릿수(self):
        """UT-04-8 | 등급별 문구·색상, TTC 는 소수 첫째 자리(HALF_UP), 없으면 None."""
        w, _, _ = make_warning()
        cmd = w.update(jd("2.45", 0))                         # 판정 TTC 2.45 → 명령 2.5
        self.assertEqual((cmd.level, cmd.color, cmd.ttc_s), (RiskLevel.CAUTION, "황색", D("2.5")))
        self.assertTrue(cmd.message.startswith("주의"))
        cmd = w.update(jd(None, 100))
        self.assertEqual((cmd.level, cmd.color, cmd.ttc_s, cmd.message), (RiskLevel.NORMAL, None, None, "정상"))
        cmd = w.update(unknown(200))
        self.assertEqual((cmd.level, cmd.color), (RiskLevel.UNKNOWN, "회색"))
        self.assertTrue(cmd.message.startswith("판단 불가"))
        cmd = w.update(jd("1.2", 300))
        self.assertEqual((cmd.level, cmd.color), (RiskLevel.DANGER, "적색"))
        self.assertEqual(cmd.ttc_s, D("1.2"))


# ============================================================ U-05 DiagnosticLogger
def new_logger(capacity=10_000):
    writer = MemoryLineWriter()
    return DiagnosticLogger(writer, capacity), writer


def cycle(ts, dist=20, speed=10, ttc="2.00", jl=RiskLevel.CAUTION, wl=RiskLevel.CAUTION):
    return CycleRecord(ts, D(str(dist)), D(str(speed)), D(str(ttc)), jl, ReasonCode.TTC_WARNING, wl)


class TestDiagnosticLogger(unittest.TestCase):

    def test_TC_I17_이벤트와_판정_기록_형식(self):
        """UT-05-1, 05-2, 05-4, 05-7 | 줄당 JSON 1개, 순번 연속, 필드 순서·표기 고정."""
        log, w = new_logger()
        log.report(DiagnosticEvent(1200, EventType.INPUT_MISSING, "F3", "EXPIRED"))
        for ts in (1300, 1400, 1500):
            log.record_cycle(cycle(ts, jl=RiskLevel.CAUTION, wl=RiskLevel.DANGER))
        self.assertEqual(
            w.lines[0],
            '{"seq":1,"kind":"EVENT","timestamp_ms":1200,"event_type":"INPUT_MISSING",'
            '"source":"F3","detail":"EXPIRED"}')
        self.assertEqual(
            w.lines[1],
            '{"seq":2,"kind":"CYCLE","timestamp_ms":1300,"distance_m":20.0,"closing_speed_mps":10.0,'
            '"ttc_s":2.00,"judge_level":1,"reason":"TTC_WARNING","warning_level":2,'
            '"input_source":"SIMULATOR"}')
        objs = [json.loads(line) for line in w.lines]        # 줄 하나 = 객체 하나, 파싱 오류 없음
        self.assertEqual([o["seq"] for o in objs], [1, 2, 3, 4])
        cycles = [o for o in objs if o["kind"] == "CYCLE"]
        self.assertEqual(len(cycles), 3)
        self.assertTrue(all(o["input_source"] == "SIMULATOR" for o in cycles))   # CR-02
        self.assertNotEqual(cycles[0]["judge_level"], cycles[0]["warning_level"])
        log.record_cycle(CycleRecord(1600, None, None, None, RiskLevel.UNKNOWN,
                                     ReasonCode.INPUT_INVALID, RiskLevel.UNKNOWN))
        self.assertIn('"distance_m":null,"closing_speed_mps":null,"ttc_s":null', w.lines[-1])
        log.report(DiagnosticEvent(1, EventType.CONFIG_ERROR, "F4", '한글 "따옴표"\n줄바꿈'))
        self.assertEqual(json.loads(w.lines[-1])["detail"], '한글 "따옴표"\n줄바꿈')

    def test_TC_I18_같은_입력은_바이트까지_같은_출력(self):
        """UT-05-3 | reset 후 같은 시나리오를 다시 기록하면 출력이 동일."""
        log, w = new_logger()

        def scenario():
            log.report(DiagnosticEvent(100, EventType.STATE_CHANGE, "F5", "NORMAL->CAUTION TTC_WARNING"))
            log.record_cycle(cycle(100))
            log.record_cycle(cycle(200, dist="14.96", ttc="1.50", jl=RiskLevel.DANGER, wl=RiskLevel.DANGER))

        scenario()
        first = "\n".join(w.lines).encode("utf-8")
        log.reset()
        w.lines.clear()
        scenario()
        self.assertEqual(first, "\n".join(w.lines).encode("utf-8"))

    def test_TC_I19_출력기_오류_복구와_버퍼_한계(self):
        """UT-05-5, 05-6 | IOError 중에도 예외 없음·복구 후 순서대로 출력, 용량 초과 시 오래된 줄 폐기."""
        log, w = new_logger()
        log.record_cycle(cycle(100))
        w.fail = True
        for ts in (200, 300, 400):                            # 예외가 밖으로 나오지 않아야 한다
            log.record_cycle(cycle(ts))
        self.assertEqual(len(w.lines), 1)
        w.fail = False
        log.record_cycle(cycle(500))                          # 복구 → 보관한 줄이 먼저, 순서대로
        seqs = [json.loads(line)["seq"] for line in w.lines]
        self.assertEqual(seqs, [1, 2, 3, 4, 5])
        self.assertEqual(log.dropped_count(), 0)

        log, w = new_logger(capacity=3)                       # 용량 3줄
        w.fail = True
        for ts in range(100, 1100, 100):                      # 10건 (첫 건은 실패하며 버퍼로)
            log.record_cycle(cycle(ts))
        self.assertGreater(log.dropped_count(), 0)
        w.fail = False
        log.flush()
        seqs = [json.loads(line)["seq"] for line in w.lines]
        self.assertEqual(seqs, sorted(seqs))                  # 남은 줄은 순서가 유지된다
        self.assertEqual(seqs[-1], 10)
        self.assertEqual(len(seqs) + log.dropped_count(), 10)

    def test_TC_I22_close_는_남은_줄을_내보내고_실패해도_던지지_않는다(self):
        """white-box | flush()/close() 가 보관 중인 줄을 출력하고 출력기를 닫는다. 닫다 실패해도 예외 없음."""
        log, w = new_logger()
        w.fail = True
        log.record_cycle(cycle(100))
        w.fail = False
        log.close()
        self.assertEqual(len(w.lines), 1)

        class BadCloser(MemoryLineWriter):
            def flush(self):
                raise OSError("flush 실패")

            def close(self):
                raise OSError("close 실패")

        log = DiagnosticLogger(BadCloser())
        log.record_cycle(cycle(100))
        log.close()                                           # 예외가 나오면 시험 실패

    def test_TC_I23_파일_출력기는_UTF8_줄_단위로_쓴다(self):
        """white-box | FileLineWriter: 한글 포함 줄을 UTF-8·LF 로 기록, 줄마다 JSON 파싱 가능."""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "diag.jsonl")
            log = DiagnosticLogger(FileLineWriter(path))
            log.report(DiagnosticEvent(100, EventType.STATE_CHANGE, "F5", "정상->주의"))
            log.record_cycle(cycle(100))
            log.close()
            raw = open(path, "rb").read()
        self.assertNotIn(b"\r", raw)
        rows = [json.loads(line) for line in raw.decode("utf-8").splitlines()]
        self.assertEqual([r["seq"] for r in rows], [1, 2])
        self.assertEqual(rows[0]["detail"], "정상->주의")


# ============================================================ 지원: ParameterStore
class TestParameterStore(unittest.TestCase):

    def test_TC_I20_설정_범위와_P01_P02_관계(self):
        """FR-14 지원 | 범위 밖·고정·알 수 없는 ID·P-02 ≥ P-01 은 거부하고 CONFIG_ERROR."""
        sink = ListSink()
        p = ParameterStore(sink)
        self.assertEqual(p.get("P-01"), D("3.0"))
        self.assertEqual(p.get_ms("P-08"), 1000)              # s → ms
        self.assertEqual(p.get_ms("P-06"), 500)
        for pid, value in [("P-01", 5.1), ("P-01", 1.9), ("P-02", 3.1), ("P-02", 0.9),
                           ("P-02", 3.0), ("P-01", 1.5), ("P-04", 100), ("P-99", 1), ("P-03", "x")]:
            with self.subTest(pid=pid, value=value):
                ok, _ = p.set(pid, value)
                self.assertFalse(ok)
        self.assertEqual(len(sink.of_type(EventType.CONFIG_ERROR)), 9)
        self.assertEqual(p.get("P-01"), D("3.0"))             # 거부된 값은 반영되지 않음
        self.assertTrue(p.set("P-02", 2.5)[0])
        self.assertFalse(p.set("P-01", 2.2)[0])               # P-01 ≤ P-02 도 거부 (범위 안이지만 관계 위반)
        self.assertTrue(p.set("P-01", 5.0)[0])
        self.assertTrue(p.set("P-02", 2.9)[0])
        with self.assertRaises(ValueError):
            p.get_ms("P-03")                                  # 시간 파라미터가 아님


if __name__ == "__main__":
    unittest.main()
