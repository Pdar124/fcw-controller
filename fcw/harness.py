"""시험·시연용 최소 연결 하니스.

과제 3 에서 유닛 5개로 한정한 구성요소(FcwPipeline, FrameSensorSynchronizer)를 대신해
유닛을 설계의 흐름대로 이어 붙인다. 제품 코드가 아니라 요구사항·설계 시험을 돌리기 위한
얇은 연결이며, 동기화는 '이미 맞춰진 입력'을 가정한다 (sync_ok 는 호출자가 정한다).

한 주기:  센서 레코드 → U-01 → (영상 U-02) → U-03 → U-04 → U-05 기록
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional, Sequence

from .common import ListSink, ParameterStore
from .diagnostic_logger import DiagnosticLogger, MemoryLineWriter
from .models import (CycleRecord, Detection, DiagnosticEvent, EvaluationTarget,
                     FusedInput, Judgement, LaneRoi, SensorSample, WarningCommand)
from .risk_judge import RiskJudge
from .sensor_validator import SensorValidator
from .target_selector import TargetSelector
from .warning_controller import WarningController

# 시험용 자차 차로(사다리꼴, 640×480 영상 기준)
DEFAULT_ROI = LaneRoi(tuple((Decimal(x), Decimal(y)) for x, y in
                            [(260, 240), (380, 240), (520, 480), (120, 480)]))


class _Fanout(ListSink):
    """이벤트를 시험용 리스트에도 남기고 로거로도 보낸다."""

    def __init__(self, logger: DiagnosticLogger) -> None:
        super().__init__()
        self._logger = logger

    def report(self, event: DiagnosticEvent) -> None:
        super().report(event)
        self._logger.report(event)


class Harness:
    def __init__(self, roi: LaneRoi = DEFAULT_ROI, writer=None, start_ms: int = 0) -> None:
        self.writer = writer if writer is not None else MemoryLineWriter()
        self.logger = DiagnosticLogger(self.writer)
        self.sink = _Fanout(self.logger)
        self.params = ParameterStore(self.sink)
        self.validator = SensorValidator(self.params, self.sink)
        self.selector = TargetSelector(roi, self.params, self.sink)
        self.judge = RiskJudge(self.params, self.sink)
        self.warning = WarningController(self.params, self.sink)
        self._frame_id = 0
        self.restart(start_ms)

    def restart(self, start_ms: int = 0) -> None:
        """시나리오 시작: 상태가 있는 유닛을 모두 처음으로 되돌린다."""
        self.validator.reset(start_ms)
        self.warning.reset()
        self.logger.reset()
        self.sink.events.clear()
        self._frame_id = 0

    # ---------------------------------------------------------------- 한 주기
    def cycle(self, now_ms: int, sample: SensorSample,
              dets: Optional[Sequence[Detection]] = (),
              video_valid: Optional[bool] = None, sync_ok: bool = True) -> WarningCommand:
        """센서 레코드가 도착한 주기. dets=None 이면 감지 모듈 오류."""
        self._frame_id += 1
        validated = self.validator.validate(sample, now_ms)
        target = self.selector.select(self._frame_id, now_ms, dets)
        if video_valid is None:
            video_valid = not target.detector_fault
        return self._finish(validated, target, video_valid, sync_ok)

    def tick(self, now_ms: int) -> Optional[WarningCommand]:
        """센서 레코드가 없는 P-14 틱. 만료일 때만 판단 불가 주기를 만든다 (설계 결정 1)."""
        expired = self.validator.check_expiry(now_ms)
        if expired is None:
            return None
        target = EvaluationTarget(False, False, self._frame_id, now_ms)
        return self._finish(expired, target, True, True)

    def _finish(self, validated, target, video_valid, sync_ok) -> WarningCommand:
        j: Judgement = self.judge.judge(FusedInput(validated, target, video_valid, sync_ok))
        cmd = self.warning.update(j)
        self.logger.record_cycle(CycleRecord(
            j.timestamp_ms, j.distance_m, j.closing_speed_mps, j.ttc_s,
            j.level, j.reason, cmd.level))
        return cmd
