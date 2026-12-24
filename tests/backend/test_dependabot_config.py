"""Dependabot 설정(.github/dependabot.yml) — 이 저장소가 실제로 쓰는 의존성 종류를 빠짐없이, 같은 위치를 가리키게 지킨다.

- 점검 대상: pip(requirements*.txt, 루트), docker(Dockerfile, 루트), github-actions(워크플로우), npm(tests/js 화면 테스트).
- 모두 주 1회, 같은 종류는 묶어서(group) PR 수를 줄이고, 열린 PR 개수에 상한을 둔다(백엔드 테스트가 오래 걸려 PR이 몰리지 않게).
- 설정이 가리키는 폴더에는 실제 매니페스트가 있어야 한다(오타로 조용히 점검이 안 되는 것을 막는다).
"""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG = ROOT / ".github" / "dependabot.yml"

assert CONFIG.exists(), ".github/dependabot.yml이 없다"
cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
assert cfg.get("version") == 2, "Dependabot 설정 버전은 2"
updates = {u["package-ecosystem"]: u for u in cfg["updates"]}

# 1) 쓰는 종류가 모두 있다
assert set(updates) == {"pip", "docker", "github-actions", "npm"}, f"점검 종류: {sorted(updates)}"

# 2) 각 설정이 가리키는 폴더에 실제 매니페스트가 있다
MANIFESTS = {
    "pip": ("/", ["requirements.txt", "requirements-dev.txt"]),
    "docker": ("/", ["Dockerfile"]),
    "github-actions": ("/", [".github/workflows/tests.yml", ".github/workflows/build.yml"]),
    "npm": ("/tests/js", ["package.json", "package-lock.json"]),
}
for eco, (directory, files) in MANIFESTS.items():
    got = updates[eco].get("directory")
    assert got == directory, f"{eco}: directory는 {directory} (지금 {got})"
    for name in files:
        assert (ROOT / directory.lstrip("/") / name).exists(), f"{eco}: {directory}/{name}이 없다"

# 3) 모두 주 1회, 열린 PR 상한, 한국어 쓰는 저장소라 라벨은 dependencies
for eco, u in updates.items():
    assert u["schedule"]["interval"] == "weekly", f"{eco}: 주 1회"
    assert 1 <= u.get("open-pull-requests-limit", 5) <= 5, f"{eco}: 열린 PR 상한이 5 이하"
    assert "dependencies" in u.get("labels", []), f"{eco}: dependencies 라벨"

# 4) 같은 종류끼리 묶는다(업데이트 PR이 몰리지 않게) — 보안 업데이트는 묶지 않고 따로 올라와야 눈에 띈다
for eco, u in updates.items():
    groups = u.get("groups", {})
    assert groups, f"{eco}: 묶음(group)이 있다"
    for name, g in groups.items():
        assert g.get("applies-to", "version-updates") == "version-updates", f"{eco}/{name}: 버전 업데이트만 묶는다"
        assert g.get("patterns") == ["*"], f"{eco}/{name}: 전부 한 묶음"

# 5) 묶는 것은 마이너·패치뿐 — 호환이 깨질 수 있는 메이저(예: 액션 v4→v5)는 따로 올라와 따로 판단한다(파이썬 베이스 이미지는 아래 6)처럼 아예 직접 올린다)
for eco, u in updates.items():
    assert all(set(g.get("update-types", [])) == {"minor", "patch"} for g in u["groups"].values()), f"{eco}: 묶음은 minor/patch만"

# 6) 파이썬 베이스 이미지(python:3.12 → 3.13)는 Dependabot이 "마이너"로 보므로 묶음에 섞여 올라온다 — 그런데 CI(tests.yml)의 파이썬은 Dependabot이 같이 올리지 않고
#    PR CI는 Docker 이미지를 빌드하지도 않는다. 새 파이썬에서 한 번도 안 돌려 본 채 머지되지 않게 파이썬 버전은 직접 올린다(메이저·마이너 업데이트 무시).
ignore = {i["dependency-name"]: i.get("update-types", []) for i in updates["docker"].get("ignore", [])}
assert {"version-update:semver-major", "version-update:semver-minor"} <= set(ignore.get("python", [])), "docker: python 메이저·마이너 업데이트는 무시한다"

# 7) 그리고 이미지와 CI의 파이썬 버전은 항상 같다(직접 올릴 때 한쪽만 올리면 CI가 실패한다)
import re
docker_py = re.search(r"^FROM python:(\d+\.\d+)", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M)
assert docker_py, "Dockerfile의 FROM python:X.Y를 찾지 못했다"
tests_yml = yaml.safe_load((ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))
versions = {str(step["with"]["python-version"]) for job in tests_yml["jobs"].values() for step in job.get("steps", []) if str(step.get("uses", "")).startswith("actions/setup-python")}
assert versions == {docker_py.group(1)}, f"Dockerfile 파이썬 {docker_py.group(1)} / tests.yml 파이썬 {sorted(versions)} 가 다르다"
print("전부 통과")

# 8) 개발 문서에 파이썬 버전은 직접 올린다는 예외가 적혀 있다(Dependabot이 새 파이썬을 알려 준다고 오해하지 않게)
dev_doc = (ROOT / "DEVELOPMENT.md").read_text(encoding="utf-8")
assert "파이썬 버전은 직접 올리며" in dev_doc and "tests.yml" in dev_doc, "DEVELOPMENT.md에 파이썬 버전 예외 설명이 없다"
print("문서 확인 통과")
