"""U-05 DiagnosticLogger — 진단 이벤트·판정 기록 (FR-20, NFR-05, IR-02, CR-02).

모든 유닛이 DiagnosticSink 인터페이스로 보고하는 이벤트와 매 판정 주기의 기록을
한 줄에 객체 하나인 JSON Lines 로 출력한다. 출력기(파일)가 실패해도 예외를 밖으로
던지지 않고 줄을 버퍼에 보관했다가 복구되면 순서대로 내보낸다 (NFR-03).
순번(seq)만 쓰고 벽시계·난수를 쓰지 않으므로 같은 시나리오는 같은 출력이다 (NFR-04).
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections import deque
from decimal import Decimal
from typing import Deque, Optional

from .common import DiagnosticSink
from .models import CycleRecord, DiagnosticEvent


class DiagnosticFileWriter(ABC):
    """줄 단위 출력기. 실패하면 OSError(IOError)를 던질 수 있다."""

    @abstractmethod
    def write_line(self, line: str) -> None: ...

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


class FileLineWriter(DiagnosticFileWriter):
    """UTF-8 파일에 한 줄씩 쓴다."""

    def __init__(self, path: str) -> None:
        self._f = open(path, "w", encoding="utf-8", newline="\n")

    def write_line(self, line: str) -> None:
        self._f.write(line + "\n")

    def flush(self) -> None:
        self._f.flush()

    def close(self) -> None:
        self._f.close()


class MemoryLineWriter(DiagnosticFileWriter):
    """메모리 리스트에 줄을 모은다. fail=True 이면 IOError 를 낸다 (시험용)."""

    def __init__(self) -> None:
        self.lines = []
        self.fail = False

    def write_line(self, line: str) -> None:
        if self.fail:
            raise IOError("출력기 오류(주입)")
        self.lines.append(line)


def _num(v: Optional[Decimal], places: Optional[int] = None) -> str:
    """JSON 숫자 표기. places 가 있으면 소수 자릿수를 고정하고, 없으면 최소 소수 첫째 자리."""
    if v is None:
        return "null"
    if places is not None:
        return format(v.quantize(Decimal(1).scaleb(-places)), "f")
    text = format(v.normalize(), "f")
    return text if "." in text else text + ".0"


class DiagnosticLogger(DiagnosticSink):
    def __init__(self, writer: DiagnosticFileWriter, buffer_capacity: int = 10_000) -> None:
        self._writer = writer
        self._capacity = buffer_capacity
        self.reset()

    # ------------------------------------------------------------ 수명 주기
    def reset(self) -> None:
        """시나리오 시작 시 순번과 버퍼를 처음으로 되돌린다."""
        self._seq = 0
        self._buffer: Deque[str] = deque()
        self._writer_ok = True
        self._dropped = 0

    def flush(self) -> None:
        if not self._writer_ok:
            self._retry_writer()
        try:
            self._writer.flush()
        except OSError:
            self._writer_ok = False

    def close(self) -> None:
        self.flush()
        try:
            self._writer.close()
        except OSError:
            pass

    def dropped_count(self) -> int:
        return self._dropped

    # ------------------------------------------------------------ 기록
    def report(self, e: DiagnosticEvent) -> None:
        """이벤트 한 줄 (kind = EVENT)."""
        self._emit("EVENT", [
            ("timestamp_ms", str(int(e.timestamp_ms))),
            ("event_type", json.dumps(e.event_type.value)),
            ("source", json.dumps(e.source)),
            ("detail", json.dumps(e.detail, ensure_ascii=False)),
        ])

    def record_cycle(self, r: CycleRecord) -> None:
        """판정 주기 기록 한 줄 (kind = CYCLE, input_source = SIMULATOR). 판정 주기마다 1회."""
        self._emit("CYCLE", [
            ("timestamp_ms", str(int(r.timestamp_ms))),
            ("distance_m", _num(r.distance_m)),
            ("closing_speed_mps", _num(r.closing_speed_mps)),
            ("ttc_s", _num(r.ttc_s, 2)),
            ("judge_level", str(int(r.judge_level))),
            ("reason", json.dumps(r.reason.value)),
            ("warning_level", str(int(r.warning_level))),
            ("input_source", json.dumps("SIMULATOR")),        # CR-02: 입력 출처 구분
        ])

    # ------------------------------------------------------------ 내부
    def _emit(self, kind: str, fields) -> None:
        self._seq += 1                                        # 벽시계·난수 없이 순번만 사용
        body = ",".join(f'"{k}":{v}' for k, v in fields)      # 필드 순서·숫자 표기 고정
        line = f'{{"seq":{self._seq},"kind":"{kind}",{body}}}'
        if self._writer_ok:
            try:
                self._writer.write_line(line)
            except OSError:
                self._writer_ok = False
                self._buffer.append(line)
        else:
            if len(self._buffer) >= self._capacity:
                self._buffer.popleft()
                self._dropped += 1
            self._buffer.append(line)
            self._retry_writer()

    def _retry_writer(self) -> None:
        """보관한 줄을 순서대로 내보낸다. 모두 성공하면 출력기를 정상으로 되돌린다."""
        while self._buffer:
            try:
                self._writer.write_line(self._buffer[0])
            except OSError:
                return
            self._buffer.popleft()
        self._writer_ok = True
