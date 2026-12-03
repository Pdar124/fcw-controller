"""시연: 가상 시나리오를 유닛 5개에 통과시켜 판정 기록(JSON Lines)을 출력한다.

    python demo.py            # 화면에 출력
    python demo.py out.jsonl  # 파일로 저장 (같은 시나리오를 두 번 실행해 결과가 같은지도 확인)

시나리오: 접근 → 주의 → 위험 → TTC 소폭 회복(위험 유지) → 해제 → 센서 끊김(판단 불가) → 복귀
"""
import sys
from decimal import Decimal as D

from fcw.harness import Harness
from fcw.models import SensorSample, SensorStatus
from tests.helpers import det, sample

# (시각 ms, 거리 m, 접근 상대속도 m/s) — 센서 10 Hz. 거리 None 은 선행 차량 없음.
SCENARIO = (
    [(100 * k, D(60) - 3 * k, D(10)) for k in range(1, 12)]          # t=100~1100: 57→27 m, TTC 5.7→2.7
    + [(1200 + 100 * k, D(24) - 2 * k, D(10)) for k in range(0, 6)]  # t=1200~1700: 24→14 m, 주의→위험(1.4)
    + [(1800 + 100 * k, D("17"), D(10)) for k in range(0, 4)]        # t=1800~2100: TTC 1.7 → 위험 유지
    + [(2200 + 100 * k, D("19"), D(10)) for k in range(0, 13)]       # t=2200~3400: TTC 1.9 가 1.0 s → 해제
)
TICKS_AFTER = (3800, 3900, 4000, 4100, 4200)                          # 센서 끊김: 4000 부터 만료(600 ms)
RECOVERY = (4300, D(40), D(5))                                        # 센서 복귀


def run(writer=None):
    h = Harness(writer=writer)
    for t, d, v in SCENARIO:
        h.cycle(t, sample(d, v, ts=t), [det()])
    for t in TICKS_AFTER:
        h.tick(t)
    t, d, v = RECOVERY
    h.cycle(t, sample(d, v, ts=t), [det()])
    h.logger.close()
    return h


if __name__ == "__main__":
    h = run()
    lines = list(h.writer.lines)
    for line in lines:
        print(line)
    again = run().writer.lines
    print(f"\n[재현성] 두 번 실행한 출력이 {'완전히 같음' if lines == again else '다름!'} "
          f"({len(lines)}줄)", file=sys.stderr)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
