"""신작 스캔의 정기 실행(스케줄)과 수동 실행(지금 실행 버튼)이 섞이지 않는다.
- 정기 실행: 상태 칸 "discovery", 통합 이력에 [정기]로 기록 / 수동 실행: 상태 칸 "discovery_manual", 통합 이력에 [수동]으로 기록(이름은 같은 "discovery") — 서로의 칸과 로그를 건드리지 않는다
- 단계 안쪽(카카오 작가 신작 스캔, 구독해제 웹툰 새 에피소드 확인)이 남기는 로그도 지금 도는 실행의 칸으로 간다
- 둘은 같은 잠금을 쓴다: 정기 실행 중에 수동 실행을 누르면 시작하지 않고(409 + 안내), 수동 실행 중에 정기 실행 시간이 오면 건너뛰고 그 사실을 [정기] 이력에 남긴다
- 수동 실행이 어떻게 끝나든(성공/실패/예외) 잠금은 풀린다"""
import asyncio

import httpx

from app import db, repository
from app.core import job_status
from app.subscription import new_episode_watch, tracker
db.get_connection()
import app.main as m
from app.scheduler import discovery_job as dj

snap = lambda name: job_status.snapshot()[name]
text = lambda name: "\n".join(snap(name)["log"])
history = lambda trigger: [e for e in repository.list_job_history(50, trigger_type=trigger) if e["job_name"] == "discovery"]
client = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test")

mode = {"step": "ok"}
gate = entered = None
async def noop(*a, **k): return 0
async def lst(*a, **k): return []
async def tags(*a, **k):                                              # 가운데 단계 — 멈추거나 실패시킬 수 있다
    if mode["step"] == "block": entered.set(); await gate.wait()
    if mode["step"] == "crash": raise RuntimeError("태그 스캔 장애")
async def kakao_authors(session, settings, job="discovery"):          # 단계 안쪽에서 남기는 로그 — 지금 도는 실행의 칸으로 가야 한다
    job_status.log_line(job, "카카오 작가 안쪽 줄"); return 0
async def episodes(session, settings, job="discovery"):
    job_status.log_line(job, "새 에피소드 안쪽 줄"); return 0
async def notify(*a, **k): pass
tracker.exclude_auto_added_daily_plus, tracker.backfill_missing_thumbnails = lst, noop
tracker.scan_subscriptions_for_updates, tracker.discover_titles_for_unlinked_watched_authors = noop, lst
tracker.scan_curation_tags, tracker.refresh_inactive_metadata = tags, noop
tracker.scan_kakao_authors_for_new_titles, new_episode_watch.run = kakao_authors, episodes
dj._notify_newly_finished = notify

async def post_run(c): return await c.post("/api/jobs/discovery/run")
async def wait_finished(name, seconds=20):
    for _ in range(int(seconds / 0.05)):
        await asyncio.sleep(0.05)
        if snap(name)["status"] != "running": return
    raise AssertionError(f"{name}이 {seconds}초 안에 끝나지 않았다")

