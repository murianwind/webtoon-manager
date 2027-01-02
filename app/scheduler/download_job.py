"""다운로드 작업 — 네이버와 카카오페이지를 한 번에 돌리고 이력 정리와 실패 알림을 한다.
"""

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager

import aiohttp

from app import repository
from app.core import auto_history, background, job_status, retention
from app.sites.naver import cookie_health, daily_plus
from app.download.kakao import waitfree_sync
from app.config import get_settings
from app.scheduler.split_job import JobBusy, run_guarded

from app.scheduler.kakao_download import (
    _download_kakao_subscriptions,
)
from app.scheduler.naver_download import (
    _download_new_episodes_for_one,
)

log = logging.getLogger(__name__)

# 정기 스케줄 실행과 "수동 실행" 버튼이 같은 순서 줄을 쓰는 잡별 락 (동시성 문제 방지).
_download_job_lock = asyncio.Lock()

LABEL = "다운로드"
SCHEDULED_SLOT, MANUAL_SLOT = "download", "download" + job_status.MANUAL_SUFFIX  # 정기 칸 / 수동 칸 (수동 실행 화면은 수동 칸만 본다)

_DOWNLOAD_TARGET_PLATFORMS = {"naver": {"naver"}, "kakao": {"kakao"}, "both": {"naver", "kakao"}}


_download_claimed_platforms: dict[str, str] = {}  # 지금 실행 중이거나 순서를 기다리는 실행이 맡은 플랫폼 → 맡은 실행의 칸(정기/수동)


_waitfree_running = False  # 기다무 충전 시각 다운로드(정기 쪽, 카카오)가 도는 중 — 순서 줄은 잡고 있지만 맡은 플랫폼 표에는 없다


@contextmanager
def waitfree_holds_kakao() -> Iterator[None]:
    """기다무 충전 시각 다운로드가 도는 동안 수동 실행이 카카오를 시작하지 못하게 한다(정기 실행은 예전처럼 순서를 기다린다)."""
    global _waitfree_running
    _waitfree_running = True
    try:
        yield
    finally:
        _waitfree_running = False


def _manual_blocked(target: str) -> set[str]:
    return {"kakao"} & set(_DOWNLOAD_TARGET_PLATFORMS.get(target, {"naver"})) if _waitfree_running else set()


def _claim(target: str, slot: str, blocked: set[str] = frozenset()) -> tuple[set[str], bool] | None:
    """target 중 아직 아무도 맡지 않은(그리고 blocked가 아닌) 플랫폼을 slot 실행이 맡는다. 돌려주는 값: (맡은 플랫폼, 일부만 맡았는지). 하나도 못 맡으면 None."""
    wanted = set(_DOWNLOAD_TARGET_PLATFORMS.get(target, {"naver"}))
    platforms = wanted - set(_download_claimed_platforms) - set(blocked)
    if not platforms:
        return None
    for platform in platforms:
        _download_claimed_platforms[platform] = slot
    return platforms, platforms != wanted


def _claimed_by_scheduled(target: str) -> bool:
    wanted = _DOWNLOAD_TARGET_PLATFORMS.get(target, {"naver"})
    return bool(_manual_blocked(target)) or any(_download_claimed_platforms.get(platform) == SCHEDULED_SLOT for platform in wanted)


async def _run_claimed(platforms: set[str], partial: bool, scheduled: bool) -> None:
    """맡은 플랫폼으로 순서를 기다렸다가 실행한다 — 어떻게 끝나든 맡은 플랫폼을 놓는다."""
    slot = SCHEDULED_SLOT if scheduled else MANUAL_SLOT
    try:
        async with _download_job_lock:
            with job_status.download_slot(slot):  # 작품 안쪽에서 남기는 로그도 이 실행의 칸으로 간다
                await run_guarded(LABEL, slot, lambda slot: _run_collected(platforms, scheduled, partial, slot))
    finally:
        for platform in platforms:
            _download_claimed_platforms.pop(platform, None)


async def _run_collected(platforms: set[str], scheduled: bool, partial: bool, slot: str) -> None:
    trigger = job_status.TRIGGER_SCHEDULED if scheduled else job_status.TRIGGER_MANUAL
    with auto_history.collect(trigger):  # 갱신한 정보 파일을 플랫폼별 "메타 동기화" 이력으로
        await _run_download_job_impl(platforms, scheduled, partial, slot)


