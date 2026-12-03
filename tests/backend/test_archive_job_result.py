"""아카이빙 실행의 결과(성공/실패) — 파일 이동 실패가 하나라도 있으면 정기 실행도 수동 실행도 "실패"로 끝나고 실행 이력에도 실패로 저장된다(예전에는 항상 성공으로 저장됐다).
이름 충돌만 있었던 실행은 문제가 아니므로 성공이다."""
import asyncio
from pathlib import Path

import httpx

from app import archiver, db, discord_notify, job_status, rclone_updater, repository, viewer_scan
db.get_connection()
import app.main as m
import app.scheduler.archive_job as aj
from app.config import get_settings
from fakes import discord_fake

async def no_update(*args, **kwargs): return "rclone 업데이트 확인 생략(테스트)"
rclone_updater.check_and_update = no_update
sent = []; discord_notify.send_webhook_notification = discord_fake(sent)
viewer_scan.note_library_changed = lambda *a, **k: None
snap = lambda: job_status.snapshot()["archive"]                    # 정기 칸
snap_manual = lambda: job_status.snapshot()["archive_manual"]      # 수동 "지금 이동" 칸
last_history = lambda: [e for e in repository.list_job_history(50, trigger_type="scheduled") if e["job_name"] == "archive"][0]
last_manual_history = lambda: [e for e in repository.list_job_history(50, trigger_type="manual") if e["job_name"] == "archive"][0]

# ── 정기 실행: 가짜 아카이버로 충돌/실패를 만들어 결과만 본다 ──
case = {"conflicts": [], "failures": [], "pending_failures": []}
def periodic(archive_root, download_root, rclone_config, log_fn, conflicts, failures, kakao_root, provider):
    log_fn("[작품] 이동 실패: 002.zip — 크기 불일치") if case["failures"] else None
    conflicts.extend(case["conflicts"]); failures.extend(case["failures"]); return 1
def pending(archive_root, download_root, rclone_config, log_fn, conflicts, failures, kakao_root):
    failures.extend(case["pending_failures"]); return 0
archiver.run_periodic_archive, archiver.process_pending_finish_archives = periodic, pending
def scheduled(**kw):
    case.update(conflicts=[], failures=[], pending_failures=[]); case.update(kw); sent.clear(); asyncio.run(aj.run_archive_job())

scheduled(); assert snap()["status"] == "success" and last_history()["status"] == "success"
print("1) 문제 없으면 성공 OK")
scheduled(conflicts=[("작품", "001.zip", "rename")]); assert snap()["status"] == "success" and last_history()["status"] == "success" and sent, "충돌만이면 성공(알림은 간다)"
print("2) 충돌만 있으면 성공 OK")
scheduled(failures=[("작품", "002.zip", "크기 불일치")])
assert snap()["status"] == "error" and last_history()["status"] == "error" and any("이동 실패: 002.zip" in line for line in last_history()["log"]) and sent, (snap()["status"], sent)
print("3) 정기 실행 이동 실패 → 실패 OK")
scheduled(pending_failures=[("완결작", "009.zip", "권한 없음")]); assert snap()["status"] == "error" and last_history()["status"] == "error"
print("4) 완결 대기열 이동 실패 → 실패 OK")
# 읽음 상태 조회 실패(뷰어 문제로 옮기지 못함, 이력 줄 없음)는 파일 이동 실패와 따로 센다 — "이동 실패 N건 → 이력에서 확인"이라고 안내하면 이력에서 찾을 수 없다 (Codex 리뷰 반영)
LOOKUP = ("읽음작", "(읽음 상태 확인 실패)", "뷰어의 읽음 상태를 확인하지 못해 옮기지 않았습니다(다음 실행에서 다시 확인합니다)")
scheduled(failures=[LOOKUP])
log = "\n".join(snap()["log"])
assert snap()["status"] == "error" and "확인 실패 1건" in log and "뷰어의 읽음 상태를 확인하지 못해" in log and "이동 실패 1건" not in log, log      # 옮기지 못했으니 결과는 실패, 안내는 사실대로(사유도 로그에)
print("4-1) 읽음 조회 실패만 → 실패 + 따로 안내 OK")
scheduled(failures=[LOOKUP, ("작품", "002.zip", "크기 불일치")])
log = "\n".join(snap()["log"])
assert "확인 실패 1건" in log and "이동 실패 1건" in log, log
print("4-2) 둘 다 있으면 각각 안내 OK")
# 폴더 대상 사전 점검 실패(원본 폴더 없음, 원격 정보 오류, 목록 조회 실패 — 파일 이름 자리에 "-")도 같다: 이력 줄이 없으니 이동 실패로 세지 않고 사유를 로그에 남긴다
scheduled(failures=[("없는폴더", "-", "원본 폴더가 존재하지 않습니다."), ("원격폴더", "-", "원본 원격 폴더 목록 조회 실패: 연결 실패")])
log = "\n".join(snap()["log"])
assert snap()["status"] == "error" and "확인 실패 2건" in log and "없는폴더: 원본 폴더가 존재하지 않습니다." in log and "원격폴더: 원본 원격 폴더 목록 조회 실패: 연결 실패" in log and "이동 실패 " not in log, log
print("4-3) 폴더 사전 점검 실패 → 따로 안내 + 사유 OK")
archiver.run_periodic_archive = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("디스크 오류"))
scheduled(); assert snap()["status"] == "error" and last_history()["status"] == "error", "예외로 끝나도 실패(예전과 같다)"
print("5) 예외 → 실패 OK")

