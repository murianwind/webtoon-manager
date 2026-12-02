"""아카이빙 이력의 성공/실패 — 이동을 시도한 회차는 성공이든 실패든 한 줄씩 남고(실패는 사유 전문과 함께), 실패 줄은 "이미 옮긴 회차" 판단에 쓰이지 않으며,
조회 API에서 성공/실패로 걸러 볼 수 있고, 예전 DB/백업(칸이 없던 때)은 모두 성공으로 읽힌다. (정기/수동/완결/폴더 대상/폴더 일괄 이동이 같은 규칙)"""
import asyncio
from pathlib import Path
from types import SimpleNamespace as NS

import httpx

from app import archiver, db, repository
from app.archiver.params import ProgressReport, TitleArchiveJob
from app.config import get_settings
from fake_rclone import FakeRclone

db.get_connection()
import app.main as m

st = get_settings(); A = Path(st.archive_root); D = Path(st.download_root); A.mkdir(parents=True, exist_ok=True); D.mkdir(parents=True, exist_ok=True)
FakeRclone().install()
rows = lambda title_id=None: [r for r in repository.list_archive_history(1, 500)[0] if title_id is None or r["title_id"] == title_id]

# ── 1. 저장소: 기본은 성공, 실패는 사유와 함께 남는다. 조회 필터, 옮긴 파일 목록은 성공만 ──
repository.add_archive_history("t1", "작품", "0001.zip", "periodic")
repository.add_archive_history("t1", "작품", "0002.zip", "manual", status="failed", error_msg="올라간 파일의 크기가 원본과 다릅니다(원격 1, 원본 2바이트)")
repository.add_archive_history("t1", "작품", "0003.zip", "periodic", status="success")
by_name = {r["file_name"]: r for r in rows("t1")}
assert by_name["0001.zip"]["status"] == "success" and by_name["0001.zip"]["error_msg"] == "", by_name
assert by_name["0002.zip"]["status"] == "failed" and "원격 1, 원본 2바이트" in by_name["0002.zip"]["error_msg"], by_name
items, total = repository.list_archive_history(1, 30, status="failed"); assert [r["file_name"] for r in items] == ["0002.zip"] and total == 1, (items, total)
items, total = repository.list_archive_history(1, 30, status="success"); assert sorted(r["file_name"] for r in items) == ["0001.zip", "0003.zip"] and total == 2, (items, total)
assert repository.list_archive_history(1, 30)[1] == 3, "필터가 없으면 전부"
assert sorted(repository.list_archive_file_names("t1")) == ["0001.zip", "0003.zip"], "실패 줄은 이미 옮긴 파일로 세지 않는다"
try:
    repository.add_archive_history("t1", "작품", "x.zip", "manual", status="oops"); raise AssertionError("알 수 없는 상태는 거절")
except ValueError: pass
print("1) 저장소 OK")

# ── 2. 예전 DB(status/error_msg 칸이 없던 때)는 열 때 칸이 추가되고 기존 줄은 모두 성공 ──
with db.write_transaction() as cx:
    cx.execute("DROP TABLE archive_history")
    cx.execute("CREATE TABLE archive_history (id INTEGER PRIMARY KEY AUTOINCREMENT, title_id TEXT NOT NULL, title_name TEXT NOT NULL, file_name TEXT NOT NULL, archived_at TEXT NOT NULL, trigger_type TEXT NOT NULL)")
    cx.execute("INSERT INTO archive_history (title_id, title_name, file_name, archived_at, trigger_type) VALUES ('old', '옛작품', '0001.zip', '2026-01-01T00:00:00+00:00', 'periodic')")
    db._apply_migrations(cx)
old = rows("old"); assert len(old) == 1 and old[0]["status"] == "success" and old[0]["error_msg"] == "", old
print("2) 예전 DB 마이그레이션 OK")

# ── 3. 이동을 시도하는 모든 길이 실패를 남긴다: 웹툰 대상(정기/수동/완결 공통) ──
def make(title, nums):
    d = D / title; d.mkdir(parents=True, exist_ok=True)
    for n in nums: (d / f"{n:04d} {n}화.zip").write_bytes(f"zip{n}".encode())
    return d
orig_move = archiver.title_archive._move_episode_file
def flaky(dest_type, s, name, policy, *a):
    if s.name.startswith("0002"): raise OSError("올라간 파일의 크기가 원본과 다릅니다(원격 5, 원본 9바이트): 0002 2화.zip — 원본을 그대로 둡니다")
    return orig_move(dest_type, s, name, policy, *a)
archiver.title_archive._move_episode_file = flaky
make("작품D", [1, 2, 3, 4])
job = TitleArchiveJob(archive_root=st.archive_root, download_root=st.download_root, title_id="77", title_name="작품D", base_path="보관D", policy="skip", trigger_type="manual",
                      keep_last=True, dest_type="local", rclone_config_path="", writer_names=[])
