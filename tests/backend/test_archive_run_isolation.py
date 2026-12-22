"""아카이빙 실행 — 대상 하나의 오류 격리(#52), 이동 중 취소 시 완결 대기열 유지(#53), 폴더 대상 완결 이동 중단 시 대상 유지(#60),
폴더 대상 정기 이력의 구분(#57), 일괄 이동 잠금(#56), 대상 수정 시 켜짐/꺼짐·프리셋 유지(#63 #64), 프리셋 이름 검사(#59)."""
import asyncio
from pathlib import Path

import httpx

from app import archiver, db, rclone_updater, repository
from app.archiver import cancel, title_archive
from app.config import get_settings
from app.scheduler import archive_job
db.get_connection()
import app.main as m


async def no_update():
    return "rclone 업데이트 확인 생략(테스트)"
rclone_updater.check_and_update = no_update  # 아카이빙 작업은 시작할 때 실제 GitHub에 접속한다 — 테스트에서는 가짜로

st = get_settings()
A = Path(st.archive_root); D = Path(st.download_root)
for d in (A, D):
    d.mkdir(parents=True, exist_ok=True)


def make_title(title_id: str, title: str, nums=(1, 2, 3)) -> Path:
    repository.upsert_new(title_id=title_id, title=title, added_source=repository.SOURCE_MANUAL)
    folder = D / title; folder.mkdir(parents=True, exist_ok=True)
    for n in nums:
        (folder / f"{n:04d} {n}화.zip").write_bytes(b"z")
    return folder


def make_folder(rel: str, nums=(1, 2, 3)) -> Path:
    folder = A / rel; folder.mkdir(parents=True, exist_ok=True)
    for n in nums:
        (folder / f"{n:04d}_{n}화.zip").write_bytes(b"z")
    return folder


def history(title_id: str):
    return [r for r in repository.list_archive_history(1, 500)[0] if r["title_id"] == title_id]


# Scenario 1 (#52): Given 대상 둘 중 앞 대상의 처리에서 예상하지 못한 오류가 난다 When 정기 아카이빙을 돌리면 Then 뒤 대상은 옮기고, 앞 대상은 실패 목록에 남는다
make_title("11", "오류작품"); make_title("12", "정상작품")
repository.upsert_archive_target("11", "보관/오류", True, "local"); repository.upsert_archive_target("12", "보관/정상", True, "local")
real_archive_title = title_archive._archive_title
def flaky_archive_title(job, report=None):
    if job.title_id == "11":
        raise OSError("폴더를 만들 수 없음")
    return real_archive_title(job, report)
title_archive._archive_title = flaky_archive_title
failures = []
moved = archiver.run_periodic_archive(st.archive_root, st.download_root, failure_log=failures)
assert moved == 2 and (A / "보관/정상" / "0001 1화.zip").exists(), moved
assert [(t, f) for t, f, _ in failures] == [("오류작품", "-")] and "폴더를 만들 수 없음" in failures[0][2], failures

# 수동 "지금 이동"도 같다
failures = []
make_title("12", "정상작품", nums=(4, 5))
moved = archiver.manual_archive_now(st.archive_root, st.download_root, ["11", "12"], failure_log=failures)
assert moved >= 1 and [(t, f) for t, f, _ in failures] == [("오류작품", "-")], (moved, failures)

# 완결 대기열: 앞 작품이 오류여도 뒤 작품은 처리하고, 오류 난 작품은 대기열에 남는다
repository.set_setting("archive_on_finish_unsubscribe", "1"); repository.set_setting("archive_default_base_path", "완결")
make_title("13", "완결정상")
repository.add_pending_finish_archive("11"); repository.add_pending_finish_archive("13")
failures = []
archiver.process_pending_finish_archives(st.archive_root, st.download_root, failure_log=failures)
pending = repository.list_pending_finish_archive()
assert "11" in pending and "13" not in pending and any(t == "오류작품" for t, _f, _r in failures), (pending, failures)
title_archive._archive_title = real_archive_title
print("1) 대상 하나의 오류 격리 OK")

# Scenario 2 (#53): Given 완결 대기열의 작품을 옮기는 도중 중단 요청 When 처리가 끝나면 Then 대기열과 아카이빙 대상이 그대로 남는다(남은 파일은 다음 실행에서)
repository.remove_pending_finish_archive("11")
make_title("14", "중단작품")
repository.upsert_archive_target("14", "보관/중단", True, "local")
repository.add_pending_finish_archive("14")
def cancel_midway(job, report=None):
    cancel.request()
    return 1
title_archive._archive_title = cancel_midway
cancel.reset()
archiver.process_pending_finish_archives(st.archive_root, st.download_root)
assert "14" in repository.list_pending_finish_archive() and repository.get_archive_target("14") is not None
title_archive._archive_title = real_archive_title
cancel.reset()
print("2) 이동 중 취소 시 대기열 유지 OK")

