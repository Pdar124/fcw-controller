"""공통 구성요소: ParameterStore(수치 기준표)와 DiagnosticSink(진단 보고 인터페이스).

유닛은 이 두 가지에만 의존한다 (과제 3 · 3.2 공통 약속, 데이터 결합).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple

from .models import DiagnosticEvent, EventType, to_decimal


# ---------------------------------------------------------------- 진단 보고
class DiagnosticSink(ABC):
    """다른 유닛이 진단 이벤트를 보고하는 유일한 통로."""

    @abstractmethod
    def report(self, event: DiagnosticEvent) -> None:
        ...


class ListSink(DiagnosticSink):
    """이벤트를 메모리 리스트에 모으는 보고 대상 (시험·시연용)."""

    def __init__(self) -> None:
        self.events: List[DiagnosticEvent] = []

    def report(self, event: DiagnosticEvent) -> None:
        self.events.append(event)

    def of_type(self, event_type: EventType) -> List[DiagnosticEvent]:
        return [e for e in self.events if e.event_type == event_type]


# ---------------------------------------------------------------- 수치 기준표
@dataclass(frozen=True)
class _Spec:
    name: str
    default: Decimal
    unit: str                                   # "s", "ms", "m", "m/s", "-", "fps"
    low: Optional[Decimal] = None               # None 이면 고정(변경 불가)
    high: Optional[Decimal] = None


def _d(v: str) -> Decimal:
    return Decimal(v)


# 과제 2 "수치 기준표 (P-01~P-16)". P-04 는 "0 초과 ~ 200 m"의 상한값을 담는다.
_SPECS: Dict[str, _Spec] = {
    "P-01": _Spec("주의 TTC 임계값", _d("3.0"), "s", _d("2.0"), _d("5.0")),
    "P-02": _Spec("위험 TTC 임계값", _d("1.5"), "s", _d("1.0"), _d("3.0")),
    "P-03": _Spec("감지 신뢰도 기준", _d("0.5"), "-", _d("0.3"), _d("0.9")),
    "P-04": _Spec("거리 유효 범위(상한)", _d("200"), "m"),
    "P-05": _Spec("접근 상대속도 한계", _d("60"), "m/s"),
    "P-06": _Spec("센서 만료 시간", _d("500"), "ms", _d("200"), _d("1000")),
    "P-07": _Spec("영상·센서 시점 차 허용", _d("100"), "ms", _d("50"), _d("200")),
    "P-08": _Spec("위험 경고 최소 유지", _d("1.0"), "s", _d("0.5"), _d("3.0")),
    "P-09": _Spec("위험 해제 여유", _d("0.3"), "s", _d("0.1"), _d("1.0")),
    "P-10": _Spec("위험 해제 지속 시간", _d("1.0"), "s", _d("0.5"), _d("3.0")),
    "P-11": _Spec("영상 수신 만료 시간", _d("500"), "ms", _d("200"), _d("1000")),
    "P-12": _Spec("경고 지연 한도", _d("100"), "ms"),
    "P-13": _Spec("영상 최소 처리율", _d("10"), "fps"),
    "P-14": _Spec("센서 입력 주기", _d("100"), "ms", _d("50"), _d("200")),
    "P-15": _Spec("상태 조회 응답 시간", _d("500"), "ms"),
    "P-16": _Spec("명령 반영 시간", _d("1000"), "ms"),
}


class ParameterStore:
    """수치 기준표를 보관한다. 유닛은 호출 시점에 get 으로 읽는다.

    FR-14: 설정 범위를 벗어나거나 P-02 가 P-01 이상이 되는 값은 거부하고
    CONFIG_ERROR 이벤트를 남긴다. 거부해도 예외는 던지지 않는다 (NFR-03).
    """

    def __init__(self, sink: Optional[DiagnosticSink] = None) -> None:
        self._values: Dict[str, Decimal] = {k: s.default for k, s in _SPECS.items()}
        self._sink = sink

    # -- 읽기 ---------------------------------------------------------
    def get(self, param_id: str) -> Decimal:
        """표에 적힌 단위(s, ms, m ...) 그대로의 값."""
        return self._values[param_id]

    def get_ms(self, param_id: str) -> int:
        """시간 파라미터를 ms 정수로 돌려준다 (단위 s 이면 ×1000)."""
        spec = _SPECS[param_id]
        value = self._values[param_id]
        if spec.unit == "s":
            value = value * 1000
        elif spec.unit != "ms":
            raise ValueError(f"{param_id} 는 시간 파라미터가 아니다")
        return int(value.to_integral_value(rounding=ROUND_HALF_UP))

    # -- 쓰기 (SET_PARAM) --------------------------------------------
    def set(self, param_id: str, value, now_ms: int = 0) -> Tuple[bool, str]:
        """(성공 여부, 사유)를 돌려준다. 예외는 던지지 않는다."""
        spec = _SPECS.get(param_id)
        if spec is None:
            return self._reject(now_ms, param_id, "알 수 없는 파라미터")
        v = to_decimal(value)
        if v is None:
            return self._reject(now_ms, param_id, "숫자가 아닌 값")
        if spec.low is None:
            return self._reject(now_ms, param_id, "고정 파라미터")
        if not (spec.low <= v <= spec.high):
            return self._reject(now_ms, param_id, f"설정 범위({spec.low}~{spec.high}) 밖")
        if param_id == "P-02" and v >= self._values["P-01"]:
            return self._reject(now_ms, param_id, "P-02 는 P-01 보다 작아야 함")
        if param_id == "P-01" and v <= self._values["P-02"]:
            return self._reject(now_ms, param_id, "P-01 은 P-02 보다 커야 함")
        self._values[param_id] = v
        return True, "OK"

    def _reject(self, now_ms: int, param_id: str, why: str) -> Tuple[bool, str]:
        if self._sink is not None:
            self._sink.report(DiagnosticEvent(
                now_ms, EventType.CONFIG_ERROR, "F4", f"{param_id}: {why}"))
        return False, why
