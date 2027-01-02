"""기다무 작업의 실제 경로(_download_kakao_subscriptions → _record_kakao_batch)를 지나도 거절·받은 회차 없음의 연속 실패 간격이 늘어난다(#103, PR #107 리뷰).
_record_kakao_batch가 error/failed만 보고 연속 실패 횟수를 지우면 간격이 30분에서 늘지 않는다. 카카오 서버와 run_download만 가짜다."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, repository
from app.core import job_status
from app.download.kakao import engine as kp, waitfree_sync
from app.scheduler import kakao_download, waitfree_job
db.get_connection()

NOW = datetime(2026, 10, 13, 12, 0, tzinfo=timezone.utc)
repository.upsert_new_kakao_webtoon(801, "거절작", status=repository.STATUS_ACTIVE)
waitfree_sync.set_enabled(True)


class LoginClient:
    cookies, cookies_changed = {}, False
    async def check_login(self): return True


outcome = {}


async def fake_run_download(client, **k):
    return kp.RunResult(outcome.get("downloaded", []), [], None, kp.DownloadPlan(mode="compare"), title="거절작", open_refused=outcome.get("refused", []))


async def noop(*a, **k): return None
kp.client_from_saved_cookies = lambda session, timeout: LoginClient()
kp.persist_refreshed_cookies = lambda client: None
kp.run_download = fake_run_download
kakao_download.kakao_page_auth.cookie_status = lambda c: {"days_left": 30}
kakao_download.kakao_page_auth.load_cookies = lambda **k: {}
kakao_download.kakao_page_auth.notify_if_needed = noop


def gaps(**case):
    outcome.clear(); outcome.update(case)
    waitfree_sync.clear_failures(801)
    result = []
    for _ in range(3):
        waitfree_sync.remember(801, (NOW - timedelta(hours=1)).isoformat())
        asyncio.run(waitfree_job.run_waitfree_due_job(now=NOW))
        result.append(datetime.fromisoformat(repository.get_kakao_webtoon(801)["waitfree_next_at"]) - NOW)
    return result


GROWING = [timedelta(minutes=n) for n in (30, 60, 120)]
assert gaps(refused=[(3, "")]) == GROWING, "거절"
assert gaps() == GROWING, "받은 회차 없음"
log = "\n".join(str(line) for line in job_status.snapshot()["download"]["log"])
assert "[거절작] 받은 회차 없이 충전 시각이 그대로라 120분 뒤에 다시 시도합니다" in log, log
assert gaps(refused=[(4, "")], downloaded=[3]) == GROWING, "무료 회차는 받았지만 기다무 거절"
print("ALL OK")