async def main():
    global gate, entered
    gate, entered = asyncio.Event(), asyncio.Event()

    # Scenario 1: 정기 실행 — "discovery" 칸과 [정기] 이력. 안쪽 단계의 로그도 정기 칸에 남고, 수동 칸은 그대로 비어 있다
    await dj.run_discovery_job()
    assert snap("discovery")["status"] == "success" and "카카오 작가 안쪽 줄" in text("discovery") and "새 에피소드 안쪽 줄" in text("discovery")
    assert snap("discovery_manual")["status"] == "idle" and snap("discovery_manual")["log"] == []
    assert len(history("scheduled")) == 1 and history("manual") == [] and history("scheduled")[0]["status"] == "success"
    print("1) 정기 실행 → 정기 칸/[정기] 이력 OK")

    # Scenario 2: 수동 실행 — "discovery_manual" 칸과 [수동] 이력. 안쪽 단계의 로그도 수동 칸으로 가고, 정기 칸/정기 이력은 그대로
    scheduled_before = (snap("discovery"), len(history("scheduled")))
    async with client() as c:
        assert (await post_run(c)).json() == {"status": "started"}
        await wait_finished("discovery_manual")
    assert snap("discovery_manual")["status"] == "success" and "카카오 작가 안쪽 줄" in text("discovery_manual") and "새 에피소드 안쪽 줄" in text("discovery_manual"), text("discovery_manual")
    assert (snap("discovery"), len(history("scheduled"))) == scheduled_before, "수동 실행이 정기 칸/이력을 건드렸다"
    assert len(history("manual")) == 1 and history("manual")[0]["status"] == "success"
    print("2) 수동 실행 → 수동 칸/[수동] 이력 OK")

    # Scenario 3: 수동 실행의 한 단계가 실패하면 [수동] 이력에 실패로 남고 잠금이 풀린다
    mode["step"] = "crash"
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await wait_finished("discovery_manual")
    assert snap("discovery_manual")["status"] == "error" and "태그 스캔 장애" in text("discovery_manual") and history("manual")[0]["status"] == "error"
    assert not dj.JOB.lock.locked(), "실패 뒤에 잠금이 풀려야 한다"
    print("3) 수동 단계 실패 → 실패 기록 + 잠금 해제 OK")

    # Scenario 4: 정기 실행 중에 수동 실행을 누르면 시작하지 않는다 — 409와 안내, 수동 칸/이력 변화 없음
    mode["step"] = "block"; gate.clear(); entered.clear()
    scheduled_run = asyncio.create_task(dj.run_discovery_job())
    await asyncio.wait_for(entered.wait(), 3)
    assert snap("discovery")["status"] == "running" and "카카오 작가 안쪽 줄" not in text("discovery"), "정기 실행이 돌면 정기 칸이 새로 시작해 지난 로그가 비워진다"
    manual_runs_before, manual_state_before = len(history("manual")), dict(snap("discovery_manual"))
    async with client() as c:
        res = await post_run(c)
    assert res.status_code == 409 and "정기" in res.json()["detail"] and "시작하지 않았습니다" in res.json()["detail"], (res.status_code, res.text)
    assert snap("discovery_manual") == manual_state_before and len(history("manual")) == manual_runs_before
    gate.set(); await scheduled_run
    assert not dj.JOB.lock.locked()
    print("4) 정기 실행 중 수동 실행 → 409 OK")

    # Scenario 5: 수동 실행 중에 다시 누르면 409, 정기 실행 시간이 오면 건너뛰고 [정기] 이력에 남긴다
    gate.clear(); entered.clear()
    scheduled_runs_before, scheduled_slot_before = len(history("scheduled")), dict(snap("discovery"))
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await asyncio.wait_for(entered.wait(), 3)
        assert snap("discovery_manual")["status"] == "running"
        res = await post_run(c)
        assert res.status_code == 409 and "이미" in res.json()["detail"] and "정기" not in res.json()["detail"], (res.status_code, res.text)
        await asyncio.wait_for(dj.run_discovery_job(), 3)       # 건너뛰지 않으면 잠금을 기다리며 멈춘다
        assert snap("discovery") == scheduled_slot_before, "건너뛴 정기 실행이 정기 칸을 시작하면 안 된다"
        skipped = history("scheduled")
        assert len(skipped) == scheduled_runs_before + 1 and "건너뜁니다" in "\n".join(skipped[0]["log"]) and "수동" in "\n".join(skipped[0]["log"]), skipped[0]
        gate.set(); await wait_finished("discovery_manual")
    assert snap("discovery_manual")["status"] == "success" and not dj.JOB.lock.locked()
    print("5) 수동 실행 중 정기 실행 → 건너뜀 + [정기] 이력 OK")

    # Scenario 6: 다 끝나면 정기/수동 모두 다시 정상 실행된다
    mode["step"] = "ok"
    await dj.run_discovery_job(); assert snap("discovery")["status"] == "success"
    async with client() as c:
        assert (await post_run(c)).status_code == 200; await wait_finished("discovery_manual")
    assert snap("discovery_manual")["status"] == "success"
    print("6) 잠금 해제 뒤 정상 OK")

    # Scenario 7: 단계 바깥에서 예상 못 한 예외(설정 읽기 실패 등)가 나도 상태가 "실행 중"에 멈추지 않는다 — 수동/정기 모두 실패로 끝나고 이력에 남으며 잠금이 풀린다
    real_get_settings = dj.get_settings
    def broken_settings(): raise RuntimeError("설정 읽기 장애")
    dj.get_settings = broken_settings
    try:
        async with client() as c:
            assert (await post_run(c)).status_code == 200
            await wait_finished("discovery_manual")
        assert snap("discovery_manual")["status"] == "error" and "설정 읽기 장애" in text("discovery_manual") and history("manual")[0]["status"] == "error", snap("discovery_manual")
        assert not dj.JOB.lock.locked()
        await dj.run_discovery_job()
        assert snap("discovery")["status"] == "error" and "설정 읽기 장애" in text("discovery") and history("scheduled")[0]["status"] == "error", snap("discovery")
        assert not dj.JOB.lock.locked()
    finally:
        dj.get_settings = real_get_settings
    print("7) 단계 바깥 예외 → 실패로 끝남 + 잠금 해제 OK")

asyncio.run(main())
print("ALL PASS")
