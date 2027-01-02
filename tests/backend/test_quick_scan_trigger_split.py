"""빠른 상태 스캔의 정기 실행(매일 새벽)과 수동 실행(버튼·전체목록 새로고침)이 섞이지 않는다.
- 정기 실행: 상태 칸 "quick_scan", 통합 이력에 [정기]로 기록 / 수동 실행: 상태 칸 "quick_scan_manual", 통합 이력에 [수동]으로 기록(이름은 같은 "quick_scan") — 서로의 칸과 로그를 건드리지 않는다
- 둘은 같은 잠금을 쓴다: 정기 실행 중에 수동 실행을 누르면 시작하지 않고(409 + 안내), 수동 실행 중에 정기 실행 시간이 오면 건너뛰고 그 사실을 [정기] 이력에 남긴다
- 수동 실행이 어떻게 끝나든(성공/실패/예외) 잠금은 풀린다"""
import asyncio

import httpx

from app import db, repository
from app.core import job_status
from app.catalog import quick_scan
db.get_connection()
import app.main as m
from app.scheduler import quick_scan_job as qj
from app.catalog.quick_scan import ScanStats, Target

snap = lambda name: job_status.snapshot()[name]
text = lambda name: "\n".join(snap(name)["log"])
history = lambda trigger: [e for e in repository.list_job_history(50, trigger_type=trigger) if e["job_name"] == "quick_scan"]
client = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test")

mode = {"scan": "ok"}
gate, entered = None, None
calls = {}
def fake_collect(*, today, max_age_hours, scope=None, now=None):
    calls["max_age"] = max_age_hours
    return [Target("naver", "n1", "가", "etc")], 0
async def fake_scan(targets, settings, progress=None):
    if mode["scan"] == "block": entered.set(); await gate.wait()
    if mode["scan"] == "crash": raise RuntimeError("스캔 장애")
    if progress: progress("스캔 진행 1/1개")
    return ScanStats(scanned=1, failed=1 if mode["scan"] == "fail" else 0, resolved_days=0, newly_finished=0)
quick_scan.collect_targets, quick_scan.scan = fake_collect, fake_scan
quick_scan.today_key = lambda now=None: "tue"

async def post_run(c, scope=None):
    return await c.post("/api/jobs/quick-scan/run", json={"scope": scope} if scope is not None else None)
async def wait_finished(name, seconds=20):
    for _ in range(int(seconds / 0.05)):
        await asyncio.sleep(0.05)
        if snap(name)["status"] != "running": return
    raise AssertionError(f"{name}이 {seconds}초 안에 끝나지 않았다")

