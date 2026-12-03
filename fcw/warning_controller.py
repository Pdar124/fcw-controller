"""U-04 WarningController — 경고 유지·해제와 경고 명령 생성 (FR-15 ~ FR-17, NFR-06, IR-01).

유일하게 상태를 갖는 유닛이다. 위험 경고는 최소 P-08 동안 유지하고, TTC 가 P-02 를
P-09 이상 넘어선 상태가 P-10 동안 이어질 때에만 해제해 깜박임을 막는다 (FR-16).
시간 계산은 판정 타임스탬프의 차이로만 하므로 같은 입력열이면 같은 출력열이 나온다 (NFR-04).
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Optional, Tuple

from .common import DiagnosticSink, ParameterStore
from .models import (DiagnosticEvent, EventType, Judgement, ReasonCode,
                     RiskLevel, WarningCommand)

# 등급 코드 → (표시 문구, 색상). HMI 연동 담당(ST-04)과 같은 표를 쓴다.
MESSAGES: Dict[RiskLevel, Tuple[str, Optional[str]]] = {
    RiskLevel.NORMAL: ("정상", None),
    RiskLevel.CAUTION: ("주의: 전방 차량과 가까워지고 있습니다", "황색"),
    RiskLevel.DANGER: ("위험: 전방 충돌 위험, 즉시 확인하세요", "적색"),
    RiskLevel.UNKNOWN: ("판단 불가: 전방 상황을 확인할 수 없습니다", "회색"),
}
_TENTH = Decimal("0.1")
_INF = Decimal("Infinity")


class WarningController:
    def __init__(self, params: ParameterStore, sink: DiagnosticSink) -> None:
        self._params = params
        self._sink = sink
        self.reset()

    def reset(self) -> None:
        """시나리오 시작 시 상태를 처음으로 되돌린다."""
        self._out_level = RiskLevel.NORMAL
        self._danger_since_ms: Optional[int] = None
        self._release_start_ms: Optional[int] = None

    @property
    def out_level(self) -> RiskLevel:
        """현재 출력 등급 (읽기 전용). 쓰기는 update 로만 가능하다."""
        return self._out_level

    # ------------------------------------------------------------ 상태 전이
    def update(self, j: Judgement) -> WarningCommand:
        t = j.timestamp_ms
        prev = self._out_level

        if j.level == RiskLevel.UNKNOWN:
            # 판단 불가는 유지 시간과 무관하게 즉시 우선. 위험 유지 타이머는 버린다 (설계 결정 2)
            self._out_level = RiskLevel.UNKNOWN
            self._danger_since_ms = None
            self._release_start_ms = None
            reason = j.reason
        elif self._out_level == RiskLevel.DANGER:
            reason = self._update_while_danger(j, t)
        else:                                                 # NORMAL / CAUTION / UNKNOWN 에서
            self._out_level = j.level
            reason = j.reason
            if self._out_level == RiskLevel.DANGER:
                self._danger_since_ms = t
                self._release_start_ms = None

        if self._out_level != prev:
            self._sink.report(DiagnosticEvent(
                t, EventType.STATE_CHANGE, "F5",
                f"{prev.name}->{self._out_level.name} {reason.value}"))
        return self.build_command(self._out_level, reason, j.ttc_s, t)

    def _update_while_danger(self, j: Judgement, t: int) -> ReasonCode:
        p02 = self._params.get("P-02")
        p09 = self._params.get("P-09")
        ttc_eff = _INF if j.ttc_s is None else j.ttc_s        # TTC 가 정의되지 않으면 무한대 (FR-16)

        if j.level == RiskLevel.DANGER:
            self._release_start_ms = None
            return ReasonCode.TTC_CRITICAL

        if ttc_eff - p02 >= p09:                              # 해제 여유 충족
            if self._release_start_ms is None:
                self._release_start_ms = t
        else:
            self._release_start_ms = None                     # 깜박임 방지: 조건이 깨지면 처음부터

        held = (t - self._danger_since_ms) < self._params.get_ms("P-08")   # 최소 유지 시간
        if (self._release_start_ms is not None
                and (t - self._release_start_ms) >= self._params.get_ms("P-10")
                and not held):
            self._out_level = j.level                         # 해제 후에는 일반 규칙 적용
            self._danger_since_ms = None
            self._release_start_ms = None
            return j.reason
        return ReasonCode.TTC_CRITICAL                        # 위험 유지

    # ------------------------------------------------------------ 경고 명령 (IR-01)
    @staticmethod
    def build_command(level: RiskLevel, reason: ReasonCode,
                      ttc: Optional[Decimal], ts_ms: int) -> WarningCommand:
        message, color = MESSAGES[level]
        ttc_out = None if ttc is None else ttc.quantize(_TENTH, rounding=ROUND_HALF_UP)
        return WarningCommand(level, reason, ttc_out, ts_ms, message, color)
