"""FCW 제어기 공통 자료형 (과제 3 · 3.2 공통 약속의 열거형과 파이프 자료).

수치는 십진 정밀 수(Decimal)로 다루고, 시각은 시뮬레이션 시각(ms, 정수)이다.
모든 자료 클래스는 값만 보관하는 읽기 전용(frozen) 객체이다.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum, IntEnum
from fractions import Fraction
from typing import Optional, Sequence, Tuple


# ---------------------------------------------------------------- 열거형
class RiskLevel(IntEnum):
    """등급 코드 (IR-01)."""
    NORMAL = 0
    CAUTION = 1
    DANGER = 2
    UNKNOWN = 3


class ReasonCode(str, Enum):
    """사유 코드 (판정 규칙 표)."""
    INPUT_INVALID = "INPUT_INVALID"
    DETECT_MISMATCH = "DETECT_MISMATCH"
    NO_TARGET = "NO_TARGET"
    NOT_APPROACHING = "NOT_APPROACHING"
    TTC_CRITICAL = "TTC_CRITICAL"
    TTC_WARNING = "TTC_WARNING"
    TTC_SAFE = "TTC_SAFE"


class InvalidReason(str, Enum):
    """ValidatedSample 의 무효 사유."""
    NONE = "NONE"
    MALFORMED = "MALFORMED"
    STATUS_NOT_OK = "STATUS_NOT_OK"
    DISTANCE_RANGE = "DISTANCE_RANGE"
    SPEED_RANGE = "SPEED_RANGE"
    EXPIRED = "EXPIRED"


class EventType(str, Enum):
    """IF-05 event_type."""
    INPUT_MISSING = "INPUT_MISSING"
    DETECT_FAIL = "DETECT_FAIL"
    SYNC_FAIL = "SYNC_FAIL"
    STATE_CHANGE = "STATE_CHANGE"
    CONFIG_ERROR = "CONFIG_ERROR"


class SensorStatus(str, Enum):
    """IF-02 status."""
    OK = "OK"
    DEGRADED = "DEGRADED"
    FAULT = "FAULT"


# ---------------------------------------------------------------- 수치 변환
def to_decimal(value) -> Optional[Decimal]:
    """값을 유한한 Decimal로 바꾼다. 결측·비수치·NaN·무한대는 None.

    bool 은 숫자로 보지 않는다. float 은 str 을 거쳐 변환해 0.1 같은 값이
    이진 오차 없이 들어오게 한다.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d if d.is_finite() else None


# ---------------------------------------------------------------- 센서 (U-01)
@dataclass(frozen=True)
class SensorSample:
    """IF-02 센서 레코드 1건 (IR-04).

    malformed 는 어댑터가 파일 줄을 읽다 형식 오류를 만났을 때 켠다.
    lead_present 가 False 이면 거리·상대속도는 비어 있어야 한다.
    """
    timestamp_ms: int
    lead_present: Optional[bool]
    distance_m: Optional[Decimal]
    closing_speed_mps: Optional[Decimal]
    status: Optional[SensorStatus]
    malformed: bool = False


@dataclass(frozen=True)
class ValidatedSample:
    """U-01 의 출력. sample 은 만료(EXPIRED)일 때 None."""
    sample: Optional[SensorSample]
    valid: bool
    reason: InvalidReason
    now_ms: int


# ---------------------------------------------------------------- 영상 (U-02)
@dataclass(frozen=True)
class BBox:
    x1: Decimal
    y1: Decimal
    x2: Decimal
    y2: Decimal


@dataclass(frozen=True)
class Detection:
    bbox: BBox
    confidence: Decimal


@dataclass(frozen=True)
class EvaluationTarget:
    """U-02 의 출력. detector_fault 는 '대상 없음'과 '감지 실패'를 구별한다."""
    present: bool
    detector_fault: bool
    frame_id: int
    ts_ms: int
    bbox: Optional[BBox] = None
    confidence: Optional[Decimal] = None


def _frac(v) -> Fraction:
    return Fraction(str(v))


@dataclass(frozen=True)
class LaneRoi:
    """자차 주행 차로 다각형(영상 픽셀 좌표). 경계 위의 점은 차로 안으로 본다."""
    polygon: Tuple[Tuple[Decimal, Decimal], ...]

    def contains(self, x, y) -> bool:
        px, py = _frac(x), _frac(y)
        pts = [(_frac(a), _frac(b)) for a, b in self.polygon]
        n = len(pts)
        if n < 3:
            return False
        # 1) 변 위(꼭짓점 포함)이면 안쪽
        for i in range(n):
            (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
            cross = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
            if (cross == 0 and min(x1, x2) <= px <= max(x1, x2)
                    and min(y1, y2) <= py <= max(y1, y2)):
                return True
        # 2) 반직선 교차 횟수가 홀수이면 안쪽 (정확한 분수 연산이라 오차 없음)
        inside = False
        for i in range(n):
            (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
            if (y1 > py) != (y2 > py):
                x_at = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
                if px < x_at:
                    inside = not inside
        return inside


# ---------------------------------------------------------------- 판정 (U-03)
@dataclass(frozen=True)
class FusedInput:
    """FrameSensorSynchronizer 가 영상·센서를 한 시점으로 묶은 자료."""
    sample: ValidatedSample
    target: EvaluationTarget
    video_valid: bool
    sync_ok: bool


@dataclass(frozen=True)
class Judgement:
    level: RiskLevel
    reason: ReasonCode
    ttc_s: Optional[Decimal]
    distance_m: Optional[Decimal]
    closing_speed_mps: Optional[Decimal]
    timestamp_ms: int


# ---------------------------------------------------------------- 경고 (U-04)
@dataclass(frozen=True)
class WarningCommand:
    """IF-04 / IR-01 경고 명령. 제동·가속·조향 필드는 없다 (CR-01)."""
    level: RiskLevel
    reason: ReasonCode
    ttc_s: Optional[Decimal]      # 소수 첫째 자리, 해당 없으면 None
    timestamp_ms: int
    message: str
    color: Optional[str]          # NFR-06. 정상은 None


# ---------------------------------------------------------------- 진단 (U-05)
@dataclass(frozen=True)
class DiagnosticEvent:
    timestamp_ms: int
    event_type: EventType
    source: str                   # "F1" ~ "F6"
    detail: str


@dataclass(frozen=True)
class CycleRecord:
    timestamp_ms: int
    distance_m: Optional[Decimal]
    closing_speed_mps: Optional[Decimal]
    ttc_s: Optional[Decimal]
    judge_level: RiskLevel
    reason: ReasonCode
    warning_level: RiskLevel


Detections = Optional[Sequence[Detection]]
