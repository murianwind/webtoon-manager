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
        assert (ROOT / directory.lstrip("/") / name).exists() or (ROOT / name).exists(), f"{eco}: {name}이 없다"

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

# 5) 묶는 것은 마이너·패치뿐 — 호환이 깨질 수 있는 메이저(예: 파이썬 베이스 이미지, 액션 v4→v5)는 따로 올라와 따로 판단한다
for eco, u in updates.items():
    assert all(set(g.get("update-types", [])) == {"minor", "patch"} for g in u["groups"].values()), f"{eco}: 묶음은 minor/patch만"
print("전부 통과")
