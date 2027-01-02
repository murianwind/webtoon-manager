"""다운로드 리포트의 정기 발송(1분 확인이 묶음을 확정해 보내는 발송)과 수동 발송(리포트 발송 버튼 = 테스트 발송)이 섞이지 않는다.
- 정기 발송: 상태 칸 "report", 통합 이력에 [정기]로 기록 / 수동 발송: 상태 칸 "report_manual", 통합 이력에 [수동]으로 기록(이름은 같은 "report") — 서로의 칸과 로그를 건드리지 않는다
- 새 에피소드 수집 중 남기는 로그(성인 작품 확인 실패 등)도 지금 도는 발송의 칸으로 간다
- 둘은 같은 잠금을 쓴다: 정기 발송 중에 버튼을 누르면 시작하지 않고(409 + 안내), 수동 발송 중에는 1분 확인이 기다린다(건너뛰는 것이 아니라 미루는 것이라 이력에 남기지 않는다)
- 수동 발송이 어떻게 끝나든(성공/실패/예외) 잠금은 풀린다"""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from app import db, repository, scheduler
from app.notify import discord_notify
from app.core import job_status
db.get_connection()
import app.main as m
from app.scheduler import report_job as rj, report_tick
from app.notify import list_alert
list_alert.should_attach = lambda now: True          # 정기 발송에도 새 에피소드 수집이 돌게(언제 얹히는지는 test_list_alert*.py가 본다)

snap = lambda name: job_status.snapshot()[name]
text = lambda name: "\n".join(snap(name)["log"])
history = lambda trigger: [e for e in repository.list_job_history(50, trigger_type=trigger) if e["job_name"] == "report"]
client = lambda: httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test")

mode = {"send": "ok"}
gate = entered = None
sent = []
async def fake_send(session, message):
    if mode["send"] == "block": entered.set(); await gate.wait()
    if mode["send"] == "fail": raise RuntimeError("웹훅 전송 실패")
    sent.append(message)
discord_notify.send_webhook_notification = fake_send
async def no_titles(session, settings, **k): return []
async def episodes(session, settings, job="report"):           # 수집 중 남기는 로그 — 지금 도는 발송의 칸으로 가야 한다
    job_status.log_line(job, "성인 작품 확인 못 함 줄"); return [("11", "새에피작", 5)]
async def kakao_episodes(session, settings, job="report"): return []
rs = scheduler.report_sections
rs.collect_naver_new_titles = rs.collect_kakao_new_titles = no_titles
rs.collect_unregistered_new_episodes, rs.collect_kakao_new_episodes = episodes, kakao_episodes

async def post_run(c): return await c.post("/api/jobs/report/run")
async def wait_finished(name, seconds=20):
    for _ in range(int(seconds / 0.05)):
        await asyncio.sleep(0.05)
        if snap(name)["status"] != "running": return
    raise AssertionError(f"{name}이 {seconds}초 안에 끝나지 않았다")
async def batch():
    """정기 발송 한 번 — 1분 확인이 하는 대로 잠금을 잡고 묶음을 보낸다(받은 이력 1건을 넣어 둔다)."""
    repository.add_episode_history("90000", "받은작품", 1, "1화", "success", platform="naver")
    async with rj.JOB.lock:
        return await rj.send_batch_report(datetime.now(timezone.utc).isoformat())