# Scenario 3 (#60): 폴더 대상 완결 이동 — 중단했거나 원본에 파일이 남으면 대상을 지우지 않고, 다 옮겨서 원본이 비면 지운다
make_folder("원본F")
tid = repository.create_folder_archive_target("폴더F", "local", "원본F", "보관F", "local")
real_move = archiver.folder_archive._move_folder_files
def move_one_then_cancel(rel_files, move, report):
    moved = real_move(rel_files[:1], move, report)
    cancel.request()
    return moved
archiver.folder_archive._move_folder_files = move_one_then_cancel
archiver.manual_archive_now(st.archive_root, st.download_root, [tid], full_move=True)
assert repository.get_archive_target(tid) is not None and list((A / "원본F").glob("*.zip")), "중단했으면 대상이 남아야 한다"
archiver.folder_archive._move_folder_files = real_move
cancel.reset()
archiver.manual_archive_now(st.archive_root, st.download_root, [tid], full_move=True)
assert repository.get_archive_target(tid) is None and not (A / "원본F").exists() and len(list((A / "보관F").glob("*.zip"))) == 3
print("3) 폴더 대상 완결 이동 중단 시 대상 유지 OK")

# Scenario 3-2 (#69 리뷰): 원본에 남은 파일 판정은 실제로 옮기는 파일(번호로 시작하는 zip, 정보 파일)만 센다 — 원격도 로컬과 같다.
# 목록을 읽지 못하면 None(모름)이라 대상을 지우지 않는다. 대상을 남길 때는 이유를 로그에 남긴다.
from app import rclone_client
from app.archiver.folder_archive import folder_source_has_files
real_list = rclone_client.list_top_level_files
remote_target = type("T", (), {"source_dest_type": "rclone", "source_path": "remote:원본"})()
for names, expected in ((["bonus.zip", "readme.txt"], False), (["0001_1화.zip"], True), (["info.xml"], True)):
    rclone_client.list_top_level_files = lambda *a, n=names: n
    assert folder_source_has_files(remote_target, "", st.archive_root) is expected, (names, expected)
def raise_(exc):
    def f(*a):
        raise exc
    return f
rclone_client.list_top_level_files = raise_(rclone_client.RcloneNotFoundError("code 3"))
assert folder_source_has_files(remote_target, "", st.archive_root) is False
rclone_client.list_top_level_files = raise_(rclone_client.RcloneError("인증 실패"))
assert folder_source_has_files(remote_target, "", st.archive_root) is None
rclone_client.list_top_level_files = real_list
local_dir = make_folder("원본L", nums=())
local_target = type("T", (), {"source_dest_type": "local", "source_path": "원본L"})()
(local_dir / "bonus.zip").write_bytes(b"z")
assert folder_source_has_files(local_target, "", st.archive_root) is False
real_iterdir = Path.iterdir
def broken_iterdir(self):
    if self.name == "원본L":
        raise PermissionError("읽기 실패")
    return real_iterdir(self)
Path.iterdir = broken_iterdir
assert folder_source_has_files(local_target, "", st.archive_root) is None, "목록을 읽지 못하면 모름(None)"
Path.iterdir = real_iterdir
make_folder("원본K", nums=(1, 2))
kid = repository.create_folder_archive_target("폴더K", "local", "원본K", "보관K", "local")
title_archive.folder_source_has_files = lambda *a: None
lines = []
archiver.manual_archive_now(st.archive_root, st.download_root, [kid], progress_callback=lines.append, full_move=True)
title_archive.folder_source_has_files = folder_source_has_files
assert repository.get_archive_target(kid) is not None and any("남겨" in line for line in lines), lines
print("3-2) 원본 남은 파일 판정·대상 유지 안내 OK")

# Scenario 3-3 (#69 리뷰): 충돌 정책이 건너뛰기이고 보관 폴더에 같은 이름이 있어 원본에 파일이 남으면, 대상을 남기고 직접 확인하라고 안내한다(다시 실행해도 또 건너뛰므로 "다음 실행에서 옮긴다"고 하지 않는다)
make_folder("원본S", nums=(1, 2))
make_folder("보관S", nums=(1,))
sid = repository.create_folder_archive_target("폴더S", "local", "원본S", "보관S", "local")
lines = []
archiver.manual_archive_now(st.archive_root, st.download_root, [sid], progress_callback=lines.append, full_move=True)
kept = [line for line in lines if "남겨" in line]
assert repository.get_archive_target(sid) is not None and (A / "원본S" / "0001_1화.zip").exists(), lines
assert kept and "건너뛴" in kept[0] and "다음 실행" not in kept[0], kept
print("3-3) 건너뛴 파일 안내 OK")

# Scenario 4 (#57): 폴더 대상을 정기 아카이빙이 옮기면 이력에 "정기"(periodic)로, 수동이면 "수동"(manual)으로 남는다
for t in repository.list_archive_targets():
    repository.set_archive_target_enabled(t.title_id, False)