async def start_download_manual(target: str = "naver") -> asyncio.Task:
    """수동 실행("지금 실행")을 시작한다 — 같은 플랫폼을 이미 다른 실행이 맡고 있으면 시작하지 않고 JobBusy를 낸다(API는 409로 바꾼다).
    일부 플랫폼만 비어 있으면 그것만 실행한다. 순서 줄을 기다렸다가 수동 칸("download_manual")에서 돈다. 수동 실행이 이미 있으면(다른 플랫폼이어도) 시작하지 않는다."""
    if MANUAL_SLOT in _download_claimed_platforms.values():  # 수동 칸은 하나라 수동 실행은 한 번에 하나만 — 받으면 돌고 있는 실행의 상태·로그를 덮어쓴다
        raise JobBusy(LABEL, scheduled=False)
    claim = _claim(target, MANUAL_SLOT, _manual_blocked(target))
    if claim is None:
        raise JobBusy(LABEL, scheduled=_claimed_by_scheduled(target))
    platforms, partial = claim
    job_status.start(MANUAL_SLOT)  # 순서를 기다리는 동안에도 수동 화면이 지난 결과가 아니라 이번 실행을 보여 주게 지금 연다(순서가 오면 다시 시작한다)
    if _download_job_lock.locked():
        job_status.log_line(MANUAL_SLOT, "다른 다운로드가 끝나기를 기다리는 중입니다 (같은 시간에 두 곳에서 받지 않도록 순서대로 실행합니다)")
    return background.spawn(_run_claimed(platforms, partial, scheduled=False))


async def run_download_job(target: str = "naver", scheduled: bool = False) -> None:
    """target: naver | kakao | both(스케줄에서 고른 대상). 정기 스케줄과 '수동 실행' 버튼이 동시에 같은 플랫폼을
    받으려 하면 같은 웹툰을 두 실행이 동시에 다운로드할 수 있다(회차 저장/압축이 원자적이지 않음) — 이미 실행 중이거나
    기다리는 실행이 같은 플랫폼을 맡고 있으면 정기 실행은 건너뛰고(에러 아님, [정기] 이력에 "건너뜀"으로 남김) 수동 실행은 JobBusy를 낸다.
    서로 다른 플랫폼(예: 네이버 스케줄과 카카오 스케줄이 같은 시각)은 건너뛰지 않고 순서를 기다렸다가 실행한다.
    scheduled: 정기 스케줄이 부른 것(True, 상태 칸 "download")이면 "기다무 충전 시각에 맞춰 받기"가 켜져 있을 때 충전 시각 전인 카카오 기다무 작품을 건너뛴다.
    수동 실행(False, 상태 칸 "download_manual")은 항상 전부 확인한다 — 끝날 때까지 기다린다(버튼은 start_download_manual로 백그라운드 시작)."""
    if not scheduled:
        await (await start_download_manual(target))
        return
    claim = _claim(target, SCHEDULED_SLOT)
    if claim is None:
        job_status.record_event(SCHEDULED_SLOT, [f"이미 실행 중이거나 대기 중인 {LABEL}(수동 실행 또는 이전 정기 실행)이 있어 이번 정기 실행은 건너뜁니다 (중복 실행 방지)"])
        return
    platforms, partial = claim
    await _run_claimed(platforms, partial, scheduled=True)


