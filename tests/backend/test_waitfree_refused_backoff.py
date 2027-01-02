"""서버가 충전 완료라고 해 놓고 기다무 사용을 거절하면(open_refused), 또는 받은 회차 없이 충전 시각이 그대로면 실패로 세어 간격을 늘린다(#103)."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, repository
from app.core import job_status
from app.download.kakao import engine as kp, waitfree_sync
from app.scheduler import waitfree_job
db.get_connection()

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc)
repository.upsert_new_kakao_webtoon(701, "거절작", status=repository.STATUS_ACTIVE)
waitfree_sync.set_enabled(True)
due_ts = lambda: datetime.fromisoformat(repository.get_kakao_webtoon(701)["waitfree_next_at"])
outcome = {}


async def fake_subscriptions(settings, failures, *, only=None, now=None, **k):
    if outcome.get("charged_at"):
        waitfree_sync.remember(701, outcome["charged_at"])
    return [(w, kp.RunResult(outcome.get("downloaded", []), [], None, kp.DownloadPlan(mode="compare"), title="거절작", open_refused=outcome.get("refused", []))) for w in only]
waitfree_job._download_kakao_subscriptions = fake_subscriptions


def tick():
    waitfree_sync.remember(701, (NOW - timedelta(hours=1)).isoformat())
    asyncio.run(waitfree_job.run_waitfree_due_job(now=NOW))
    return due_ts() - NOW


def gaps(**case):
    outcome.clear(); outcome.update(case)
    waitfree_sync.clear_failures(701)
    return [tick() for _ in range(3)]


GROWING = [timedelta(minutes=n) for n in (30, 60, 120)]
# Scenario 1: 사용 요청이 거절됨
assert gaps(refused=[(3, "")]) == GROWING
assert job_status.snapshot()["download"]["status"] == "error"
# Scenario 2: 받은 회차 없이 충전 시각 그대로(이용권 조회 실패, RT05가 아닌 응답 등)
assert gaps() == GROWING
# Scenario 3: 받았는데 충전 시각이 그대로면 지금처럼 10분 뒤
assert gaps(downloaded=[3]) == [timedelta(minutes=waitfree_sync.RETRY_MINUTES)] * 3
# Scenario 4: 거절이 있어도 서버가 알려 준 다음 충전 시각이 미래면 그 시각을 덮어쓰지 않는다
later = NOW + timedelta(days=1)
assert gaps(refused=[(4, "")], downloaded=[3], charged_at=later.isoformat()) == [timedelta(days=1)] * 3
print("ALL OK")
