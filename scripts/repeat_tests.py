"""Run some tests many times and count how often each one fails (Week 5, the reliability table).

    python scripts/repeat_tests.py 20 tests/api/test_safe_update.py
    python scripts/repeat_tests.py 20 tests/api -k "same_moment or u5 or u6 or u8 or c7"

The first argument is how many times to run. Everything after it goes to pytest, so you pick the
tests the way you always do. The API tests need TEST_DATABASE_URL set (see the README).

It prints a markdown table you can paste into the README: each test, and how many of the runs it
failed. A test that fails every time on broken code and never on fixed code is a test you can trust.
A test that fails only sometimes on broken code needs improving."""

import collections
import re
import subprocess
import sys


def main() -> int:
    if len(sys.argv) < 3 or not sys.argv[1].isdigit():
        print(__doc__)
        return 2
    runs, pytest_args = int(sys.argv[1]), sys.argv[2:]
    failures: collections.Counter[str] = collections.Counter()
    seen: list[str] = []
    for n in range(1, runs + 1):
        done = subprocess.run(
            [sys.executable, "-m", "pytest", *pytest_args, "-q", "--no-cov", "--tb=no", "-p", "no:cacheprovider", "-rA"],
            capture_output=True,
            text=True,
        )
        for line in done.stdout.splitlines():
            found = re.match(r"(PASSED|FAILED|ERROR) (\S+)", line)
            if found:
                name = found.group(2).split("::")[-1]
                if name not in seen:
                    seen.append(name)
                if found.group(1) != "PASSED":
                    failures[name] += 1
        print(f"run {n}/{runs}: {'ok' if done.returncode == 0 else 'some failed'}", file=sys.stderr)

    print(f"\n| Test | Failed, out of {runs} runs |\n|---|---|")
    for name in seen:
        print(f"| `{name}` | {failures[name]} |")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