# ── 수동 실행(POST /api/archive/run): 실제 이동 함수를 쓰고 한 파일만 실패시킨다 ──
importlib_reload = __import__("importlib").reload
importlib_reload(archiver)
st = get_settings(); A = Path(st.archive_root); D = Path(st.download_root); A.mkdir(parents=True, exist_ok=True); D.mkdir(parents=True, exist_ok=True)
repository.upsert_new(title_id="911", title="수동결과작", added_source=repository.SOURCE_MANUAL); repository.upsert_archive_target("911", "보관911", enabled=True)
def make(nums):
    d = D / "수동결과작"; d.mkdir(parents=True, exist_ok=True)
    for p in d.glob("*.zip"): p.unlink()
    for n in nums: (d / f"{n:04d} {n}화.zip").write_bytes(b"zip")
orig_move = archiver.title_archive._move_episode_file
def flaky(dest_type, s, name, policy, *a):
    if s.name.startswith("0002"): raise OSError("올라간 파일의 크기가 원본과 다릅니다(원격 1, 원본 3바이트)")
    return orig_move(dest_type, s, name, policy, *a)
async def run_manual(**body):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        assert (await c.post("/api/archive/run", json=body)).status_code == 200
        for _ in range(400):
            await asyncio.sleep(0.05)
            if snap_manual()["status"] != "running": return
    raise AssertionError("20초 안에 끝나지 않았다")
make([1, 2, 3, 4]); archiver.title_archive._move_episode_file = flaky
asyncio.run(run_manual(title_ids=["911"])); archiver.title_archive._move_episode_file = orig_move
assert snap_manual()["status"] == "error" and last_manual_history()["status"] == "error", snap_manual()["status"]
assert any("이동 실패: 0002 2화.zip" in line for line in last_manual_history()["log"]), last_manual_history()["log"]
failed = [r for r in repository.list_archive_history(1, 50, status="failed")[0] if r["title_id"] == "911"]
assert [r["file_name"] for r in failed] == ["0002 2화.zip"] and failed[0]["trigger_type"] == "manual" and "원격 1, 원본 3바이트" in failed[0]["error_msg"], failed
print("6) 수동 실행 이동 실패 → 실패 + 이력 OK")
make([11, 12, 13]); asyncio.run(run_manual(title_ids=["911"]))
assert snap_manual()["status"] == "success" and last_manual_history()["status"] == "success"
print("7) 수동 실행 정상 → 성공 OK")

# ── 폴더 일괄 이동(POST /api/archive/bulk-move)도 같다: 파일 이동 실패가 하나라도 있으면 "bulk_move" 실행 결과가 실패, 없으면 성공 (Codex 리뷰 반영) ──
def bulk_history(): return [e for e in repository.list_job_history(50) if e["job_name"] == "bulk_move"][0]
async def run_bulk(source, dest):
    body = {"source_type": "local", "source_path": source, "source_local_root": "archive", "dest_type": "local", "dest_path": dest, "dest_local_root": "archive"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        assert (await c.post("/api/archive/bulk-move", json=body)).status_code == 200
        for _ in range(400):
            await asyncio.sleep(0.05)
            if job_status.snapshot()["bulk_move"]["status"] != "running": return job_status.snapshot()["bulk_move"]
    raise AssertionError("20초 안에 끝나지 않았다")
def mkfolder(rel, files):
    d = A / rel; d.mkdir(parents=True, exist_ok=True)
    for name in files: (d / name).write_bytes(b"x")
orig_single = archiver.folder_archive._bulk_move_single_file
def flaky_single(**kw):
    if kw["rel_path"].startswith("0002"): raise OSError("디스크 오류")
    return orig_single(**kw)
mkfolder("일괄원본1", ["0001_1화.zip", "0002_2화.zip"]); archiver.folder_archive._bulk_move_single_file = flaky_single
status = asyncio.run(run_bulk("일괄원본1", "일괄대상1")); archiver.folder_archive._bulk_move_single_file = orig_single
assert status["status"] == "error" and bulk_history()["status"] == "error" and any("실패" in line for line in bulk_history()["log"]), status
assert any("이동 실패 1건" in line for line in status["log"]), status["log"]
print("8) 일괄 이동 실패 → 실패 OK")
mkfolder("일괄원본2", ["0001_1화.zip", "0002_2화.zip"])
status = asyncio.run(run_bulk("일괄원본2", "일괄대상2")); assert status["status"] == "success" and bulk_history()["status"] == "success", status
print("9) 일괄 이동 정상 → 성공 OK")
