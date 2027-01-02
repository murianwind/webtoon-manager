"""다운로드의 정기 실행(스케줄)과 수동 실행(지금 실행 버튼)이 섞이지 않는다.
- 정기 실행: 상태 칸 "download", 통합 이력에 [정기]로 기록 / 수동 실행: 상태 칸 "download_manual", 통합 이력에 [수동]으로 기록(이름은 같은 "download")
- 작품 안쪽(네이버/카카오 다운로드)이 남기는 로그도 지금 도는 실행의 칸으로 간다
- 같은 플랫폼을 두 실행이 동시에 받지 않는다: 정기 실행 중에 수동 실행을 누르면 시작하지 않고(409 + 안내), 수동 실행 중에 정기 실행 시간이 오면 건너뛰고 그 사실을 [정기] 이력에 남긴다
  (서로 다른 플랫폼은 건너뛰지 않고 순서를 기다린다 — 예전 규칙 그대로)
- 어떻게 끝나든(성공/실패/예외) 플랫폼 점유가 풀린다
- 다운로드가 끝났다는 신호(리포트 발송 기준)는 정기/수동 칸 모두에서 간다"""
import asyncio

import httpx

from app import db, repository
from app.sites.naver import cookie_health, daily_plus
from app.core import job_status
from app.notify import report_dispatch
from app.download.kakao import waitfree_sync
db.get_connection()
import app.main as m
import app.scheduler.download_job as dj
from app.scheduler import waitfree_job
from app.scheduler.split_job import JobBusy

real_sleep = asyncio.sleep
async def no_sleep(seconds, *a, **k): await real_sleep(0)
asyncio.sleep = no_sleep                                               # 작품 사이 대기(delay_seconds)를 건너뛴다

snap = lambda name: job_status.snapshot()[name]
text = lambda name: "\n".join(snap(name)["log"])
history = lambda trigger: [e for e in repository.list_job_history(50, trigger_type=trigger) if e["job_name"] == "download"]
client = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test")

calls = {"naver": 0, "kakao": 0}
mode = {"naver": "ok"}
gate = entered = None
triggers = {"naver": [], "kakao": []}   # 다운로드 이력에 남길 구분(실행 방식)이 안쪽 함수까지 그대로 전해지는지
async def fake_naver(session, settings, title_id, adult_tracker, failures, trigger_type=None):
    calls["naver"] += 1; triggers["naver"].append(trigger_type)
    job_status.log_download("네이버 안쪽 줄")                           # 작품 안쪽에서 남기는 로그 — 지금 도는 실행의 칸으로 가야 한다
    if mode["naver"] == "block": entered.set(); await gate.wait()
    if mode["naver"] == "crash": raise RuntimeError("네이버 장애")
async def fake_kakao(settings, failures, *, skip_waiting, trigger_type=None, **k):
    calls["kakao"] += 1; triggers["kakao"].append(trigger_type)
    job_status.log_download("카카오 안쪽 줄")
async def fake_finalize(session, tracker): pass
dj._download_new_episodes_for_one, dj._download_kakao_subscriptions = fake_naver, fake_kakao
cookie_health.finalize_and_notify = fake_finalize
daily_plus.cached_ids = lambda: set()
repository.upsert_new("1", "첫째"); repository.set_status("1", repository.STATUS_ACTIVE)

async def post_run(c, target="naver"): return await c.post(f"/api/jobs/download/run?target={target}")
async def wait_finished(name, seconds=20):
    for _ in range(int(seconds / 0.05)):
        await real_sleep(0.05)
        if snap(name)["status"] != "running": return
    raise AssertionError(f"{name}이 {seconds}초 안에 끝나지 않았다")

