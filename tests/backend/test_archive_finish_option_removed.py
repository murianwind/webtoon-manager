"""완결 자동이동 옵션 제거 — 완결작을 구독해제해도 대기열을 만들지 않고, 아카이빙은 읽음 규칙(구독해제 + 모두 읽음이면 전부 이동)만 따른다.
예전에 옵션을 켜 둔 설치(설정 값과 대기열 행이 DB에 남아 있음)와 예전 백업 파일도 그대로 쓸 수 있어야 한다."""
import asyncio
from pathlib import Path

import httpx

from app import db, repository
from app.archiver import rclone_updater
from app.config import get_settings
db.get_connection()
import app.main as m

st = get_settings(); A = Path(st.archive_root); D = Path(st.download_root)
A.mkdir(parents=True, exist_ok=True); D.mkdir(parents=True, exist_ok=True)

async def no_update(*args, **kwargs): return "rclone 업데이트 확인 생략(테스트)"
rclone_updater.check_and_update = no_update

LEGACY_QUEUE = "CREATE TABLE IF NOT EXISTS archive_pending_finish (title_id TEXT PRIMARY KEY, marked_at TEXT NOT NULL)"


async def main():
    from app.scheduler.archive_job import run_archive_job

    # GIVEN 예전에 옵션을 켜 뒀고 대기열에 완결작이 남아 있는 설치
    repository.set_setting("archive_on_finish_unsubscribe", "1"); repository.set_setting("archive_default_base_path", "완결보관")
    db.get_connection().execute(LEGACY_QUEUE)
    db.get_connection().execute("INSERT OR IGNORE INTO archive_pending_finish VALUES ('100', '2026-01-01T00:00:00+00:00')")
    db.get_connection().commit()
    for title_id, title in (("100", "대기열작"), ("101", "새완결작")):
        repository.upsert_new(title_id, title); repository.mark_finished(title_id)
        d = D / title; d.mkdir()
        for n in (1, 2): (d / f"{n:04d}_{n}화.zip").write_bytes(b"zip")
    repository.set_status("100", repository.STATUS_UNSUBSCRIBED)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # WHEN 완결작을 구독해제하고 정기 아카이빙을 돌리면
        assert (await c.post("/api/webtoons/101/unsubscribe")).status_code == 200
        await run_archive_job()

        # THEN 아카이빙 대상이 아닌 완결작은 옮기지 않는다
        for title in ("대기열작", "새완결작"):
            assert sorted(p.name for p in (D / title).iterdir()) == ["0001_1화.zip", "0002_2화.zip"], title
        assert not (A / "완결보관").exists()
        print("1) 완결 구독해제해도 옮기지 않음 OK")

        # THEN 설정 API에는 옵션과 기본 그릇 폴더가 없다
        body = (await c.get("/api/archive/settings")).json()
        assert not {"on_finish_unsubscribe", "default_base_path", "default_dest_type"} & set(body), body
        r = await c.post("/api/archive/settings", json={"conflict_policy": "rename"})
        assert r.status_code == 200 and r.json()["conflict_policy"] == "rename", r.text
        print("2) 설정 API에서 항목 제거 OK")

    # GIVEN 대기열이 들어 있는 예전 백업 WHEN 복원하면 THEN 오류 없이 나머지가 복원된다
    backup = repository.export_all()
    assert "archive_pending_finish" not in backup
    backup["archive_pending_finish"] = [{"title_id": "100", "marked_at": "2026-01-01T00:00:00+00:00"}]
    repository.restore_all(backup)
    assert repository.get("101") is not None
    print("3) 예전 백업 복원 OK")

    # THEN 화면에서 "완결 자동이동 설정" 카드가 없다
    html = (Path(m.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    assert "완결 자동이동" not in html and "archive-on-finish-toggle" not in html and "archive-default-folder-picker" not in html
    print("4) 화면 카드 제거 OK")
    print("ALL OK")


asyncio.run(main())