async def _run_download_job_impl(platforms: set[str], scheduled: bool = False, partial: bool = False, slot: str = SCHEDULED_SLOT) -> None:
    """partial: 일부 플랫폼은 이미 다른 실행이 맡고 있어서 나머지만 실행하는 경우 — 안내 줄은 job_status.start가 로그를 비운 뒤에 남겨야 사라지지 않는다.
    slot: 이 실행이 상태/로그를 남길 칸(정기 "download" / 수동 "download_manual") — 안쪽 로그는 job_status.log_download가 같은 칸으로 보낸다."""
    trigger_type = repository.JOB_TRIGGER_SCHEDULED if scheduled else repository.JOB_TRIGGER_MANUAL  # 이번 실행이 남기는 다운로드 이력의 구분
    job_status.start(slot)  # 설정 읽기 등에서 예외가 나도 칸이 "실행 중"으로 남아 run_guarded가 실패로 마무리하게 가장 먼저 연다
    settings = get_settings()
    # 신작 스캔이 자동으로 구독 추가해 둔 매일+ 작품은 받지 않는다 — 저장해 둔 매일+ 목록으로(네트워크 없이) 먼저 제외됨으로 정리한다
    auto_excluded = repository.exclude_auto_added_titles(daily_plus.cached_ids()) if "naver" in platforms else []
    active_webtoons = repository.list_by_status(repository.STATUS_ACTIVE) if "naver" in platforms else []

    if partial:
        job_status.log_line(slot, "이미 실행 중이거나 대기 중인 대상은 건너뛰고 나머지만 실행합니다 (중복 실행 방지)")
    if auto_excluded:
        job_status.log_line(slot, f"자동 추가된 매일+ 작품 {len(auto_excluded)}개를 제외됨으로 정리했습니다: " + ", ".join(title for _, title in auto_excluded))
    if "naver" in platforms:
        job_status.log_line(slot, f"다운로드 스캔 시작 — 구독 중인 네이버 웹툰 {len(active_webtoons)}개")
    else:
        job_status.log_line(slot, "다운로드 스캔 시작 — 카카오페이지만")
    had_error = False

    adult_tracker = cookie_health.AdultFetchTracker()
    failures: list[dict] = []

    async with aiohttp.ClientSession() as session:
        for webtoon in active_webtoons:
            try:
                await _download_new_episodes_for_one(session, settings, webtoon.title_id, adult_tracker, failures, trigger_type)
            except Exception as e:
                had_error = True
                log.error("웹툰(titleId=%s) 다운로드 처리 중 예외 — 다음 웹툰으로 진행: %s", webtoon.title_id, e)
                job_status.log_line(slot, f"[{webtoon.title}] 처리 중 오류: {e}")
                failures.append({"title_name": webtoon.title, "episode_no": None, "subtitle": str(e)})
            # 새 회차가 없어서 그냥 넘어가는 웹툰들 사이에도 딜레이를 둔다 — 예전엔 이
            # 경우에만 딜레이가 전혀 없어서, 구독 웹툰이 많으면 순식간에 연속 요청이
            # 나가는 문제가 있었다(실제로 코드 확인 후 발견됨).
            await asyncio.sleep(settings.delay_seconds)

        try:
            await cookie_health.finalize_and_notify(session, adult_tracker)
        except Exception as e:
            log.error("쿠키 상태 판단/알림 중 예외: %s", e)

        try:
            if "kakao" in platforms:
                await _download_kakao_subscriptions(settings, failures, skip_waiting=scheduled and waitfree_sync.is_enabled(), trigger_type=trigger_type)
        except Exception as e:
            had_error = True
            log.error("카카오페이지 자동 다운로드 중 예외: %s", e)
            job_status.log_line(slot, f"카카오페이지 자동 다운로드 중 오류: {e}")

    if failures:
        # 실패한 작품/회차는 리포트(다운로드가 끝나면 모아서 발송)에 담기지만, 이번 실행 로그에도 한 줄로 요약해 둔다
        job_status.log_line(slot, f"실패 {len(failures)}건: " + ", ".join(_failure_label(f) for f in failures))

    try:
        _cleanup_old_episode_history()
    except Exception as e:
        log.error("다운로드 이력 보관기간 정리 중 예외: %s", e)

    try:
        _cleanup_old_job_history()
    except Exception as e:
        log.error("실행 이력 보관기간 정리 중 예외: %s", e)

    job_status.log_line(slot, "다운로드 스캔 종료")
    job_status.finish(slot, success=not had_error)


def _cleanup_old_job_history() -> None:
    """설정된 보관 기간(일)보다 오래된 실행 이력(수동실행/신작스캔/다운로드 등 잡 실행 기록)을 정리한다. 설정 안 했으면 아무것도 안 함."""
    retention.cleanup_history(job_status.download_slot_name(), "job_history_retention_days", repository.delete_job_history_older_than, "실행 이력")


def _cleanup_old_episode_history() -> None:
    """설정된 보관 기간(일)보다 오래된 다운로드 이력을 정리한다(파일은 그대로 유지됨). 설정 안 했으면(0 또는 미설정) 아무것도 안 함."""
    retention.cleanup_history(job_status.download_slot_name(), "episode_history_retention_days", repository.delete_episode_history_older_than, "다운로드 이력")


def _failure_label(failure: dict) -> str:
    """실패 한 건을 로그 한 줄에 들어갈 짧은 글로 — 회차가 있으면 "작품 12화", 없으면(작품 단위 오류) "작품(이유)"."""
    if failure["episode_no"] is not None:
        return f"{failure['title_name']} {failure['episode_no']}화"
    return f"{failure['title_name']}({failure['subtitle']})"

