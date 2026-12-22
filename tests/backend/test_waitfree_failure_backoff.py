"""기다무 충전 시각 작업에서 이미지 받기가 실패하면(result.failed) 실패로 보고 점점 늘어나는 간격으로 다시 시도하고, 같은 실패 이력을 매번 쌓지 않는다(#55).
예전에는 result.error만 실패로 봐서, 실패한 회차에서 멈춰 충전 시각이 그대로인 작품을 10분마다 계속 다시 받았고 그때마다 실패 이력이 쌓였다."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, job_status, kakao_page_download as kp, repository, waitfree_sync
from app.scheduler import kakao_download, waitfree_job
db.get_connection()

UTC = timezone.utc
NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
repository.upsert_new_kakao_webtoon(601, "실패작", status=repository.STATUS_ACTIVE)
repository.upsert_new_kakao_webtoon(602, "정상작", status=repository.STATUS_ACTIVE)
waitfree_sync.set_enabled(True)
due_ts = lambda sid: datetime.fromisoformat(repository.get_kakao_webtoon(sid)["waitfree_next_at"])
outcome = {}


async def fake_subscriptions(settings, failures, *, only=None, now=None, **k):
    return [(w, outcome[w["title_id"]]) for w in only]
waitfree_job._download_kakao_subscriptions = fake_subscriptions


def result(**k):
    return kp.RunResult([], [], k.pop("failed", None), kp.DownloadPlan(mode="compare"), title="실패작", **k)


def tick(at: datetime):
    for sid in (601, 602):
        waitfree_sync.remember(sid, (at - timedelta(hours=1)).isoformat())
    asyncio.run(waitfree_job.run_waitfree_due_job(now=at))


# Scenario 1: Given 받기가 실패한 작품(result.failed) When 연달아 실패하면 Then 30분 → 60분 → 120분처럼 간격이 늘고, 실행 결과는 실패다
outcome.update({601: result(failed=7), 602: result()})
gaps = []
for _ in range(4):
    tick(NOW)
    gaps.append(due_ts(601) - NOW)
assert gaps == [timedelta(minutes=m) for m in (30, 60, 120, 240)], gaps
assert job_status.snapshot()["download"]["status"] == "error"
print("1) 실패하면 점점 늘어나는 간격 OK")

# Scenario 2: 간격은 상한(12시간)을 넘지 않는다
for _ in range(6):
    tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=waitfree_sync.MAX_ERROR_MINUTES) == timedelta(hours=12)
print("2) 상한 OK")

# Scenario 3: Given 한 번 성공하면 When 다시 실패하면 Then 간격이 처음(30분)부터 다시 시작한다
outcome[601] = result()
tick(NOW)
outcome[601] = result(failed=7)
tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=30)
print("3) 성공하면 간격 초기화 OK")

# Scenario 4: 정기 실행에서 같은 회차가 같은 이유로 계속 실패하면 실패 이력은 한 줄만 남는다(수동 실행은 누를 때마다 남긴다)
with db.write_transaction() as cx:
    cx.execute("DELETE FROM episode_history")
webtoon = repository.get_kakao_webtoon(601)
for _ in range(3):
    kakao_download._record_kakao_batch(webtoon, result(failed=7), [])
rows = [r for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == "601"]
assert [(r["episode_no"], r["status"]) for r in rows] == [(7, "failed")], rows
kakao_download._record_kakao_batch(webtoon, result(failed=8), [])                                          # 다른 회차는 새로 남는다
kakao_download._record_kakao_batch(webtoon, result(failed=7), [], repository.JOB_TRIGGER_MANUAL)           # 수동은 남긴다
rows = [r for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == "601"]
assert sorted(r["episode_no"] for r in rows) == [7, 7, 8], rows
print("4) 같은 실패 이력 중복 없음 OK")
print("ALL OK")
