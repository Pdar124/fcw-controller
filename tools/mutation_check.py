"""변이 검사: 코드에 결함 17종을 하나씩 심고 시험 세트가 잡아내는지 확인한다.

    python tools/mutation_check.py     # 과제4_코드 폴더에서 실행
"""
import subprocess, shutil, sys, os, pathlib
src = pathlib.Path('.').resolve()
import tempfile
tmp = pathlib.Path(tempfile.mkdtemp())/'w'
muts = [
 ("risk_judge.py", "ROUND_HALF_UP)\n", "ROUND_HALF_EVEN)\n", "반올림 HALF_UP→HALF_EVEN"),
 ("risk_judge.py", "if ttc <= self._params.get(\"P-02\")", "if ttc < self._params.get(\"P-02\")", "위험 경계 ≤→<"),
 ("risk_judge.py", "if ttc <= self._params.get(\"P-01\")", "if ttc < self._params.get(\"P-01\")", "주의 경계 ≤→<"),
 ("sensor_validator.py", "now_ms - self._last_received_ms >", "now_ms - self._last_received_ms >=", "만료 경계 >→>="),
 ("sensor_validator.py", "0 < d <=", "0 <= d <=", "거리 하한 포함"),
 ("sensor_validator.py", "0 < d <= self._params.get(\"P-04\")", "0 < d < self._params.get(\"P-04\")", "거리 상한 제외"),
 ("target_selector.py", "conf < threshold", "conf <= threshold", "신뢰도 경계 <→<="),
 ("target_selector.py", "return ya > yb", "return ya < yb", "최근접 방향 뒤집기"),
 ("warning_controller.py", "ttc_eff - p02 >= p09", "ttc_eff - p02 > p09", "해제 여유 ≥→>"),
 ("warning_controller.py", "self._release_start_ms = None                     # 깜박임 방지: 조건이 깨지면 처음부터", "pass", "해제 타이머 초기화 제거"),
 ("warning_controller.py", "and not held", "", "최소 유지 무시"),
 ("warning_controller.py", "_INF if j.ttc_s is None else j.ttc_s", "Decimal(0) if j.ttc_s is None else j.ttc_s", "TTC 없음=무한대 위반"),
 ("diagnostic_logger.py", "self._buffer.popleft()\n                self._dropped += 1", "self._dropped += 1", "버퍼 폐기 누락"),
 ("diagnostic_logger.py", '"input_source", json.dumps("SIMULATOR")', '"input_source", json.dumps("CAMERA")', "입력 출처 변경"),
 ("risk_judge.py", "if r.reason == ReasonCode.DETECT_MISMATCH and self._last_reason != ReasonCode.DETECT_MISMATCH:", "if r.reason == ReasonCode.DETECT_MISMATCH:", "중복 보고 억제 제거"),
 ("common.py", "if param_id == \"P-02\" and v >= self._values[\"P-01\"]:", "if False:", "P-02<P-01 검사 제거"),
 ("models.py", "if (y1 > py) != (y2 > py):", "if False:", "다각형 판정 제거"),
]
killed=0
for f, old, new, name in muts:
    if tmp.exists(): shutil.rmtree(tmp)
    shutil.copytree(src, tmp, ignore=shutil.ignore_patterns('__pycache__'))
    p = tmp/'fcw'/f
    t = p.read_text(encoding='utf-8')
    if old not in t:
        print("!! 패턴 없음:", name); continue
    p.write_text(t.replace(old,new,1), encoding='utf-8')
    r = subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-t','.'], cwd=tmp, capture_output=True, text=True, encoding='utf-8')
    fails = [l for l in r.stderr.splitlines() if l.startswith(('FAIL:','ERROR:'))]
    ok = r.returncode != 0
    killed += ok
    print(("검출 " if ok else "놓침 ")+name, "->", ", ".join(sorted({l.split('test_')[1].split(' ')[0][:6] for l in fails}))[:70])
print(f"\n변이 {len(muts)}개 중 {killed}개 검출")
