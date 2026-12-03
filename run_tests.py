"""시험 실행기: 시험 ID·대상별로 결과를 한 줄씩 출력한다.

    python run_tests.py            # 전체 (요구사항 → 설계 → 구현 순)
    python run_tests.py > 시험결과.txt

종료 코드: 모두 통과하면 0, 하나라도 실패·오류가 있으면 1.
"""
import re
import sys
import unittest

GROUPS = [("요구사항 대상 (TC-R)", "tests.test_requirements"),
          ("설계 대상 (TC-D)", "tests.test_design"),
          ("구현 대상 (TC-I)", "tests.test_implementation")]


class Result(unittest.TestResult):
    def __init__(self):
        super().__init__()
        self.rows = []

    def _add(self, test, status):
        m = re.search(r"test_(TC_[RDI]\d+\w*?)_", test._testMethodName)
        tid = m.group(1).replace("_", "-") if m else test._testMethodName
        doc = (test._testMethodDoc or "").strip().splitlines()[0]
        self.rows.append((tid, status, doc))

    def addSuccess(self, test):
        super().addSuccess(test)
        self._add(test, "통과")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._add(test, "실패")

    def addError(self, test, err):
        super().addError(test, err)
        self._add(test, "오류")


def main() -> int:
    total = failed = 0
    for title, module in GROUPS:
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
        result = Result()
        suite.run(result)
        print(f"== {title}: {result.testsRun}개")
        for tid, status, doc in sorted(result.rows):
            print(f"  {tid:<9}{status}  {doc}")
        for _, tb in result.failures + result.errors:
            print(tb)
        total += result.testsRun
        failed += len(result.failures) + len(result.errors)
    print(f"\n합계 {total}개 중 통과 {total - failed}개, 실패·오류 {failed}개")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
