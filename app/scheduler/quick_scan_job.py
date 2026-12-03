"""빠른 상태 스캔 작업 — 수동 실행 버튼, 전체목록 새로고침(범위 지정), 매일 새벽 자동 실행이 같이 쓴다(스캔 자체는 app/quick_scan.py).

대상 고르기 → 스캔 → 작업 로그(실행 이력)에 결과를 남긴다. 예전에 화면(기타 탭)에 띄우던 두 문구 — "기타 원인 …"과 "완결 웹툰 N개는 제외됨 목록에 표시하지 않습니다" — 도
화면 대신 이 로그의 마지막 줄들로 남긴다. 정기(매일 새벽)와 수동은 상태 칸·통합 이력 구분이 따로이고 잠금은 같이 쓴다.
"""
import asyncio
import logging

from app import job_status, quick_scan, weekday_diagnostics
from app.config import get_settings

log = logging.getLogger(__name__)

MANUAL_MAX_AGE_HOURS = 1  # 수동 실행/새로고침: 최근 1시간 안에 확인한 작품은 건너뛴다(눌렀는데 아무것도 안 하는 일이 없게 짧게)
NIGHTLY_MAX_AGE_HOURS = 12  # 매일 새벽 자동 실행: 12시간 안에 확인한 작품은 건너뛴다
_DAY_LABELS = {"etc": "기타", "mon": "월", "tue": "화", "wed": "수", "thu": "목", "fri": "금", "sat": "토", "sun": "일"}

quick_scan_lock = asyncio.Lock()  # 정기(매일 새벽)와 수동(버튼·새로고침)이 함께 쓴다 — 둘이 동시에 돌면 같은 작품을 두 번 확인한다
SCHEDULED_SLOT = "quick_scan"  # 정기 실행의 상태 칸
MANUAL_SLOT = "quick_scan_manual"  # 수동 실행 화면이 보는 상태 칸


class QuickScanBusy(Exception):
    """이미 빠른 상태 스캔이 돌고 있어 수동 실행을 시작하지 않았다. scheduled: 돌고 있는 것이 정기 실행이면 True."""

    def __init__(self, scheduled: bool):
        super().__init__("정기 빠른 상태 스캔이 실행 중이라 시작하지 않았습니다. 끝난 뒤 다시 눌러 주세요." if scheduled else "이미 빠른 상태 스캔이 실행 중입니다.")
        self.scheduled = scheduled


def _say(slot: str, line: str) -> None:
    job_status.log_line(slot, line)


async def start_quick_scan_manual(scope: set[str] | None = None) -> asyncio.Task:
    """수동 실행(버튼/전체목록 새로고침) — 이미 돌고 있으면 시작하지 않고 QuickScanBusy를 낸다. 시작하면 잠금을 잡고 백그라운드에서 돌린 뒤 어떻게 끝나든 푼다.
    scope: 확인할 그룹(etc/mon~sun) — 없으면 전부(기타 먼저, 오늘부터 요일별로)."""
    if quick_scan_lock.locked():
        raise QuickScanBusy(scheduled=job_status.snapshot()[MANUAL_SLOT]["status"] != "running")
    await quick_scan_lock.acquire()  # 위에서 비어 있음을 확인했고 그 사이에 양보하지 않으므로 바로 잡힌다
    job_status.start(MANUAL_SLOT)

    async def _run() -> None:
        try:
            await _scan_and_report(MANUAL_SLOT, scope, MANUAL_MAX_AGE_HOURS)
        finally:
            quick_scan_lock.release()  # 어떻게 끝나든 풀어야 다음 실행이 막히지 않는다

    return asyncio.create_task(_run())


async def run_quick_scan_nightly() -> None:
    """매일 새벽 자동 실행 — 전부, 12시간 안에 확인한 작품은 건너뛴다. 수동 실행이 돌고 있으면 건너뛰고 그 사실을 [정기] 이력에 남긴다."""
    if quick_scan_lock.locked():
        job_status.record_event(SCHEDULED_SLOT, ["이미 실행 중인 빠른 상태 스캔(수동 실행 또는 이전 정기 실행)이 있어 이번 정기 실행은 건너뜁니다"])
        return
    async with quick_scan_lock:
        job_status.start(SCHEDULED_SLOT)
        await _scan_and_report(SCHEDULED_SLOT, None, NIGHTLY_MAX_AGE_HOURS)


async def _scan_and_report(slot: str, scope: set[str] | None, max_age_hours: float) -> None:
    """대상 고르기 → 스캔 → slot 칸에 결과를 남긴다(칸은 호출한 쪽이 start 해 둔다)."""
    say = lambda line: _say(slot, line)
    try:
        today = quick_scan.today_key()
        targets, skipped = await asyncio.to_thread(quick_scan.collect_targets, today=today, max_age_hours=max_age_hours, scope=scope)
        _announce_start(say, targets, skipped, today, scope, max_age_hours)
        if targets:
            stats = await quick_scan.scan(targets, get_settings(), progress=say)
            say(f"빠른 상태 스캔 완료 — 확인 {stats.scanned}개: 요일 새로 알아냄 {stats.resolved_days}개, 새로 완결·서비스 종료·판매 중지 {stats.newly_finished}개, 확인 실패 {stats.failed}개")
        await asyncio.to_thread(_log_summary_lines, say)
        job_status.finish(slot, success=True)
    except Exception as e:
        log.exception("빠른 상태 스캔 중 예외")
        say(f"오류: {e}")
        job_status.finish(slot, success=False)


def _announce_start(say, targets: list[quick_scan.Target], skipped: int, today: str, scope: set[str] | None, max_age_hours: float) -> None:
    if not targets:
        say("확인할 작품이 없습니다")
    else:
        naver = sum(1 for t in targets if t.platform == "naver")
        etc = sum(1 for t in targets if t.group == "etc")
        order = f"요일을 모르는 기타 {etc}개를 먼저, 이어서 오늘({_DAY_LABELS[today]})부터 요일별로 확인합니다"
        if scope is not None:
            order = "범위: " + ", ".join(_DAY_LABELS[g] for g in quick_scan.group_order(today) if g in scope)
        say(f"빠른 상태 스캔 시작 — 대상 {len(targets)}개 (네이버 {naver}개, 카카오 {len(targets) - naver}개): {order}")
    if skipped:
        say(f"최근 {max_age_hours:g}시간 안에 확인한 {skipped}개는 건너뜁니다")


def _log_summary_lines(say) -> None:
    """화면에 띄우던 문구를 이력으로 — 기타에 남은 작품의 원인, 제외됨에서 가려지는 작품 수."""
    gaps = weekday_diagnostics.describe(weekday_diagnostics.summarize(None))
    say(gaps or "기타에 남은 작품이 없습니다")
    hidden = weekday_diagnostics.hidden_excluded_count()
    if hidden:
        say(f"제외됨 완결·서비스 종료·판매 중지 웹툰 {hidden}개는 제외됨 목록에 표시하지 않습니다(필요하면 수동 다운로드에서 분석해서 구독할 수 있습니다)")
