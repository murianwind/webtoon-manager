"""rclone 원격 이름 검증 — 요청의 remote가 설정 파일에 등록된 원격이 아니면 400으로 거절한다.
':local' 같은 즉석 원격(on-the-fly remote)을 그대로 'remote:path'로 넘기면 설정 파일 없이 서버의 임의 폴더를 조회·생성할 수 있었다(보안 점검 high).
https://rclone.org/docs/#connection-strings"""
import asyncio
import tempfile
from pathlib import Path

import httpx

from app import db, repository, rclone_client
from app.config import get_settings
db.get_connection()
import app.main as m
from fake_rclone import FakeRclone

fake = FakeRclone()
fake.create_folder("", "gdrive", "보관")
fake.install()
ran = []
real_create, real_list = rclone_client.create_folder, rclone_client.list_folders
rclone_client.create_folder = lambda c, r, p: ran.append(r) or real_create(c, r, p)
rclone_client.list_folders = lambda c, r, p: ran.append(r) or real_list(c, r, p)
rclone_client.is_folder_empty = lambda c, r, p: ran.append(r) or True

config = Path(tempfile.mkdtemp()) / "rclone.conf"
config.write_text("[gdrive]\ntype = drive\n")
get_settings().rclone_config_path = str(config)

BAD = [":local", "nope", "gdrive,root_folder_id=x", "", ":local:/etc"]


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        async def rejected(method, url, **kw):
            r = await c.request(method, url, **kw)
            assert r.status_code == 400, (url, kw, r.status_code, r.text)

        for bad in BAD:
            # Scenario 1: 폴더 조회·확인·생성
            await rejected("GET", "/api/archive/rclone/folders", params={"remote": bad, "path": "etc"})
            await rejected("GET", "/api/archive/folder-check", params={"dest_type": "rclone", "remote": bad, "path": "etc"})
            await rejected("POST", "/api/archive/rclone/folders", json={"remote": bad, "path": "tmp/x"})
            # Scenario 2: 보관 대상·폴더 대상·기본 보관 폴더 저장, 일괄 이동, 파일명 미리보기
            spec = f"{bad}:etc"
            await rejected("POST", "/api/archive/targets", json={"title_id": "1", "dest_type": "rclone", "dest_base_path": spec})
            await rejected("POST", "/api/archive/folder-targets", json={"source_dest_type": "rclone", "source_path": spec, "dest_type": "rclone", "dest_base_path": "gdrive:보관"})
            await rejected("POST", "/api/archive/folder-targets", json={"source_dest_type": "rclone", "source_path": "gdrive:원본", "dest_type": "rclone", "dest_base_path": spec})
            await rejected("POST", "/api/archive/settings", json={"default_base_path": spec, "default_dest_type": "rclone", "conflict_policy": "skip", "on_finish_unsubscribe": False})
            await rejected("POST", "/api/archive/bulk-move", json={"source_type": "rclone", "source_path": spec, "dest_type": "rclone", "dest_path": "gdrive:보관"})
            await rejected("POST", "/api/archive/bulk-move", json={"source_type": "rclone", "source_path": "gdrive:원본", "dest_type": "rclone", "dest_path": spec})
            await rejected("POST", "/api/archive/preview-filename", json={"source_type": "folder", "source_dest_type": "rclone", "source_path": spec, "template": "{title}"})
        assert ran == [] and repository.list_archive_targets() == [], (ran, repository.list_archive_targets())
        print("1) 등록되지 않은 원격은 모든 진입점에서 400 OK")

        # Scenario 3: 폴더 대상 수정도 같은 검사
        r = await c.post("/api/archive/folder-targets", json={"source_dest_type": "rclone", "source_path": "gdrive:원본", "dest_type": "rclone", "dest_base_path": "gdrive:보관"})
        assert r.status_code == 200, r.text
        await rejected("POST", f"/api/archive/folder-targets/{r.json()['title_id']}", json={"source_dest_type": "rclone", "source_path": ":local:/etc", "dest_type": "rclone", "dest_base_path": "gdrive:보관"})
        # Scenario 4: 등록된 원격은 그대로 동작한다
        assert (await c.get("/api/archive/rclone/folders", params={"remote": "gdrive"})).status_code == 200
        assert (await c.post("/api/archive/rclone/folders", json={"remote": "gdrive", "path": "새 폴더"})).status_code == 200
        assert (await c.get("/api/archive/folder-check", params={"dest_type": "rclone", "remote": "gdrive", "path": "새 폴더"})).status_code == 200
        print("2) 등록된 원격은 정상 동작 OK")


asyncio.run(main())

# Scenario 5: 저장돼 있던 값(백업 복원 등)이 실행 단계에 닿아도 즉석 원격은 rclone을 부르지 않는다
import subprocess
calls = []
subprocess.run = lambda cmd, **kw: calls.append(cmd)
for args in (["lsjson", ":local:/etc"], ["moveto", "/a", ":local:/etc/x"]):
    try:
        rclone_client._run("/conf", args)
        raise AssertionError("즉석 원격이 실행됐다: " + str(args))
    except rclone_client.RcloneError:
        pass
assert calls == [], calls
print("3) 실행 단계에서도 즉석 원격 거부 OK")
print("ALL OK")
