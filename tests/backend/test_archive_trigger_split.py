"""아카이빙의 정기 실행과 수동 실행("지금 이동")이 섞이지 않는다.
- 정기 실행: 상태 칸 "archive", 통합 이력에 [정기]로 기록 / 수동 실행: 상태 칸 "archive_manual", 통합 이력에 [수동]으로 기록(이름은 같은 "archive") — 서로의 칸과 로그를 건드리지 않는다
- 둘은 같은 잠금을 쓴다: 정기 실행 중에 수동 실행을 누르면 시작하지 않고(409 + 안내), 수동 실행 중에 정기 실행 시간이 오면 건너뛰고 그 사실을 [정기] 이력에 남긴다
- 수동 실행이 어떻게 끝나든(성공/실패/예외) 잠금은 풀린다"""
import asyncio
import threading

import httpx

from app import archiver, db, repository
from app.notify import discord_notify
from app.core import job_status
from app.archiver import rclone_updater
from app.viewer import viewer_scan
db.get_connection()
import app.main as m
import app.scheduler.archive_job as aj
from fakes import discord_fake

async def no_update(*args, **kwargs): return "rclone 업데이트 확인 생략(테스트)"
rclone_updater.check_and_update = no_update
discord_notify.send_webhook_notification = discord_fake([])
viewer_scan.note_library_changed = lambda *a, **k: None
snap = lambda name: job_status.snapshot()[name]
text = lambda name: "\n".join(snap(name)["log"])
history = lambda trigger: [e for e in repository.list_job_history(50, trigger_type=trigger) if e["job_name"] == "archive"]

gate, entered = threading.Event(), threading.Event()
mode = {"manual": "ok"}
def periodic(archive_root, download_root, rclone_config, log_fn, conflicts, failures, kakao_root, provider, all_downloaded_provider):
    log_fn("[정기작품] 이동 완료: 0001.zip"); return 1
def manual_move(archive_root, download_root, ids, rclone_config, log_fn, full_move, kakao_root, provider, failures=None):
    log_fn("[수동작품] 이동 완료: 0002.zip")
    if mode["manual"] == "block": entered.set(); gate.wait(10)
    if mode["manual"] == "crash": raise RuntimeError("수동 중 예외")
    if mode["manual"] == "fail" and failures is not None: failures.append(("수동작품", "0002.zip", "크기 불일치"))
    return 1
archiver.run_periodic_archive, archiver.manual_archive_now = periodic, manual_move

async def post_run(client):
    return await client.post("/api/archive/run", json={"title_ids": ["1"]})
async def wait_finished(name, seconds=20):
    for _ in range(int(seconds / 0.05)):
        await asyncio.sleep(0.05)
        if snap(name)["status"] != "running": return
    raise AssertionError(f"{name}이 {seconds}초 안에 끝나지 않았다")
client = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test")

async def main():
    # Scenario 1: 정기 실행 — "archive" 칸과 [정기] 이력. 수동 칸은 그대로 비어 있다
    await aj.run_archive_job()
    assert snap("archive")["status"] == "success" and "[정기작품] 이동 완료" in text("archive") and snap("archive_manual")["status"] == "idle" and snap("archive_manual")["log"] == []
    assert len(history("scheduled")) == 1 and history("manual") == [] and history("scheduled")[0]["status"] == "success"
    print("1) 정기 실행 → 정기 칸/[정기] 이력 OK")

    # Scenario 2: 수동 실행 — "archive_manual" 칸과 [수동] 이력. 정기 칸/정기 이력은 그대로
    scheduled_before = (snap("archive"), len(history("scheduled")))
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await wait_finished("archive_manual")
    assert snap("archive_manual")["status"] == "success" and "[수동작품] 이동 완료" in text("archive_manual") and "[정기작품]" not in text("archive_manual"), text("archive_manual")
    assert (snap("archive"), len(history("scheduled"))) == scheduled_before, "수동 실행이 정기 칸/이력을 건드렸다"
    assert len(history("manual")) == 1 and history("manual")[0]["status"] == "success" and "[수동작품] 이동 완료" in "\n".join(history("manual")[0]["log"])
    print("2) 수동 실행 → 수동 칸/[수동] 이력 OK")

    # Scenario 3: 수동 실행이 실패로 끝나도, 예외로 끝나도 [수동] 이력에 실패로 남고 잠금이 풀린다
    for kind in ("fail", "crash"):
        mode["manual"] = kind
        async with client() as c:
            assert (await post_run(c)).status_code == 200
            await wait_finished("archive_manual")
        assert snap("archive_manual")["status"] == "error" and history("manual")[0]["status"] == "error", kind
        assert not aj.archive_lock.locked(), f"{kind} 뒤에 잠금이 풀려야 한다"
    print("3) 수동 실패/예외 → 실패 기록 + 잠금 해제 OK")

    # Scenario 4: 정기 실행 중에 수동 실행을 누르면 시작하지 않는다 — 409와 안내, 수동 칸/이력 변화 없음
    manual_runs_before = len(history("manual")); manual_state_before = dict(snap("archive_manual"))
    await aj.archive_lock.acquire()
    try:
        async with client() as c:
            res = await post_run(c)
        assert res.status_code == 409 and "정기 아카이빙" in res.json()["detail"] and "시작하지 않았습니다" in res.json()["detail"], (res.status_code, res.text)
        assert snap("archive_manual") == manual_state_before and len(history("manual")) == manual_runs_before
    finally:
        aj.archive_lock.release()
    print("4) 정기 실행 중 수동 실행 → 409 OK")

    # Scenario 5: 수동 실행 중에 정기 실행 시간이 오면 건너뛴다 — 정기 칸은 시작하지 않고, 건너뛴 사실이 [정기] 이력에 남는다
    mode["manual"] = "block"; gate.clear(); entered.clear()
    scheduled_runs_before = len(history("scheduled")); scheduled_slot_before = dict(snap("archive"))
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        for _ in range(200):
            if entered.is_set(): break
            await asyncio.sleep(0.05)
        assert entered.is_set() and snap("archive_manual")["status"] == "running"
        res = await post_run(c)    # 수동 실행 중에 다시 누르면 — 같은 잠금이라 시작하지 않는다
        assert res.status_code == 409 and "이미" in res.json()["detail"], (res.status_code, res.text)
        await asyncio.wait_for(aj.run_archive_job(), 3)        # 건너뛰지 않으면 잠금을 기다리며 멈춘다
        assert snap("archive") == scheduled_slot_before, "건너뛴 정기 실행이 정기 칸을 시작하면 안 된다"
        skipped = history("scheduled")
        assert len(skipped) == scheduled_runs_before + 1 and "건너뜁니다" in "\n".join(skipped[0]["log"]) and "수동" in "\n".join(skipped[0]["log"]), skipped[0]
        gate.set(); await wait_finished("archive_manual")
    assert not aj.archive_lock.locked()
    print("5) 수동 실행 중 정기 실행 → 건너뜀 + [정기] 이력 OK")

    # Scenario 6: 다 끝나면 정기/수동 모두 다시 정상 실행된다
    mode["manual"] = "ok"
    await aj.run_archive_job(); assert snap("archive")["status"] == "success"
    async with client() as c:
        assert (await post_run(c)).status_code == 200; await wait_finished("archive_manual")
    assert snap("archive_manual")["status"] == "success"
    print("6) 잠금 해제 뒤 정상 OK")

asyncio.run(main())
print("ALL PASS")