async def main():
    global gate, entered
    gate, entered = asyncio.Event(), asyncio.Event()
    finished = []
    real_note = report_dispatch.note_download_finished
    report_dispatch.note_download_finished = lambda *a, **k: finished.append(1)

    # Scenario 1: 정기 실행 — "download" 칸과 [정기] 이력. 안쪽 로그도 정기 칸에 남고, 수동 칸은 그대로 비어 있다
    await dj.run_download_job("naver", scheduled=True)
    assert snap("download")["status"] == "success" and "네이버 안쪽 줄" in text("download"), text("download")
    assert snap("download_manual")["status"] == "idle" and snap("download_manual")["log"] == []
    assert len(history("scheduled")) == 1 and history("manual") == [] and history("scheduled")[0]["status"] == "success"
    assert triggers["naver"] == ["scheduled"], triggers      # 정기 실행이 남기는 다운로드 이력은 "정기"
    print("1) 정기 실행 → 정기 칸/[정기] 이력 OK")

    # Scenario 2: 수동 실행 — "download_manual" 칸과 [수동] 이력. 안쪽 로그도 수동 칸으로 가고, 정기 칸/정기 이력은 그대로
    scheduled_before = (snap("download"), len(history("scheduled")))
    async with client() as c:
        assert (await post_run(c)).json() == {"status": "started", "target": "naver"}
        await wait_finished("download_manual")
    assert snap("download_manual")["status"] == "success" and "네이버 안쪽 줄" in text("download_manual"), text("download_manual")
    assert (snap("download"), len(history("scheduled"))) == scheduled_before, "수동 실행이 정기 칸/이력을 건드렸다"
    assert len(history("manual")) == 1 and history("manual")[0]["status"] == "success"
    assert triggers["naver"] == ["scheduled", "manual"], triggers      # 수동 실행이 남기는 다운로드 이력은 "수동"
    assert not dj._download_claimed_platforms
    print("2) 수동 실행 → 수동 칸/[수동] 이력 OK")

    # Scenario 3: 정기 실행 중에 같은 플랫폼 수동 실행을 누르면 시작하지 않는다 — 409와 안내, 수동 칸/이력 변화 없음
    mode["naver"] = "block"; gate.clear(); entered.clear()
    scheduled_run = asyncio.create_task(dj.run_download_job("naver", scheduled=True))
    await asyncio.wait_for(entered.wait(), 3)
    assert snap("download")["status"] == "running"
    manual_runs_before, manual_state_before = len(history("manual")), dict(snap("download_manual"))
    async with client() as c:
        res = await post_run(c)
    assert res.status_code == 409 and "정기" in res.json()["detail"] and "시작하지 않았습니다" in res.json()["detail"], (res.status_code, res.text)
    assert snap("download_manual") == manual_state_before and len(history("manual")) == manual_runs_before
    gate.set(); await scheduled_run
    assert not dj._download_claimed_platforms
    print("3) 정기 실행 중 수동 실행 → 409 OK")

    # Scenario 4: 수동 실행 중에 다시 누르면 409(정기 안내가 아님), 정기 실행 시간이 오면 건너뛰고 [정기] 이력에 남긴다
    gate.clear(); entered.clear()
    scheduled_runs_before, scheduled_slot_before = len(history("scheduled")), dict(snap("download"))
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await asyncio.wait_for(entered.wait(), 3)
        assert snap("download_manual")["status"] == "running"
        res = await post_run(c)
        assert res.status_code == 409 and "이미" in res.json()["detail"] and "정기" not in res.json()["detail"], (res.status_code, res.text)
        await asyncio.wait_for(dj.run_download_job("naver", scheduled=True), 3)   # 건너뛰지 않으면 순서를 기다리며 멈춘다
        assert snap("download") == scheduled_slot_before, "건너뛴 정기 실행이 정기 칸을 시작하면 안 된다"
        skipped = history("scheduled")
        assert len(skipped) == scheduled_runs_before + 1 and "건너뜁니다" in "\n".join(skipped[0]["log"]) and "수동" in "\n".join(skipped[0]["log"]), skipped[0]
        gate.set(); await wait_finished("download_manual")
    assert snap("download_manual")["status"] == "success" and not dj._download_claimed_platforms
    print("4) 수동 실행 중 정기 실행 → 건너뜀 + [정기] 이력 OK")

    # Scenario 5: 수동 "둘 다" 실행이 정기 네이버 실행과 겹치면 네이버는 빼고 카카오만 — 정기 실행이 끝나기를 기다렸다가 수동 칸에서 돈다
    mode["naver"] = "block"; gate.clear(); entered.clear(); calls.update(naver=0, kakao=0)
    scheduled_run = asyncio.create_task(dj.run_download_job("naver", scheduled=True))
    await asyncio.wait_for(entered.wait(), 3)
    async with client() as c:
        assert (await post_run(c, "both")).status_code == 200            # 카카오는 비어 있으므로 시작은 된다
    await real_sleep(0.1)
    assert snap("download_manual")["status"] != "running" or calls["kakao"] == 0, "순서를 기다려야 한다"
    gate.set(); await scheduled_run; await wait_finished("download_manual")
    assert snap("download_manual")["status"] == "success" and "카카오 안쪽 줄" in text("download_manual") and "나머지만 실행" in text("download_manual"), text("download_manual")
    assert calls["naver"] == 1 and calls["kakao"] == 1, calls                 # 네이버는 정기 실행이 한 번만, 카카오는 수동이 한 번
    assert "카카오 안쪽 줄" not in text("download"), "수동 로그가 정기 칸으로 갔다"
    print("5) 일부 플랫폼 겹침 → 나머지만 수동 칸에서 실행 OK")

    # Scenario 6: 수동 실행의 작품 하나가 실패해도 잠금/점유가 풀리고 다시 실행된다. 단계 바깥 예외도 실패로 끝난다
    mode["naver"] = "ok"
    dj.get_settings, real_get_settings = (lambda: (_ for _ in ()).throw(RuntimeError("설정 읽기 장애"))), dj.get_settings
    try:
        async with client() as c:
            assert (await post_run(c)).status_code == 200
            await wait_finished("download_manual")
        assert snap("download_manual")["status"] == "error" and "설정 읽기 장애" in text("download_manual") and history("manual")[0]["status"] == "error", snap("download_manual")
        assert not dj._download_claimed_platforms and not dj._download_job_lock.locked()
        await dj.run_download_job("naver", scheduled=True)
        assert snap("download")["status"] == "error" and "설정 읽기 장애" in text("download") and history("scheduled")[0]["status"] == "error", snap("download")
        assert not dj._download_claimed_platforms and not dj._download_job_lock.locked()
    finally:
        dj.get_settings = real_get_settings
    async with client() as c:
        assert (await post_run(c)).status_code == 200; await wait_finished("download_manual")
    assert snap("download_manual")["status"] == "success"
    print("6) 단계 바깥 예외 → 실패로 끝남 + 점유 해제 + 다시 실행 OK")

    # Scenario 7: 다운로드가 끝났다는 신호 — 정기/수동 칸 모두 리포트 쪽으로 간다(수동 칸을 빼먹으면 수동으로 받은 이력이 리포트에 안 실린다)
    finished.clear()
    report_dispatch.on_job_finished("download"); report_dispatch.on_job_finished("download_manual")
    assert len(finished) == 2, finished
    report_dispatch.note_download_finished = real_note
    print("7) 다운로드 종료 신호 OK")

    # Scenario 8: 직접 부르는 수동 시작 함수는 겹치면 JobBusy를 낸다(점유를 잡지 않는다)
    mode["naver"] = "block"; gate.clear(); entered.clear()
    task = await dj.start_download_manual("naver"); await asyncio.wait_for(entered.wait(), 3)
    try:
        await dj.start_download_manual("naver"); raise AssertionError("JobBusy가 나야 한다")
    except JobBusy as busy:
        assert busy.scheduled is False
    gate.set(); await task
    assert not dj._download_claimed_platforms
    print("8) start_download_manual 겹침 → JobBusy OK")

    # Scenario 9: 기다무 충전 시각 다운로드(정기 쪽, 카카오)가 도는 동안에도 카카오는 점유된 것으로 본다 — 수동 카카오는 409(정기 안내),
    # 수동 "둘 다"는 네이버만 실행. 정기 카카오 다운로드는 건너뛰지 않고 순서를 기다린다(예전 규칙 그대로)
    wf_gate, wf_entered = asyncio.Event(), asyncio.Event()
    async def wf_kakao(settings, failures, only=None, now=None):
        wf_entered.set(); await wf_gate.wait(); return []
    real_wf = (waitfree_job._download_kakao_subscriptions, waitfree_sync.is_enabled, waitfree_sync.due_webtoons)
    waitfree_job._download_kakao_subscriptions, waitfree_sync.is_enabled, waitfree_sync.due_webtoons = wf_kakao, (lambda: True), (lambda now: [{"title_id": 9, "title": "기다무작품"}])
    mode["naver"] = "ok"; calls.update(naver=0, kakao=0)
    try:
        wf_run = asyncio.create_task(waitfree_job.run_waitfree_due_job()); await asyncio.wait_for(wf_entered.wait(), 3)
        manual_state_before = dict(snap("download_manual"))
        async with client() as c:
            res = await post_run(c, "kakao")
            assert res.status_code == 409 and "정기" in res.json()["detail"], (res.status_code, res.text)
            assert snap("download_manual") == manual_state_before
            assert (await post_run(c, "both")).status_code == 200            # 네이버만 — 순서 줄은 기다무 실행이 끝나야 비므로 아직 시작 전이다
        await real_sleep(0.1); assert snap("download_manual")["status"] == "running" and "기다리는 중" in text("download_manual") and calls == {"naver": 0, "kakao": 0}, "순서를 기다려야 한다"
        scheduled_kakao = asyncio.create_task(dj.run_download_job("kakao", scheduled=True))
        await real_sleep(0.1); assert not scheduled_kakao.done(), "정기 카카오 다운로드는 건너뛰지 않고 순서를 기다린다"
        skipped_before = len([e for e in history("scheduled") if "건너뜁니다" in "\n".join(e["log"])])
        wf_gate.set(); await wf_run; await asyncio.wait_for(scheduled_kakao, 3)
        for _ in range(100):
            if snap("download_manual")["started_at"] != manual_state_before["started_at"] and snap("download_manual")["status"] != "running": break
            await real_sleep(0.05)
        assert calls["naver"] == 1 and "나머지만 실행" in text("download_manual"), (calls, text("download_manual"))
        assert calls["kakao"] == 1 and len([e for e in history("scheduled") if "건너뜁니다" in "\n".join(e["log"])]) == skipped_before
        assert not dj._download_job_lock.locked()
    finally:
        waitfree_job._download_kakao_subscriptions, waitfree_sync.is_enabled, waitfree_sync.due_webtoons = real_wf
    print("9) 기다무 충전 시각 다운로드 중 → 수동 카카오 409 / 정기는 대기 OK")

    # Scenario 10: 다른 플랫폼의 실행이 순서 줄을 잡고 있어서 수동 실행이 기다리는 동안에도 수동 칸은 "실행 중"(기다리는 중 안내)으로 보인다 — 지난 결과/로그가 그대로 남아 있으면 안 된다
    mode["naver"] = "block"; gate.clear(); entered.clear(); calls.update(naver=0, kakao=0)
    scheduled_run = asyncio.create_task(dj.run_download_job("naver", scheduled=True)); await asyncio.wait_for(entered.wait(), 3)
    stale = dict(snap("download_manual")); assert stale["status"] == "success" and stale["log"], "지난 수동 결과가 남아 있는 상태에서 시작"
    async with client() as c:
        assert (await post_run(c, "kakao")).status_code == 200
    waiting = snap("download_manual")
    assert waiting["status"] == "running" and "기다리는 중" in text("download_manual") and "카카오 안쪽 줄" not in text("download_manual"), waiting
    assert waiting["log"] != stale["log"] and waiting["started_at"] != stale["started_at"], "지난 로그를 비우고 새로 시작해야 한다"
    gate.set(); await scheduled_run; await wait_finished("download_manual")
    assert snap("download_manual")["status"] == "success" and "카카오 안쪽 줄" in text("download_manual") and "기다리는 중" not in text("download_manual"), text("download_manual")
    assert not dj._download_claimed_platforms
    print("10) 기다리는 수동 실행 → 수동 칸에 실행 중/대기 안내 OK")

    # Scenario 11: 수동 다운로드는 한 번에 하나만 — 수동 칸이 하나라서 다른 플랫폼이어도 수동 실행 중에는 새 수동 실행을 받지 않는다(받으면 돌고 있는 실행의 상태/시작 시각/로그가 덮어써진다)
    mode["naver"] = "block"; gate.clear(); entered.clear(); calls.update(naver=0, kakao=0)
    async with client() as c:
        assert (await post_run(c, "naver")).status_code == 200; await asyncio.wait_for(entered.wait(), 3)
        running = dict(snap("download_manual")); assert running["status"] == "running"
        for target in ("kakao", "both"):
            res = await post_run(c, target)
            assert res.status_code == 409 and "이미" in res.json()["detail"] and "정기" not in res.json()["detail"], (target, res.status_code, res.text)
        assert snap("download_manual") == running, "돌고 있는 수동 실행의 상태가 덮어써졌다"
        assert list(dj._download_claimed_platforms) == ["naver"], dj._download_claimed_platforms
        gate.set(); await wait_finished("download_manual")
    assert snap("download_manual")["status"] == "success" and calls["kakao"] == 0 and not dj._download_claimed_platforms
    print("11) 수동 실행 중 다른 플랫폼 수동 실행 → 409, 상태 보존 OK")

    # Scenario 12: 카카오를 이미 받기로 접수된(순서를 기다리는) 실행이 있으면 기다무 충전 시각 확인은 이번 틱을 건너뛴다 — 잠금이 아직 비어 있어도(접수와 잠금 획득 사이) 새치기하지 않는다
    ticks = []
    async def wf_count(settings, failures, only=None, now=None): ticks.append(1); return []
    waitfree_job._download_kakao_subscriptions, waitfree_sync.is_enabled, waitfree_sync.due_webtoons = wf_count, (lambda: True), (lambda now: [{"title_id": 9, "title": "기다무작품"}])
    try:
        dj._download_claimed_platforms["kakao"] = dj.MANUAL_SLOT
        assert not dj._download_job_lock.locked()
        await waitfree_job.run_waitfree_due_job(); assert ticks == [], "접수된 카카오 실행이 있으면 건너뛴다(1분 뒤 다시 확인)"
        dj._download_claimed_platforms.clear()
        await waitfree_job.run_waitfree_due_job(); assert ticks == [1], "점유가 없으면 돈다"
    finally:
        dj._download_claimed_platforms.clear()
        waitfree_job._download_kakao_subscriptions, waitfree_sync.is_enabled, waitfree_sync.due_webtoons = real_wf
    print("12) 접수된 카카오 실행이 있으면 기다무 틱은 건너뜀 OK")

asyncio.run(main())
print("ALL PASS")
