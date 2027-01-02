"""기다무 충전 시각 작업에서 이미지 받기가 실패하면(result.failed) 실패로 보고 점점 늘어나는 간격으로 다시 시도하고, 같은 실패 이력을 매번 쌓지 않는다(#55).
예전에는 result.error만 실패로 봐서, 실패한 회차에서 멈춰 충전 시각이 그대로인 작품을 10분마다 계속 다시 받았고 그때마다 실패 이력이 쌓였다."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, repository
from app.core import job_status
from app.download.kakao import engine as kp, waitfree_sync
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
    return kp.RunResult([1], [], k.pop("failed", None), kp.DownloadPlan(mode="compare"), title="실패작", **k)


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
# Scenario 5: Given 받기는 실패했지만 그 실행이 충전 시각을 지운 작품(기다무로 열 잠긴 회차가 없음) When 실패 처리를 하면 Then 다시 채우지 않는다(예정 목록·정기 다운로드에 다시 나타나지 않게) — #68 리뷰
repository.upsert_new_kakao_webtoon(603, "기다무 끝난 작품", status=repository.STATUS_ACTIVE)
waitfree_sync.remember(603, (NOW - timedelta(hours=1)).isoformat())


async def forget_and_fail(settings, failures, *, only=None, now=None, **k):
    for w in only:
        waitfree_sync.forget(w["title_id"])
    return [(w, result(failed=3)) for w in only]
waitfree_job._download_kakao_subscriptions = forget_and_fail
asyncio.run(waitfree_job.run_waitfree_due_job(now=NOW))
assert repository.get_kakao_webtoon(603)["waitfree_next_at"] is None, repository.get_kakao_webtoon(603)["waitfree_next_at"]
waitfree_job._download_kakao_subscriptions = fake_subscriptions
print("5) 지운 충전 시각은 실패해도 다시 채우지 않음 OK")

# Scenario 6: Given 연달아 3번 실패한 작품 When 정기(또는 기다무 외) 실행으로 받기에 성공한 뒤 다시 실패하면 Then 30분 뒤로 미룬다(횟수가 초기화됨) — #68 리뷰
outcome[601] = result()
tick(NOW)
outcome[601] = result(failed=7)
for _ in range(3):
    tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=120)
kakao_download._record_kakao_batch(repository.get_kakao_webtoon(601), result(), [])  # 정기 다운로드의 성공 배치
tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=30), due_ts(601) - NOW
print("6) 정기 실행 성공으로 연속 실패 횟수 초기화 OK")

# Scenario 7: 수동 다운로드로 받기에 성공해도 횟수가 초기화된다
from contextlib import asynccontextmanager
from app.download import download_roots
from app.sites.kakao import kakao_page_auth
from app.api import kakao_download as kakao_download_api
for _ in range(2):
    tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=120)


@asynccontextmanager
async def fake_session():
    yield object()


class FakeClient:
    async def check_login(self):
        return True


async def fake_selected(client, *, series_id, numbers, **k):
    from app.download.kakao.engine.models import SelectedResult
    return SelectedResult(downloaded=list(numbers), downloaded_items=[(n, "") for n in numbers], title="실패작")


async def no_notify(*a, **k):
    return None
kp.new_session = fake_session
kp.client_from_saved_cookies = lambda session, timeout: FakeClient()
kp.download_selected = fake_selected
kp.persist_refreshed_cookies = lambda client: None
kakao_page_auth.load_cookies = lambda **k: {"a": "b"}
kakao_page_auth.cookie_status = lambda cookies: {"days_left": 30}
kakao_page_auth.notify_if_needed = no_notify
download_roots.kakao_root = lambda settings: "/tmp"
asyncio.run(kakao_download_api._run_kakao_manual_download(601, [9]))
tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=30), due_ts(601) - NOW
print("7) 수동 다운로드 성공으로 연속 실패 횟수 초기화 OK")
# Scenario 8: Given 연달아 실패한 작품 When 수동 실행에서 고른 회차가 모두 잠겨 하나도 받지 않으면 Then 횟수는 그대로다(받기에 성공한 것이 아니다) — #68 리뷰
for _ in range(2):  # 시나리오 7 뒤 첫 실패(30분)에 이어 2번 더 → 120분
    tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=120)


async def all_locked(client, *, series_id, numbers, **k):
    from app.download.kakao.engine.models import SelectedResult
    return SelectedResult(skipped_locked=list(numbers), title="실패작")
kp.download_selected = all_locked
asyncio.run(kakao_download_api._run_kakao_manual_download(601, [9]))
tick(NOW)
assert due_ts(601) - NOW == timedelta(minutes=240), due_ts(601) - NOW
print("8) 하나도 받지 않은 수동 실행은 횟수를 지우지 않음 OK")
print("ALL OK")
