"""기다무 충전 시각 다운로드 — 1분마다 저장된 충전 시각만 보고(서버 요청 없음), 시각이 지난 작품만 한 개씩 받는다.

"기다무 충전 시각에 맞춰 자동 다운로드" 옵션이 켜져 있을 때만 등록된다(schedule.apply_waitfree_job). 받을 작품이 없으면 서버에 요청도, 작업 상태/이력도 만들지 않는다.
정기/수동 다운로드가 돌고 있거나 카카오를 받으려고 기다리는 중이면 이번 틱은 건너뛴다(같은 작품을 동시에 받지 않는다 — 1분 뒤 다시 확인). 같은 작품을 연속으로 두드리지 않도록
받았는데 충전 시각이 그대로면 10분, 오류/로그인 문제·받기 실패·사용 거절·받은 회차 없음이면 30분 뒤로 미루고, 같은 작품이 연달아 실패하면 60분, 120분 … 최대 12시간으로 늘린다(waitfree_sync).
연속 실패 횟수는 waitfree_sync가 메모리에만 둔다(재시작하면 30분부터 다시 센다). 정기/수동 다운로드로 받기에 성공해도 지운다.
받기가 실패해도 그 실행이 충전 시각을 지웠으면(기다무로 열 잠긴 회차가 없음) 다시 채우지 않는다.
"""
import logging
from datetime import datetime, timezone

from app import repository
from app.core import auto_history, job_status
from app.download.kakao import waitfree_sync
from app.config import get_settings
from app.scheduler.download_job import _download_claimed_platforms, _download_job_lock, waitfree_holds_kakao
from app.scheduler.kakao_download import _download_kakao_subscriptions

log = logging.getLogger(__name__)

async def run_waitfree_due_job(now: datetime | None = None) -> None:
    if not waitfree_sync.is_enabled():
        return
    now = now or datetime.now(timezone.utc)
    due = waitfree_sync.due_webtoons(now)
    if not due:
        return  # 서버에 요청도, 작업 상태/이력도 만들지 않는다
    if _download_job_lock.locked() or "kakao" in _download_claimed_platforms:
        return  # 정기/수동 다운로드가 돌고 있거나 카카오를 받으려고 접수돼 순서를 기다리는 중이다 — 같은 작품을 동시에 받지 않도록 1분 뒤에 다시 확인한다
    async with _download_job_lock:
        with waitfree_holds_kakao():  # 수동 카카오 실행은 이 동안 시작하지 않는다(409)
            with auto_history.collect(job_status.TRIGGER_WAITFREE):
                await _download_due(due, now)


async def _download_due(due: list[dict], now: datetime) -> None:
    """충전 시각이 된 작품(due)을 받고 다음 확인 시각을 정한다 — 락을 잡은 채로 부른다."""
    settings = get_settings()
    job_status.start("download", job_status.TRIGGER_WAITFREE)
    job_status.log_line("download", f"기다무 충전 시각이 된 작품 {len(due)}개를 받습니다: " + ", ".join(w["title"] for w in due))
    had_error = False
    outcomes: list = []
    try:
        outcomes = await _download_kakao_subscriptions(settings, [], only=due, now=now)
    except Exception as e:
        had_error = True
        log.error("기다무 충전 시각 다운로드 중 예외: %s", e)
        job_status.log_line("download", f"기다무 충전 시각 다운로드 중 오류: {e}")
    done = {webtoon["title_id"]: result for webtoon, result in outcomes}
    for webtoon in due:
        result = done.get(webtoon["title_id"])
        series_id = webtoon["title_id"]
        # 오류뿐 아니라 이미지 받기 실패(failed)도 실패다 — 실패한 회차에서 멈춰 충전 시각이 그대로라 10분마다 다시 받는 일이 없게
        failed = series_id not in done or result is None or getattr(result, "error", None) is not None or getattr(result, "failed", None) is not None
        current = repository.get_kakao_webtoon(series_id) or webtoon
        next_at = current.get("waitfree_next_at")
        stuck = bool(next_at) and not waitfree_sync.is_waiting(current, now)  # 충전 시각이 그대로라 다음 틱에 또 대상이 된다
        # 사용 요청이 거절됐거나(open_refused) 받은 회차 없이 충전 시각이 그대로인 것도 실패다 — 성공으로 보면 10분마다 같은 사용 요청이 계속 나간다
        unopened = not failed and stuck and bool(getattr(result, "open_refused", None) or not getattr(result, "downloaded", None))
        failed = failed or unopened
        if failed:
            had_error = had_error or series_id in done
            if next_at is None:
                continue  # 이번 실행이 충전 시각을 지웠다(기다무로 열 잠긴 회차가 없음) — 다시 채우면 기다무 대상이 아닌 작품이 예정 목록에 나타나고 정기 다운로드도 건너뛴다
            streak = waitfree_sync.record_failure(series_id)
            minutes = waitfree_sync.error_delay_minutes(streak)
            waitfree_sync.delay(series_id, minutes, now)  # 같은 작품을 계속 두드리지 않는다 — 연달아 실패하면 간격을 늘린다
            if unopened:  # 이용권 조회 실패처럼 다른 로그가 없는 경우에도 왜 실패인지 화면에 남긴다
                why = "기다무 사용이 거절되어" if getattr(result, "open_refused", None) else "받은 회차 없이 충전 시각이 그대로라"
                job_status.log_line("download", f"[{webtoon['title']}] {why} {minutes}분 뒤에 다시 시도합니다")
            continue
        waitfree_sync.clear_failures(series_id)
        if stuck:
            waitfree_sync.delay(series_id, waitfree_sync.RETRY_MINUTES, now)  # 받았는데 충전 시각이 그대로 — 서버 반영이 늦은 것이니 잠시 뒤에 다시
    job_status.finish("download", success=not had_error)
