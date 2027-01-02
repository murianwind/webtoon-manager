"""app 아래의 모든 모듈은 다른 모듈을 먼저 불러오지 않아도 혼자 불러올 수 있다(순환 import가 없다).

Scenario 1: 새 파이썬에서 모듈 하나만 import해도 성공한다.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
modules = sorted(".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__") for p in (ROOT / "app").rglob("*.py"))

failed = []
for name in modules:
    result = subprocess.run([sys.executable, "-c", f"import {name}"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        failed.append(f"{name}: {result.stderr.strip().splitlines()[-1]}")
assert modules and failed == [], failed
print(f"1) 모듈 {len(modules)}개를 각각 혼자 import OK")
