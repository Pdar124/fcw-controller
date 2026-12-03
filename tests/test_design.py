"""설계 대상 시험 (TC-D01 ~ TC-D12) — 유닛 사이의 계약과 설계에서 정한 사항을 확인한다.

과제 3 의 파이프 계약(2.3), 상태도(그림 18), 공통 약속(3.2), '설계에서 정한 사항'(3.9),
응집도·결합도(3.3~3.8)가 구현에서도 지켜지는지 본다. 단위 하나가 아니라 유닛 사이의 약속이 대상이다.
"""
import ast
import json
import pathlib
import unittest
from decimal import Decimal as D

from fcw import (ListSink, ParameterStore, RiskJudge, SensorValidator,
                 TargetSelector, WarningController)
from fcw.harness import DEFAULT_ROI, Harness
from fcw.models import (BBox, Detection, EventType, InvalidReason, ReasonCode,
                        RiskLevel, SensorSample, SensorStatus)
from tests.helpers import det, feed, fused, jd, sample, unknown

PKG = pathlib.Path(__file__).resolve().parent.parent / "fcw"
UNITS = ["sensor_validator", "target_selector", "risk_judge",
         "warning_controller", "diagnostic_logger"]


class TestDesignContracts(unittest.TestCase):

    def test_TC_D01_감지_실패_프레임은_정상으로_오인되지_않는다(self):
        """파이프 U-02 → U-03 (3.4 오류 처리) | detector_fault 는 판단 불가가 된다."""
        h = Harness()
        cmd = h.cycle(100, sample(None, None, lead=False), dets=None)     # 센서는 '선행 차량 없음'
        self.assertEqual(cmd.level, RiskLevel.UNKNOWN)
        self.assertEqual(cmd.reason, ReasonCode.INPUT_INVALID)
        self.assertEqual(len(h.sink.of_type(EventType.DETECT_FAIL)), 1)
        # 같은 센서값이라도 감지가 '정상 동작하며 대상 없음'이면 정상이다 (두 경우가 구별된다)
        cmd = h.cycle(200, sample(None, None, lead=False), dets=[])
        self.assertEqual((cmd.level, cmd.reason), (RiskLevel.NORMAL, ReasonCode.NO_TARGET))

    def test_TC_D02_무효_센서값은_규칙_1행으로_이어진다(self):
        """파이프 U-01 → U-03 (2.3, 3.3 오류 처리) | 무효 사유가 무엇이든 INPUT_INVALID."""
        bad = [sample(0, 10), sample(30, 10, status=SensorStatus.FAULT),
               sample(300, 10), sample(30, 99), sample(30, 10, malformed=True)]
        for s in bad:
            with self.subTest(sample=s):
                h = Harness()
                cmd = h.cycle(100, s, dets=[det()])
                self.assertEqual((cmd.level, cmd.reason), (RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID))
        h = Harness()                                          # 만료(sample=None)도 같은 경로
        h.cycle(100, sample(30, 10), dets=[det()])
        cmd = h.tick(700)
        self.assertEqual((cmd.level, cmd.reason), (RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID))

    def test_TC_D03_상태도의_모든_전이(self):
        """WarningController 상태도(그림 18) | 진입·유지·해제 진행·해제 취소·해제·판단 불가 전이."""
        w = WarningController(ParameterStore(ListSink()), ListSink())
        # (1) NORMAL → DANGER, CAUTION → DANGER 진입
        self.assertEqual(w.update(jd("1.0", 0)).level, RiskLevel.DANGER)
        w.reset()
        w.update(jd("2.0", 0))
        self.assertEqual(w.update(jd("1.0", 100)).level, RiskLevel.DANGER)
        # (2) HOLDING: 위험 판정이 계속되면 해제 타이머는 없다
        self.assertEqual(w.update(jd("1.2", 200)).level, RiskLevel.DANGER)
        # (3) HOLDING → RELEASING: 해제 여유(P-09) 충족 → 아직 위험 유지
        self.assertEqual(w.update(jd("2.0", 300)).level, RiskLevel.DANGER)
        # (4) RELEASING → HOLDING: 조건이 깨지면 해제 타이머 초기화
        self.assertEqual(w.update(jd("1.6", 400)).level, RiskLevel.DANGER)
        # (5) RELEASING → 해제: 조건이 P-10 동안 이어지면 일반 규칙 적용
        lv = feed(w, "2.0", 500, 1500)
        self.assertEqual((lv[1400], lv[1500]), (RiskLevel.DANGER, RiskLevel.CAUTION))
        # (6) DANGER → UNKNOWN 은 어느 상태에서든 즉시
        w.update(jd("1.0", 1600))
        self.assertEqual(w.update(unknown(1700)).level, RiskLevel.UNKNOWN)
        # (7) UNKNOWN → NORMAL / CAUTION 은 일반 규칙을 바로 적용
        self.assertEqual(w.update(jd("5.0", 1800)).level, RiskLevel.NORMAL)

    def test_TC_D04_유닛은_서로를_직접_참조하지_않는다(self):
        """응집도·결합도(3.3~3.8) | 유닛 5개의 import 를 검사: 공통(models·common)과 표준 라이브러리뿐."""
        allowed_local = {"models", "common"}
        for name in UNITS:
            tree = ast.parse((PKG / f"{name}.py").read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level == 1:
                    with self.subTest(unit=name, imports=node.module):
                        self.assertIn(node.module, allowed_local)
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name.split(".")[0], {"fcw"})

    def test_TC_D05_SET_PARAM_은_다음_판정부터_반영된다(self):
        """공통 약속(3.2) | 파라미터는 호출 시점에 읽는다 — 재시작 없이 P-01 변경이 반영."""
        h = Harness()
        self.assertEqual(h.cycle(100, sample(25, 10), [det()]).level, RiskLevel.CAUTION)   # TTC 2.5
        ok, _ = h.params.set("P-01", 2.0, now_ms=150)
        self.assertTrue(ok)
        h.warning.reset()
        self.assertEqual(h.cycle(200, sample(25, 10), [det()]).level, RiskLevel.NORMAL)
        ok, _ = h.params.set("P-02", 2.0, now_ms=250)          # P-02 ≥ P-01 은 거부
        self.assertFalse(ok)
        self.assertEqual(len(h.sink.of_type(EventType.CONFIG_ERROR)), 1)

    def test_TC_D06_어떤_입력에도_예외를_던지지_않는다(self):
        """공통 약속(3.2), NFR-03 | 결측·비수치·극단값을 모든 유닛에 넣어도 비정상 종료 없음."""
        h = Harness()
        weird_values = [None, D("0"), D("-1"), D("1E+30"), "x", float("nan"), float("inf"), True]
        n = 0
        for dist in weird_values:
            for speed in weird_values:
                for lead in (True, False, None):
                    for status in (SensorStatus.OK, SensorStatus.FAULT, None):
                        s = SensorSample(n, lead, dist, speed, status)
                        h.cycle(100 + n, s, dets=[det()])      # 예외가 나면 시험 실패
                        n += 1
        h.cycle(10_000, sample(30, 10), dets=None)
        no_conf = Detection(BBox(D(280), D(300), D(360), D(400)), None)
        for d in ([det(x1=5, x2=5)], [det(conf="nan")], [no_conf], [None]):
            try:
                h.selector.select(1, 0, d)
            except Exception as e:                             # pragma: no cover
                self.fail(f"select 가 예외를 던짐: {e!r}")
        self.assertGreater(n, 500)

    def test_TC_D07_연속_중복_이벤트는_억제하고_주기_기록은_매번_남긴다(self):
        """설계 결정 3 | 만료·불일치는 새로 발생할 때 1회, 무효 레코드는 매 레코드, CYCLE 은 매 주기."""
        h = Harness()
        h.cycle(100, sample(30, 10), [det()])
        for t in range(700, 1300, 100):                         # 만료 지속 틱 6회
            h.tick(t)
        self.assertEqual(len([e for e in h.sink.events if e.detail == "EXPIRED"]), 1)
        cycles = [json.loads(l) for l in h.writer.lines if '"kind":"CYCLE"' in l]
        self.assertEqual(len(cycles), 1 + 6)                    # 첫 주기 + 만료 틱마다
        h2 = Harness()                                           # 무효 레코드는 레코드마다 보고
        for t in (100, 200, 300):
            h2.cycle(t, sample(0, 10), [det()])
        self.assertEqual(len(h2.sink.of_type(EventType.INPUT_MISSING)), 3)

    def test_TC_D08_판단_불가가_위험_유지_타이머를_버린다(self):
        """설계 결정 2 | 판단 불가 뒤 정상은 즉시 0, 다시 위험이 되면 유지 시간을 새로 센다."""
        params = ParameterStore(ListSink())
        params.set("P-08", 3)                                    # 최소 유지 3.0 s 로 차이를 드러낸다
        w = WarningController(params, ListSink())
        w.update(jd("1.0", 0))
        w.update(unknown(100))
        self.assertEqual(w.update(jd("4.0", 200)).level, RiskLevel.NORMAL)   # 유지 시간이 남아 있어도 즉시
        w.update(jd("1.0", 300))                                 # 새 위험 진입 → 유지 시간을 300 ms 부터 센다
        lv = feed(w, "2.0", 400, 3300)
        self.assertEqual(lv[3200], RiskLevel.DANGER)
        self.assertEqual(lv[3300], RiskLevel.CAUTION)            # 300 + 3.0 s

    def test_TC_D09_판정_주기마다_기록_1건(self):
        """시퀀스 UC-01·UC-02, NFR-05 | 판정이 만들어진 주기마다 CYCLE 1건, 만료 전 틱은 판정 없음."""
        h = Harness()
        h.cycle(100, sample(30, 10), [det()])
        h.cycle(200, sample(20, 10), [det()])
        self.assertIsNone(h.tick(300))                           # 만료 전 틱: 판정도 기록도 없음
        h.cycle(400, sample(0, 10), [det()])                     # 무효 레코드도 판단 불가 주기
        n_cycle = sum('"kind":"CYCLE"' in l for l in h.writer.lines)
        self.assertEqual(n_cycle, 3)
        seqs = [json.loads(l)["seq"] for l in h.writer.lines]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))    # 순번 연속

    def test_TC_D10_시간_파라미터의_단위가_일치한다(self):
        """설계 점검 | 설계 의사코드는 ms 시각과 s 파라미터(P-08, P-10)를 비교한다 → get_ms 로 환산."""
        p = ParameterStore()
        self.assertEqual(p.get("P-08"), D("1.0"))               # 표의 단위(s)
        self.assertEqual(p.get_ms("P-08"), 1000)                # 비교용(ms)
        self.assertEqual((p.get_ms("P-10"), p.get_ms("P-06"), p.get_ms("P-07")), (1000, 500, 100))
        p.set("P-08", "0.5")
        self.assertEqual(p.get_ms("P-08"), 500)
        w = WarningController(p, ListSink())
        w.update(jd("1.0", 0))
        lv = feed(w, "5.0", 100, 600)                            # 해제 여유 충족, P-08=0.5 s, P-10=1.0 s
        self.assertEqual(lv[600], RiskLevel.DANGER)              # P-10 은 s 로 환산해 1000 ms 필요
        self.assertEqual(w.update(jd("5.0", 1100)).level, RiskLevel.NORMAL)

    def test_TC_D11_판정은_상태를_공유하지_않는다(self):
        """응집도·결합도(3.5) | evaluate 는 순수, 서로 다른 RiskJudge 는 서로 영향 없음."""
        sink_a, sink_b = ListSink(), ListSink()
        a = RiskJudge(ParameterStore(sink_a), sink_a)
        b = RiskJudge(ParameterStore(sink_b), sink_b)
        a.judge(fused(20, 10, present=False))                    # a 에서만 불일치 보고
        b.judge(fused(20, 10, present=False))                    # b 도 독립적으로 보고
        self.assertEqual((len(sink_a.events), len(sink_b.events)), (1, 1))
        x = fused(18, 10)
        self.assertEqual([a.evaluate(x) for _ in range(3)], [b.evaluate(x)] * 3)

    def test_TC_D12_판정에_거리와_상대속도가_함께_담긴다(self):
        """3.5 오류 처리 | 같은 판정 주기의 기록을 위해 Judgement 가 입력값을 싣는다 (NFR-05)."""
        h = Harness()
        h.cycle(100, sample("23.5", "7.0"), [det()])
        rec = [json.loads(l) for l in h.writer.lines if '"kind":"CYCLE"' in l][0]
        self.assertEqual((rec["distance_m"], rec["closing_speed_mps"], rec["ttc_s"]), (23.5, 7.0, 3.36))
        h.cycle(200, sample("200.1", 5), [det()])                 # 무효 입력도 원인 확인용으로 값이 남는다
        rec = [json.loads(l) for l in h.writer.lines if '"kind":"CYCLE"' in l][1]
        self.assertEqual((rec["distance_m"], rec["judge_level"]), (200.1, 3))


if __name__ == "__main__":
    unittest.main()
