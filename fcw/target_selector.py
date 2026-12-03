"""U-02 TargetSelector — 위험 평가 대상 선정 (FR-03, FR-04, FR-05).

감지 목록에서 신뢰도·차로 조건을 만족하는 차량 중 가장 가까운 1대를 고른다.
프레임 사이에 유지하는 상태가 없으므로 같은 입력이면 항상 같은 결과이다 (NFR-04).
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional, Sequence, Tuple

from .common import DiagnosticSink, ParameterStore
from .models import (Detection, DiagnosticEvent, EvaluationTarget, EventType,
                     LaneRoi, to_decimal)


class TargetSelector:
    def __init__(self, roi: LaneRoi, params: ParameterStore, sink: DiagnosticSink) -> None:
        self._roi = roi
        self._params = params
        self._sink = sink

    def select(self, frame_id: int, ts_ms: int,
               dets: Optional[Sequence[Detection]]) -> EvaluationTarget:
        # dets 가 None 이면 감지 모듈 오류. "대상 없음"과 구별해 detector_fault 로 알린다.
        if dets is None:
            self._sink.report(DiagnosticEvent(
                ts_ms, EventType.DETECT_FAIL, "F1", f"detector error, frame={frame_id}"))
            return EvaluationTarget(False, True, frame_id, ts_ms)

        threshold = self._params.get("P-03")
        best: Optional[Detection] = None
        for d in dets:                                        # 목록을 1회 순회, O(n)
            if not self._valid_box(d):
                continue
            conf = to_decimal(d.confidence)
            if conf is None or conf < threshold:              # FR-03: 같으면 통과
                continue
            ax, ay = self.anchor_of(d)
            if not self._roi.contains(ax, ay):                # FR-04: 자차 차로 밖 제외
                continue
            if best is None or self.is_better(d, best):
                best = d

        if best is None:
            return EvaluationTarget(False, False, frame_id, ts_ms)
        return EvaluationTarget(True, False, frame_id, ts_ms,
                                bbox=best.bbox, confidence=to_decimal(best.confidence))

    # ------------------------------------------------------------ 보조
    @staticmethod
    def anchor_of(d: Detection) -> Tuple[Decimal, Decimal]:
        """경계 상자 하단 중심점 ((x1+x2)/2, y2)."""
        b = d.bbox
        return ((to_decimal(b.x1) + to_decimal(b.x2)) / 2, to_decimal(b.y2))

    @staticmethod
    def is_better(a: Detection, b: Detection) -> bool:
        """a 가 b 보다 가까운가. 영상 아래쪽(y2 큰 쪽)이 가깝고, 동점이면 신뢰도가 높은 쪽.

        둘 다 같으면 False 를 돌려 먼저 온 것을 유지한다 (결정성, 설계 결정 5).
        """
        ya, yb = to_decimal(a.bbox.y2), to_decimal(b.bbox.y2)
        if ya != yb:
            return ya > yb
        return to_decimal(a.confidence) > to_decimal(b.confidence)

    @staticmethod
    def _valid_box(d: Detection) -> bool:
        try:
            b = d.bbox
            vals = [to_decimal(v) for v in (b.x1, b.y1, b.x2, b.y2)]
            if any(v is None for v in vals):
                return False
            return vals[0] < vals[2] and vals[1] < vals[3]    # x1<x2, y1<y2
        except AttributeError:
            return False