async def main():
    global gate, entered
    gate, entered = asyncio.Event(), asyncio.Event()
    repository.set_setting(rj._SETTING_KEY_REPORT_LAST_SENT_AT, (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat())

    # Scenario 1: 정기 발송 — "report" 칸과 [정기] 이력. 수집 중 로그도 정기 칸에 남고, 수동 칸은 그대로 비어 있다
    assert await batch() is True and len(sent) == 1
    assert snap("report")["status"] == "success" and "성인 작품 확인 못 함 줄" in text("report") and "리포트 발송 완료" in text("report")
    assert snap("report_manual")["status"] == "idle" and snap("report_manual")["log"] == []
    assert len(history("scheduled")) == 1 and history("manual") == [] and history("scheduled")[0]["status"] == "success"
    print("1) 정기 발송 → 정기 칸/[정기] 이력 OK")

    # Scenario 2: 수동 발송(버튼) — "report_manual" 칸과 [수동] 이력. 수집 중 로그도 수동 칸으로 가고, 정기 칸/정기 이력은 그대로
    scheduled_before = (snap("report"), len(history("scheduled")))
    async with client() as c:
        assert (await post_run(c)).json() == {"status": "started"}
        await wait_finished("report_manual")
    assert snap("report_manual")["status"] == "success" and "성인 작품 확인 못 함 줄" in text("report_manual") and "리포트 발송 완료" in text("report_manual"), text("report_manual")
    assert (snap("report"), len(history("scheduled"))) == scheduled_before, "수동 발송이 정기 칸/이력을 건드렸다"
    assert len(history("manual")) == 1 and history("manual")[0]["status"] == "success"
    print("2) 수동 발송 → 수동 칸/[수동] 이력 OK")

    # Scenario 3: 수동 발송이 전송 실패/예외로 끝나면 [수동] 이력에 실패로 남고 잠금이 풀린다
    mode["send"] = "fail"
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await wait_finished("report_manual")
    assert snap("report_manual")["status"] == "error" and "웹훅 전송 실패" in text("report_manual") and history("manual")[0]["status"] == "error"
    assert not rj.JOB.lock.locked()
    print("3) 수동 전송 실패 → 실패 기록 + 잠금 해제 OK")

    # Scenario 4: 정기 발송 중에 버튼을 누르면 시작하지 않는다 — 409와 안내, 수동 칸/이력 변화 없음
    mode["send"] = "block"; gate.clear(); entered.clear()
    manual_runs_before, manual_state_before = len(history("manual")), dict(snap("report_manual"))
    scheduled_run = asyncio.create_task(batch())
    await asyncio.wait_for(entered.wait(), 3)
    assert snap("report")["status"] == "running"
    async with client() as c:
        res = await post_run(c)
    assert res.status_code == 409 and "정기" in res.json()["detail"] and "시작하지 않았습니다" in res.json()["detail"], (res.status_code, res.text)
    assert snap("report_manual") == manual_state_before and len(history("manual")) == manual_runs_before
    gate.set(); await scheduled_run
    assert not rj.JOB.lock.locked()
    print("4) 정기 발송 중 버튼 → 409 OK")

    # Scenario 5: 수동 발송 중에 다시 누르면 409, 1분 확인은 기다린다(아무것도 하지 않고 돌아간다 — 이력에 건너뜀을 남기지 않는다)
    gate.clear(); entered.clear()
    scheduled_runs_before = len(history("scheduled"))
    async with client() as c:
        assert (await post_run(c)).status_code == 200
        await asyncio.wait_for(entered.wait(), 3)
        assert snap("report_manual")["status"] == "running"
        res = await post_run(c)
        assert res.status_code == 409 and "이미" in res.json()["detail"] and "정기" not in res.json()["detail"], (res.status_code, res.text)
        await asyncio.wait_for(report_tick.run_report_tick(datetime.now(timezone.utc)), 3)   # 잠금이 잡혀 있으면 바로 돌아간다
        assert len(history("scheduled")) == scheduled_runs_before, "미룬 확인은 이력에 남기지 않는다"
        gate.set(); await wait_finished("report_manual")
    assert snap("report_manual")["status"] == "success" and not rj.JOB.lock.locked()
    print("5) 수동 발송 중 → 재클릭 409, 1분 확인은 미룸 OK")

    # Scenario 6: 다 끝나면 정기/수동 모두 다시 정상 실행된다
    mode["send"] = "ok"
    assert await batch() is True and snap("report")["status"] == "success"
    async with client() as c:
        assert (await post_run(c)).status_code == 200; await wait_finished("report_manual")
    assert snap("report_manual")["status"] == "success"
    print("6) 잠금 해제 뒤 정상 OK")

asyncio.run(main())
print("ALL PASS")
