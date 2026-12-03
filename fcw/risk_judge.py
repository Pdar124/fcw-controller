"""U-03 RiskJudge — TTC 계산과 위험 판정 (FR-10 ~ FR-13, 판정 규칙 표).

동기화된 입력(FusedInput)에서 TTC 를 계산하고, 판정 규칙 표의 7개 행을 위에서부터
평가해 등급·사유를 정한다. 판정 자체(evaluate)는 부수 효과가 없는 순수 함수이다.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from .common import DiagnosticSink, ParameterStore
from .models import (DiagnosticEvent, EventType, FusedInput, Judgement,
                     ReasonCode, RiskLevel, to_decimal)

_CENTI = Decimal("0.01")


class RiskJudge:
    def __init__(self, params: ParameterStore, sink: DiagnosticSink) -> None:
        self._params = params
        self._sink = sink
        self._last_reason: Optional[ReasonCode] = None        # 이벤트 중복 억제 전용

    # ------------------------------------------------------------ 외부 진입점
    def judge(self, fused: FusedInput) -> Judgement:
        r = self.evaluate(fused)
        # 영상·센서 불일치는 새로 나타날 때 1회만 DETECT_FAIL 로 보고한다 (설계 결정 3)
        if r.reason == ReasonCode.DETECT_MISMATCH and self._last_reason != ReasonCode.DETECT_MISMATCH:
            self._sink.report(DiagnosticEvent(
                r.timestamp_ms, EventType.DETECT_FAIL, "F4",
                f"video={str(fused.target.present).lower()} "
                f"sensor={str(fused.sample.sample.lead_present).lower()}"))
        self._last_reason = r.reason
        return r

    # ------------------------------------------------------------ 판정 규칙 1~7행
    def evaluate(self, fused: FusedInput) -> Judgement:
        s = fused.sample
        ts = s.now_ms
        raw = s.sample
        dist = to_decimal(raw.distance_m) if raw is not None else None
        spd = to_decimal(raw.closing_speed_mps) if raw is not None else None

        def result(level: RiskLevel, reason: ReasonCode, ttc: Optional[Decimal] = None) -> Judgement:
            return Judgement(level, reason, ttc, dist, spd, ts)

        # 1행: 입력 무효·영상 만료·연계 실패·감지 오류 → 판단 불가 (항상 최우선)
        if not fused.video_valid or not s.valid or not fused.sync_ok:
            return result(RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID)

        lead_sensor = raw.lead_present
        lead_video = fused.target.present
        # 2행: 영상과 센서의 선행 차량 유무가 서로 다름 → 판단 불가
        if lead_sensor != lead_video:
            return result(RiskLevel.UNKNOWN, ReasonCode.DETECT_MISMATCH)
        # 3행: 둘 다 없음 → 정상
        if not lead_sensor:
            return result(RiskLevel.NORMAL, ReasonCode.NO_TARGET)
        # 방어: 유효 표시인데 값이 비어 있으면(계약 위반) 정상으로 두지 않고 판단 불가로 보낸다
        if dist is None or spd is None:
            return result(RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID)
        # 4행: 접근하지 않음 → 정상 (TTC 를 계산하지 않는다)
        if spd <= 0:
            return result(RiskLevel.NORMAL, ReasonCode.NOT_APPROACHING)

        ttc = self.compute_ttc(dist, spd)
        level = self.classify(ttc)
        reason = {RiskLevel.DANGER: ReasonCode.TTC_CRITICAL,
                  RiskLevel.CAUTION: ReasonCode.TTC_WARNING,
                  RiskLevel.NORMAL: ReasonCode.TTC_SAFE}[level]
        return result(level, reason, ttc)

    # ------------------------------------------------------------ 계산
    @staticmethod
    def compute_ttc(dist: Decimal, closing: Decimal) -> Decimal:
        """거리 ÷ 접근 상대속도를 소수 둘째 자리로 반올림(HALF_UP). closing > 0 일 때만 호출."""
        return (dist / closing).quantize(_CENTI, rounding=ROUND_HALF_UP)

    def classify(self, ttc: Decimal) -> RiskLevel:
        """경계값은 포함(≤). 파라미터는 호출 시점에 읽는다."""
        if ttc <= self._params.get("P-02"):
            return RiskLevel.DANGER
        if ttc <= self._params.get("P-01"):
            return RiskLevel.CAUTION
        return RiskLevel.NORMAL