make_folder("원본P", nums=(1, 2))
pid = repository.create_folder_archive_target("폴더P", "local", "원본P", "보관P", "local")
archiver.run_periodic_archive(st.archive_root, st.download_root)
assert [r["trigger_type"] for r in history(pid)] == ["periodic"], history(pid)
make_folder("원본P", nums=(3, 4))
archiver.manual_archive_now(st.archive_root, st.download_root, [pid])
assert {r["trigger_type"] for r in history(pid)} == {"manual", "periodic"} and history(pid)[-1]["trigger_type"] == "periodic", history(pid)
print("4) 폴더 대상 정기 이력 구분 OK")


async def api_scenarios():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # Scenario 5 (#56): 아카이빙(정기/수동/일괄 이동)이 돌고 있으면 일괄 이동은 409로 시작하지 않는다
        body = {"source_type": "local", "source_path": "없는원본", "source_local_root": "archive", "dest_type": "local", "dest_path": "어딘가", "dest_local_root": "archive"}
        await archive_job.archive_lock.acquire()
        r = await c.post("/api/archive/bulk-move", json=body)
        archive_job.archive_lock.release()
        assert r.status_code == 409 and "실행 중" in r.json()["detail"], r.text
        r = await c.post("/api/archive/bulk-move", json=body); assert r.status_code == 200
        r2 = await c.post("/api/archive/bulk-move", json=body); assert r2.status_code == 409, r2.text      # 막 시작한 일괄 이동과도 겹치지 않는다
        for _ in range(200):
            await asyncio.sleep(0.02)
            if not archive_job.archive_lock.locked():
                break
        assert not archive_job.archive_lock.locked(), "끝나면 잠금이 풀려야 한다"
        print("5) 일괄 이동 잠금 OK")

        # Scenario 5-2 (#69 리뷰): 일괄 이동이 잠금을 잡고 있으면 "지금 이동"의 409와 정기 실행 건너뜀 이력이 일괄 이동 때문이라고 알린다
        from app import job_status
        await archive_job.archive_lock.acquire()
        job_status.start("bulk_move")
        r = await c.post("/api/archive/run", json={})
        await archive_job.run_archive_job()
        job_status.finish("bulk_move", success=True)
        archive_job.archive_lock.release()
        assert r.status_code == 409 and "일괄 이동" in r.json()["detail"], r.text
        skipped = [h for h in repository.list_job_history(50) if h["job_name"] == "archive" and any("건너뜁니다" in line for line in h["log"])]
        assert skipped and "일괄 이동" in " ".join(skipped[0]["log"]), skipped
        print("5-2) 일괄 이동 중 안내 OK")

        # Scenario 6 (#64): 꺼 둔 웹툰 대상의 보관 위치만 바꿔도 꺼진 채로 남는다. 새로 등록하면 켜진다
        r = await c.post("/api/archive/targets", json={"title_id": "21", "dest_base_path": "보관/a", "dest_type": "local"}); assert r.json()["enabled"] is True
        await c.post("/api/archive/targets/21/disable")
        r = await c.post("/api/archive/targets", json={"title_id": "21", "dest_base_path": "보관/b", "dest_type": "local"})
        assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["dest_base_path"] == "보관/b", r.text
        print("6) 수정해도 꺼짐 유지 OK")

        # Scenario 7 (#63): 폴더 대상 수정 때 고른 파일명 프리셋이 저장되고(기본으로 되돌리기 포함), 없는 프리셋은 404
        preset = (await c.post("/api/archive/presets", json={"name": "규칙", "template": "{title} {episode_no}"})).json()
        folder_body = {"display_name": "폴더X", "source_dest_type": "local", "source_path": "원본X", "dest_base_path": "보관X", "dest_type": "local"}
        fid = (await c.post("/api/archive/folder-targets", json=folder_body)).json()["title_id"]
        r = await c.post(f"/api/archive/folder-targets/{fid}", json={**folder_body, "filename_template_preset_id": preset["id"]})
        assert r.status_code == 200 and r.json()["filename_template_preset_id"] == preset["id"], r.text
        r = await c.post(f"/api/archive/folder-targets/{fid}", json={**folder_body, "filename_template_preset_id": None})
        assert r.json()["filename_template_preset_id"] is None
        r = await c.post(f"/api/archive/folder-targets/{fid}", json={**folder_body, "filename_template_preset_id": 99999}); assert r.status_code == 404
        print("7) 폴더 대상 수정 프리셋 저장 OK")

        # Scenario 8 (#59): 프리셋 수정도 만들기와 같이 빈 이름을 거부하고 이름 앞뒤 공백을 정리한다
        r = await c.post(f"/api/archive/presets/{preset['id']}", json={"name": "   ", "template": ""}); assert r.status_code == 400 and "이름" in r.json()["detail"], r.text
        assert (await c.post("/api/archive/presets", json={"name": "", "template": ""})).status_code == 400
        r = await c.post(f"/api/archive/presets/{preset['id']}", json={"name": "  새 이름 ", "template": ""}); assert r.json()["name"] == "새 이름"
        assert repository.get_filename_template_preset(preset["id"]).name == "새 이름"
        print("8) 프리셋 이름 검사 OK")

asyncio.run(api_scenarios())
print("ALL OK")
