"""Run every test file at the same time (at most four at once) and report."""
import concurrent.futures as cf
import pathlib
import subprocess
import sys

root = pathlib.Path(__file__).parent


def run(path):
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", str(path)], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return path.name, r.returncode, r.stdout + r.stderr


with cf.ThreadPoolExecutor(4) as pool:
    results = list(pool.map(run, sorted((root / "tests").glob("test_*.py"))))
for name, code, text in results:
    print(f"{'PASS' if not code else 'FAIL'} {name}: {text.strip().splitlines()[-1]}")
    if code:
        print(text[-6000:])
sys.exit(any(code for _, code, _ in results))
