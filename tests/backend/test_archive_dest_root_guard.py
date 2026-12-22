"""웹툰 아카이빙 대상의 보관 폴더(dest_base_path)와 아카이빙 공통 설정의 기본 그릇 폴더(default_base_path)가 ARCHIVE_ROOT 밖을 가리키지 못하게 막는다.
폴더 대상과 일괄 이동은 이미 _local_archive_path로 막혀 있었고, 웹툰 대상의 목적지 계산(resolve_archive_dest)과 폴더 비었는지 확인(is_folder_selectable_as_dest)과
저장 API들이 검사 없이 경로를 붙였다. 같은 공격 입력을 저장 단계와 실행 단계에 모두 던진다(rclone 경로 "remote:path"는 로컬 경로가 아니라 검사 대상이 아니다).
"""
import asyncio
import os
import tempfile
from pathlib import Path

import httpx

from app import db, repository
from app.archiver import transfer
from app.config import get_settings
from app.path_guard import PathOutsideRootError
db.get_connection()
import app.main as m

ROOT = Path(get_settings().archive_root).resolve()
OUTSIDE = ROOT.parent / "outside"
OUTSIDE.mkdir(parents=True, exist_ok=True)
(OUTSIDE / "secret.txt").write_text("비밀")
(ROOT / "inside").mkdir(parents=True, exist_ok=True)
os.symlink(OUTSIDE, ROOT / "link_out")
ATTACKS = ["../outside", "inside/../../outside", str(OUTSIDE), "/etc", "link_out", "link_out/x"]


def outside_names():
    return sorted(p.name for p in ROOT.parent.iterdir()) + sorted(p.name for p in OUTSIDE.iterdir())


# Scenario 1: 목적지 계산 — Given 루트 안 경로면 그 아래에 폴더를 만든다
#             When 루트 밖 경로(저장돼 있던 옛 값 포함)를 주면 Then PathOutsideRootError이고 바깥에 아무것도 만들지 않는다
assert transfer.resolve_archive_dest(str(ROOT), "작품", "보관/안쪽", force_subfolder=False) == ROOT / "보관" / "안쪽" and (ROOT / "보관" / "안쪽").is_dir()
assert transfer.resolve_archive_dest(str(ROOT), "작품", "보관", force_subfolder=True) == ROOT / "보관" / "작품"
assert transfer.resolve_archive_dest(str(ROOT), "작품", "", force_subfolder=False) == ROOT                     # 빈 경로 = 루트 자신(예전과 같음)
before = outside_names()
for attack in ATTACKS:
    for force in (False, True):
        try:
            transfer.resolve_archive_dest(str(ROOT), "작품", attack, force_subfolder=force)
            raise AssertionError(f"막혀야 한다: {attack}")
        except PathOutsideRootError:
            pass
assert outside_names() == before, "바깥에 폴더가 만들어지면 안 된다"
print("1) 목적지 계산 OK")

# Scenario 2: 폴더 비었는지 확인 — 루트 밖은 확인하지 않고 거부한다(바깥 폴더가 비었는지 알아낼 수 없게)
assert transfer.is_folder_selectable_as_dest(str(ROOT), "없는폴더") is True and transfer.is_folder_selectable_as_dest(str(ROOT), "보관") is False
for attack in ATTACKS:
    try:
        transfer.is_folder_selectable_as_dest(str(ROOT), attack)
        raise AssertionError(f"막혀야 한다: {attack}")
    except PathOutsideRootError:
        pass
print("2) 폴더 확인 OK")


async def main():
    cfg = Path(tempfile.mkdtemp()) / "rclone.conf"
    cfg.write_text("[r]\n")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # Scenario 3: 웹툰 대상 등록/수정 — 로컬 보관 폴더가 루트 밖이면 400이고 대상이 저장되지 않는다. 루트 안은 그대로 저장된다
        for attack in ATTACKS:
            r = await c.post("/api/archive/targets", json={"title_id": "900", "dest_base_path": attack, "dest_type": "local"})
            assert r.status_code == 400 and "잘못된 경로" in r.json()["detail"], (attack, r.status_code, r.text)
        assert repository.get_archive_target("900") is None
        r = await c.post("/api/archive/targets", json={"title_id": "900", "dest_base_path": "inside", "dest_type": "local"})
        assert r.status_code == 200 and r.json()["dest_base_path"] == "inside", r.text
        r = await c.post("/api/archive/targets", json={"title_id": "900", "dest_base_path": "../outside", "dest_type": "local"})
        assert r.status_code == 400 and repository.get_archive_target("900").dest_base_path == "inside"               # 수정 요청도 거부되고 기존 값은 그대로
        print("3) 웹툰 대상 저장 방어 OK")

        # Scenario 4: 폴더 대상 등록/수정 — 로컬 목적지가 루트 밖이면 400
        body = {"source_dest_type": "local", "source_path": "inside", "dest_base_path": "../outside", "dest_type": "local"}
        r = await c.post("/api/archive/folder-targets", json=body); assert r.status_code == 400 and "잘못된 경로" in r.json()["detail"], r.text
        r = await c.post("/api/archive/folder-targets", json={**body, "dest_base_path": "보관"}); assert r.status_code == 200, r.text
        tid = r.json()["title_id"]
        r = await c.post(f"/api/archive/folder-targets/{tid}", json={**body, "dest_base_path": "/etc"}); assert r.status_code == 400, r.text
        assert repository.get_archive_target(tid).dest_base_path == "보관"
        print("4) 폴더 대상 저장 방어 OK")

        # Scenario 5: 아카이빙 공통 설정의 기본 그릇 폴더 — 로컬일 때 루트 밖이면 400이고 저장하지 않는다. rclone 경로는 검사하지 않는다
        settings_body = {"default_base_path": "../outside", "default_dest_type": "local", "conflict_policy": "skip", "on_finish_unsubscribe": True}
        r = await c.post("/api/archive/settings", json=settings_body); assert r.status_code == 400 and "잘못된 경로" in r.json()["detail"], r.text
        assert repository.get_setting("archive_default_base_path") is None
        r = await c.post("/api/archive/settings", json={**settings_body, "default_base_path": "완결"}); assert r.status_code == 200 and r.json()["default_base_path"] == "완결"
        print("5) 기본 그릇 폴더 방어 OK")

        # Scenario 6: 폴더 비었는지 확인 API — 루트 밖은 400(비었는지 여부를 알려 주지 않는다)
        for attack in ATTACKS:
            r = await c.get("/api/archive/folder-check", params={"dest_type": "local", "path": attack})
            assert r.status_code == 400 and "잘못된 경로" in r.json()["detail"], (attack, r.status_code, r.text)
        assert (await c.get("/api/archive/folder-check", params={"dest_type": "local", "path": "없는폴더"})).json() == {"selectable": True}
        print("6) 폴더 확인 API 방어 OK")
    assert (OUTSIDE / "secret.txt").exists()


asyncio.run(main())
print("ALL OK")
