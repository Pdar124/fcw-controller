"""U-01 SensorValidator — 센서 입력 유효성 검사 (FR-07, FR-08).

IF-02 센서 레코드가 쓸 만한지 검사하고, 일정 시간 갱신이 없으면 만료로 본다.
어떤 입력에서도 예외를 던지지 않는다 (NFR-03).
"""
from __future__ import annotations

from typing import Optional

from .common import DiagnosticSink, ParameterStore
from .models import (DiagnosticEvent, EventType, InvalidReason, SensorSample,
                     SensorStatus, ValidatedSample, to_decimal)


class SensorValidator:
    def __init__(self, params: ParameterStore, sink: DiagnosticSink) -> None:
        self._params = params
        self._sink = sink
        self._last_received_ms = 0
        self._expired_reported = False

    # ------------------------------------------------------------ 상태
    def reset(self, start_ms: int) -> None:
        """시나리오 시작 시 호출한다."""
        self._last_received_ms = start_ms
        self._expired_reported = False

    # ------------------------------------------------------------ 검사
    def validate(self, s: SensorSample, now_ms: int) -> ValidatedSample:
        """레코드 1건을 검사한다. 무효여도 '수신' 자체는 이루어졌으므로 시각을 갱신한다."""
        self._last_received_ms = now_ms
        self._expired_reported = False

        if s is None or getattr(s, "malformed", False):
            return self._invalid(s, InvalidReason.MALFORMED, now_ms)
        if s.status is None or s.lead_present is None:
            return self._invalid(s, InvalidReason.MALFORMED, now_ms)
        if s.status != SensorStatus.OK:                       # DEGRADED, FAULT
            return self._invalid(s, InvalidReason.STATUS_NOT_OK, now_ms)

        if s.lead_present:                                    # lead=false 이면 거리·속도는 무시
            d = to_decimal(s.distance_m)
            v = to_decimal(s.closing_speed_mps)
            if d is None or v is None:                        # 결측·비수치
                return self._invalid(s, InvalidReason.MALFORMED, now_ms)
            if not (0 < d <= self._params.get("P-04")):       # P-04
                return self._invalid(s, InvalidReason.DISTANCE_RANGE, now_ms)
            if abs(v) > self._params.get("P-05"):             # P-05
                return self._invalid(s, InvalidReason.SPEED_RANGE, now_ms)
        return ValidatedSample(s, True, InvalidReason.NONE, now_ms)

    def check_expiry(self, now_ms: int) -> Optional[ValidatedSample]:
        """마지막 수신 후 P-06 을 '넘게' 지났으면 EXPIRED 샘플을, 아니면 None 을 돌려준다.

        정확히 P-06(500 ms)인 경우는 만료가 아니다. 이벤트는 만료가 시작될 때 1회만 보고한다.
        """
        if now_ms - self._last_received_ms > self._params.get_ms("P-06"):
            if not self._expired_reported:
                self._sink.report(DiagnosticEvent(
                    now_ms, EventType.INPUT_MISSING, "F3", InvalidReason.EXPIRED.value))
                self._expired_reported = True
            return ValidatedSample(None, False, InvalidReason.EXPIRED, now_ms)
        return None

    # ------------------------------------------------------------ 내부
    def _invalid(self, s, reason: InvalidReason, now_ms: int) -> ValidatedSample:
        # 거리·속도 범위 오류도 event_type 은 INPUT_MISSING, 세부 사유는 detail (설계 결정 4)
        self._sink.report(DiagnosticEvent(
            now_ms, EventType.INPUT_MISSING, "F3", reason.value))
        return ValidatedSample(s, False, reason, now_ms)