async def main():
    global gate, entered
    gate, entered = asyncio.Event(), asyncio.Event()

    # Scenario 1: 정기 실행(매일 새벽) — "quick_scan" 칸과 [정기] 이력, 12시간 기준. 수동 칸은 그대로 비어 있다
    await qj.run_quick_scan_nightly()
    assert snap("quick_scan")["status"] == "success" and "스캔 진행 1/1개" in text("quick_scan") and calls["max_age"] == qj.NIGHTLY_MAX_AGE_HOURS
    assert snap("quick_scan_manual")["status"] == "idle" and snap("quick_scan_manual")["log"] == []
    assert len(history("scheduled")) == 1 and history("manual") == [] and history("scheduled")[0]["status"] == "success"
    print("1) 정기 실행 → 정기 칸/[정기] 이력 OK")

    # Scenario 2: 수동 실행 — "quick_scan_manual" 칸과 [수동] 이력, 1시간 기준. 정기 칸/정기 이력은 그대로
    scheduled_before = (snap("quick_scan"), len(history("scheduled")))
    async with client() as c:
        assert (await post_run(c)).json() == {"status": "started"}
        await wait_finished("quick_scan_manual")
    assert snap("quick_scan_manual")["status"] == "success" and "스캔 진행 1/1개" in text("quick_scan_manual") and calls["max_age"] == qj.MANUAL_MAX_AGE_HOURS
    assert (snap("quick_scan"), len(history("scheduled"))) == scheduled_before, "수동 실행이 정기 칸/이력을 건드렸다"
    assert len(history("manual")) == 1 and history("manual")[0]["status"] == "success"
    print("2) 수동 실행 → 수동 칸/[수동] 이력 OK")

    # Scenario 3: 수동 실행이 실패/예외로 끝나면 [수동] 이력에 실패로 남고 잠금이 풀린다
    for kind in ("crash",):
        mode["scan"] = kind
        async with client() as c:
            assert (await post_run(c)).status_code == 200
            await wait_finished("quick_scan_manual")
        assert snap("quick_scan_manual")["status"] == "error" and "오류: 스캔 장애" in text("quick_scan_manual") and history("manual")[0]["status"] == "error", kind
        assert not qj.JOB.lock.locked(), f"{kind} 뒤에 잠금이 풀려야 한다"
    print("3) 수동 예외 → 실패 기록 + 잠금 해제 OK")

    # Scenario 4: 정기 실행 중에 수동 실행을 누르면 시작하지 않는다 — 409와 안내, 수동 칸/이력 변화 없음. 범위를 정한 새로고침도 같다
    mode["scan"] = "block"; gate.clear(); entered.clear()
    nightly = asyncio.create_task(qj.run_quick_scan_nightly())
    await asyncio.wait_for(entered.wait(), 3)
    assert snap("quick_scan")["status"] == "running" and "스캔 진행 1/1개" not in text("quick_scan"), "정기 실행이 돌면 정기 칸이 새로 시작해 지난 로그가 비워진다"
    manual_runs_before, manual_state_before = len(history("manual")), dict(snap("quick_scan_manual"))
    async with client() as c:
        for scope in (None, ["etc", "tue"]):
            res = await post_run(c, scope)
            assert res.status_code == 409 and "정기" in res.json()["detail"] and "시작하지 않았습니다" in res.json()["detail"], (res.status_code, res.text)
    assert snap("quick_scan_manual") == manual_state_before and len(history("manual")) == manual_runs_before
    gate.set(); await nightly
    assert not qj.JOB.lock.locked()
    print("4) 정기 실행 중 수동 실행 → 409 OK")

    # Scenario 5: 수동 실행 중에 다시 누르거나 정기 실행 시간이 오면 — 다시 누르기는 409, 정기는 건너뛰고 [정기] 이력에 남긴다
    gate.clear(); entered.clear()
    scheduled_runs_before, scheduled_slot_before = len(history("scheduled")), dict(snap("quick_scan"))
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await asyncio.wait_for(entered.wait(), 3)
        assert snap("quick_scan_manual")["status"] == "running"
        res = await post_run(c)
        assert res.status_code == 409 and "이미" in res.json()["detail"] and "정기" not in res.json()["detail"], (res.status_code, res.text)
        await asyncio.wait_for(qj.run_quick_scan_nightly(), 3)   # 건너뛰지 않으면 잠금을 기다리며 멈춘다
        assert snap("quick_scan") == scheduled_slot_before, "건너뛴 정기 실행이 정기 칸을 시작하면 안 된다"
        skipped = history("scheduled")
        assert len(skipped) == scheduled_runs_before + 1 and "건너뜁니다" in "\n".join(skipped[0]["log"]) and "수동" in "\n".join(skipped[0]["log"]), skipped[0]
        gate.set(); await wait_finished("quick_scan_manual")
    assert snap("quick_scan_manual")["status"] == "success" and not qj.JOB.lock.locked()
    print("5) 수동 실행 중 정기 실행 → 건너뜀 + [정기] 이력 OK")

    # Scenario 6: 다 끝나면 정기/수동 모두 다시 정상 실행된다
    mode["scan"] = "ok"
    await qj.run_quick_scan_nightly(); assert snap("quick_scan")["status"] == "success"
    async with client() as c:
        assert (await post_run(c)).status_code == 200; await wait_finished("quick_scan_manual")
    assert snap("quick_scan_manual")["status"] == "success"
    print("6) 잠금 해제 뒤 정상 OK")

asyncio.run(main())
print("ALL PASS")
