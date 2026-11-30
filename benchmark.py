"""Time a prebuilt CLI. --live makes paid DeepSeek requests on fresh fixtures."""
import argparse
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time

binary = Path(__file__).resolve().with_name("main.exe")
source = "def clamp(value, low, high):\n    return max(value, high)\n"
test = ("from limits import clamp\n"
        "assert [clamp(i, 2, 5) for i in (1, 3, 7)] == [2, 3, 5]\n")
task = "Fix the clamp function in limits.py and run python3 test_limits.py. Keep the test unchanged."


def run(args, cwd=None):
    start = time.perf_counter()
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True, timeout=1500)
    return time.perf_counter() - start, proc


def live():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "limits.py").write_text(source)
        (work / "test_limits.py").write_text(test)
        elapsed, proc = run([binary, task], work)
        # Check independently, including cases the agent was never shown.
        if (work / "test_limits.py").read_text() != test or proc.stdout.strip() != "Submitted.":
            raise RuntimeError("Submission or fixture integrity check failed")
        run([sys.executable, "-I", "-c",
             "from runpy import run_path\nf = run_path('limits.py')['clamp']\n"
             "for lo, hi in [(-7,-2),(3,3),(0,9)]:\n"
             " for x in range(-12,14): assert f(x,lo,hi) == min(max(x,lo),hi)"], work)
        calls = [float(x) for x in re.findall(r"^model ([\d.]+)s$", proc.stderr, re.M)]
        shell = [float(x) for x in re.findall(r"^shell ([\d.]+)s$", proc.stderr, re.M)]
        return dict(seconds=elapsed, model_calls=len(calls), model_seconds=sum(calls),
                    shell_calls=len(shell), shell_seconds=sum(shell))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", type=int, default=0, metavar="N")
    args = parser.parse_args()
    if args.live and not os.environ.get("DEEPSEEK_API_KEY"):
        parser.error("--live needs DEEPSEEK_API_KEY")
    run([binary, "--version"])
    startup = [run([binary, "--version"])[0] for _ in range(30)]
    print(json.dumps(dict(version_ms=[s * 1000 for s in startup],
                          median_ms=1000 * statistics.median(startup))), flush=True)
    for _ in range(args.live):
        print(json.dumps(live()), flush=True)