moved = archiver._archive_title(job, ProgressReport(progress_callback=lambda _m: None, conflict_log=[], failure_log=[]))
archiver.title_archive._move_episode_file = orig_move
got = {r["file_name"]: r for r in rows("77")}
assert moved == 2 and got["0001 1화.zip"]["status"] == "success" and got["0003 3화.zip"]["status"] == "success", got
assert got["0002 2화.zip"]["status"] == "failed" and got["0002 2화.zip"]["trigger_type"] == "manual" and "원격 5, 원본 9바이트" in got["0002 2화.zip"]["error_msg"], got["0002 2화.zip"]
print("3) 웹툰 대상 실패 기록 OK")

# ── 4. 폴더 대상 ──
def mkfolder(rel, files):
    d = A / rel; d.mkdir(parents=True, exist_ok=True)
    for name, data in files.items(): (d / name).write_bytes(data)
mkfolder("원본F", {"0001_1화.zip": b"a", "0002_2화.zip": b"b", "0003_3화.zip": b"c"})
orig_single = archiver.folder_archive._bulk_move_single_file
def flaky_single(**kw):
    if kw["rel_path"].startswith("0002"): raise OSError("디스크 오류")
    return orig_single(**kw)
archiver.folder_archive._bulk_move_single_file = flaky_single
target = NS(display_name="", source_dest_type="local", source_path="원본F", dest_type="local", dest_base_path="대상F", filename_template_preset_id=None, title_id="folder_f")
archiver._archive_folder_target(target, "skip", "fake.conf", st.archive_root, False, lambda _m: None, [], [])
archiver.folder_archive._bulk_move_single_file = orig_single
got = {r["file_name"]: r for r in rows("folder_f")}
assert got["0001_1화.zip"]["status"] == "success" and got["0002_2화.zip"]["status"] == "failed" and got["0002_2화.zip"]["error_msg"] == "디스크 오류", got
print("4) 폴더 대상 실패 기록 OK")

# ── 5. 폴더 일괄 이동(제목 "원본 → 대상", title_id "-") ──
mkfolder("원본B", {"0001_1화.zip": b"a", "0002_2화.zip": b"b"})
archiver.folder_archive._bulk_move_single_file = flaky_single
archiver.bulk_move_folder(st.archive_root, st.archive_root, "fake.conf", "local", "원본B", "local", "대상B", lambda _m: None, "", False)
archiver.folder_archive._bulk_move_single_file = orig_single
got = {r["file_name"]: r for r in rows("-")}
assert got["0001_1화.zip"]["status"] == "success" and got["0002_2화.zip"]["status"] == "failed" and got["0002_2화.zip"]["trigger_type"] == "bulk_move" and got["0002_2화.zip"]["error_msg"] == "디스크 오류", got
print("5) 일괄 이동 실패 기록 OK")

# ── 6. 조회 API: status 필터와 응답 항목의 status/error_msg ──
async def api():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        body = (await c.get("/api/archive/history", params={"status": "failed"})).json()
        assert body["items"] and all(i["status"] == "failed" and i["error_msg"] for i in body["items"]) and body["total"] == len(body["items"]), body
        body = (await c.get("/api/archive/history", params={"status": "success"})).json()
        assert body["items"] and all(i["status"] == "success" for i in body["items"]), body
        assert (await c.get("/api/archive/history", params={"status": "oops"})).status_code == 422
        everything = (await c.get("/api/archive/history")).json()
        assert {i["status"] for i in everything["items"]} == {"success", "failed"}, everything
asyncio.run(api())
print("6) 조회 API OK")

# ── 7. 백업/복원: 상태와 사유가 그대로, 칸이 없는 예전 백업은 성공으로 ──
data = repository.export_all()
assert all("status" in r and "error_msg" in r for r in data["archive_history"]), data["archive_history"][:1]
before = sorted((r["file_name"], r["status"], r["error_msg"]) for r in rows())
repository.restore_all(data)
assert sorted((r["file_name"], r["status"], r["error_msg"]) for r in rows()) == before
legacy = repository.export_all()
for r in legacy["archive_history"]: r.pop("status"); r.pop("error_msg")
repository.restore_all(legacy)
assert rows() and all(r["status"] == "success" and r["error_msg"] == "" for r in rows()), rows()[:2]
print("7) 백업/복원 OK")

# ── 8. 백업 형식 버전: status/error_msg가 들어간 백업은 구버전 프로그램이 복원하지 못하게 버전을 올린다(구버전이 두 칸을 무시하면 실패 줄이 성공 줄로 복원된다) ──
assert repository.BACKUP_FORMAT_VERSION >= 3 and repository.export_all()["_meta"]["format_version"] >= 3, repository.BACKUP_FORMAT_VERSION
old_backup = repository.export_all(); old_backup["_meta"]["format_version"] = 2                       # 이 칸이 생기기 전 버전(2)의 백업은 그대로 복원된다(모두 성공)
for r in old_backup["archive_history"]: r.pop("status"); r.pop("error_msg")
repository.restore_all(old_backup); assert rows() and all(r["status"] == "success" for r in rows())
try:
    repository.restore_all({**repository.export_all(), "_meta": {"format_version": repository.BACKUP_FORMAT_VERSION + 1}}); raise AssertionError("더 새로운 버전은 거부")
except ValueError: pass
print("8) 백업 형식 버전 OK")
