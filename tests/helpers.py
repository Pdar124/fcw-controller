"""시험 보조: 입력 자료를 짧게 만드는 함수."""
from decimal import Decimal as D

from fcw.models import (BBox, Detection, EvaluationTarget, FusedInput,
                        InvalidReason, Judgement, ReasonCode, RiskLevel,
                        SensorSample, SensorStatus, ValidatedSample)


def sample(dist=None, speed=None, lead=True, status=SensorStatus.OK, ts=0, malformed=False):
    """센서 레코드. dist·speed 는 문자열/숫자 어느 쪽이든 받는다(None 은 결측)."""
    return SensorSample(
        timestamp_ms=ts,
        lead_present=lead,
        distance_m=None if dist is None else D(str(dist)),
        closing_speed_mps=None if speed is None else D(str(speed)),
        status=status,
        malformed=malformed)


def det(x1=280, y1=300, x2=360, y2=400, conf="0.9"):
    """감지 결과. 기본값은 시험용 차로(DEFAULT_ROI) 안쪽이다."""
    return Detection(BBox(D(x1), D(y1), D(x2), D(y2)), D(str(conf)))


def fused(dist=None, speed=None, lead=True, present=True, valid=True,
          video_valid=True, sync_ok=True, ts=100):
    """RiskJudge 입력. valid=False 이면 U-01 이 무효로 표시한 샘플이 된다."""
    s = sample(dist, speed, lead, ts=ts)
    vs = ValidatedSample(s, valid, InvalidReason.NONE if valid else InvalidReason.DISTANCE_RANGE, ts)
    return FusedInput(vs, EvaluationTarget(present, False, 1, ts), video_valid, sync_ok)


def jd(ttc, t, level=None):
    """WarningController 입력 판정. ttc=None 이면 '대상 없음'(정상)."""
    if ttc is None:
        return Judgement(RiskLevel.NORMAL, ReasonCode.NO_TARGET, None, None, None, t)
    ttc = D(str(ttc))
    if level is None:
        level = (RiskLevel.DANGER if ttc <= D("1.5")
                 else RiskLevel.CAUTION if ttc <= D("3.0") else RiskLevel.NORMAL)
    reason = {RiskLevel.DANGER: ReasonCode.TTC_CRITICAL,
              RiskLevel.CAUTION: ReasonCode.TTC_WARNING,
              RiskLevel.NORMAL: ReasonCode.TTC_SAFE}[level]
    return Judgement(level, reason, ttc, None, None, t)


def unknown(t):
    return Judgement(RiskLevel.UNKNOWN, ReasonCode.INPUT_INVALID, None, None, None, t)


def feed(warning, ttc, start_ms, end_ms, step=100):
    """[start_ms, end_ms] 구간에 step 간격으로 같은 TTC 판정을 넣고 {시각: 등급}을 돌려준다."""
    return {t: warning.update(jd(ttc, t)).level
            for t in range(start_ms, end_ms + 1, step)}
