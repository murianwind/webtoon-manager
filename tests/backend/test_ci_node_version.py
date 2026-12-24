"""CI(tests.yml)가 쓰는 Node 버전은 화면 테스트 도구(jsdom)가 요구하는 Node 버전을 만족해야 한다.

Dependabot이 jsdom을 올릴 때(예: 25 → 31은 Node 22 이상 필요) CI의 Node가 낡으면 화면 테스트가 불러오기에서 깨진다.
그런 PR은 이 검사가 먼저 이유를 알려 준다 — jsdom의 engines.node는 package-lock.json에 들어 있다.
"""
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
lock = json.loads((ROOT / "tests" / "js" / "package-lock.json").read_text(encoding="utf-8"))
engines = lock["packages"]["node_modules/jsdom"].get("engines", {}).get("node", "")
assert engines, "package-lock.json에서 jsdom의 engines.node를 찾지 못했다"

tests_yml = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
setup_node_steps = [step for job in tests_yml["jobs"].values() for step in job.get("steps", []) if str(step.get("uses", "")).startswith("actions/setup-node")]
node_versions = {str(step["with"]["node-version"]) for step in setup_node_steps}
# 아래 검사는 메이저만 본다. 마이너는 setup-node가 최신을 받아야 맞으므로(check-latest 기본값은 false: 러너에 캐시된 낮은 22.x를 쓸 수 있다) 반드시 켠다
assert setup_node_steps and all(step["with"].get("check-latest") is True for step in setup_node_steps), "setup-node에 check-latest: true가 필요하다 — 메이저만 검사하므로 마이너는 최신을 받아야 한다"
assert len(node_versions) == 1, f"setup-node의 node-version이 하나여야 한다: {node_versions}"
ci_major = int(re.match(r"\d+", next(iter(node_versions))).group())


def allows(range_text: str, major: int) -> bool:
    """engines 범위 하나(예: '^22.22.2 || ^24.15.0 || >=26.0.0')에 그 메이저 버전이 들어갈 수 있는지 — 메이저만 본다(마이너는 setup-node가 최신을 받는다)."""
    for part in range_text.split("||"):
        m = re.match(r"\s*(\^|>=|~)?\s*(\d+)", part)
        if not m:
            continue
        op, base = m.group(1), int(m.group(2))
        if (op in ("^", "~", None) and major == base) or (op == ">=" and major >= base):
            return True
    return False


assert allows(engines, ci_major), f"CI의 Node {ci_major}는 jsdom이 요구하는 Node({engines})를 만족하지 않는다 — tests.yml의 node-version을 올린다"

# 이 검사 자체가 맞는지 — 알려진 범위로 확인
assert allows("^22.22.2 || ^24.15.0 || >=26.0.0", 22) and allows("^22.22.2 || ^24.15.0 || >=26.0.0", 24) and allows("^22.22.2 || ^24.15.0 || >=26.0.0", 26) and allows("^22.22.2 || ^24.15.0 || >=26.0.0", 28)
assert not allows("^22.22.2 || ^24.15.0 || >=26.0.0", 20) and not allows("^22.22.2 || ^24.15.0 || >=26.0.0", 23) and not allows("^22.22.2 || ^24.15.0 || >=26.0.0", 25)
assert allows(">=18", 20) and not allows(">=18", 16)
print("전부 통과")
