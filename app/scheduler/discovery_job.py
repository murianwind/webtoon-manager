"""신작 스캔 작업 — 관심 작가/태그의 새 작품과 카카오페이지 목록 갱신, 새로 완결된 작품 알림.
"""

import asyncio
import logging

import aiohttp

from app import repository
from app.core import auto_history, job_outcome, job_status
from app.notify import discord_bot
from app.catalog import kakao_catalog
from app.download.kakao import engine as kakao_page_download
from app.sites.naver import naver_api
from app.subscription import new_episode_watch, tracker
from app.config import get_settings
from app.sites.naver.cookie_loader import get_adult_cookies

from app.scheduler.split_job import SplitJob
from app.scheduler.kakao_download import (
    _notify_kakao_newly_finished,
)

log = logging.getLogger(__name__)

JOB = SplitJob("discovery", "신작 스캔")  # 정기(스케줄) "discovery" 칸 / 수동 "discovery_manual" 칸, 잠금은 같이 쓴다


async def _locked_count_if_downloaded(session: aiohttp.ClientSession, wt) -> int | None:
    """받을 수 있는(무료) 회차를 다 받았으면 남은 유료 회차 수, 아직이거나 회차 목록을 확인하지 못했으면 None(다음에 다시 본다)."""
    settings = get_settings()
    cookies = (get_adult_cookies(settings.cookie_file_path) if wt.is_adult else None) or {}
    try:
        episodes = await naver_api.fetch_all_episodes(session, wt.title_id, cookies, settings.request_timeout_seconds)
    except naver_api.NaverApiError as e:
        log.warning("완결 알림 확인용 회차 목록 조회 실패 (titleId=%s): %s", wt.title_id, e)
        return None
    if not episodes:
        return None
    free = naver_api.free_episodes_only(episodes)
    if free and wt.last_downloaded_no < free[-1].episode_no:
        return None
    return len(episodes) - len(free)


async def _notify_newly_finished(slot: str = "discovery") -> None:
    """완결 감지됐는데 아직 디스코드로 알리지 않은 웹툰에 실시간 봇으로 확인 메시지를 보낸다."""
    await _notify_kakao_newly_finished()  # 봇이 꺼져 있어서 못 보낸 카카오 알림도 이때 다시 시도한다
    to_notify = [
        wt
        for wt in repository.list_by_status(repository.STATUS_ACTIVE)
        if wt.is_finished and not wt.finish_notified and not wt.finish_ack
    ]
    if not to_notify:
        return

    sent = 0
    async with aiohttp.ClientSession() as session:
        for wt in to_notify:
            try:
                locked = await _locked_count_if_downloaded(session, wt)
                if locked is None:
                    continue
                note = {"note": f"남은 유료 회차 {locked}화는 받을 수 없습니다."} if locked else {}
                if not await discord_bot.send_completion_prompt(wt.title_id, wt.title, **note):
                    continue  # 봇이 준비되지 않았거나 전송 실패 — 기록하지 않고 다음에 다시 보낸다
                repository.set_finish_notified(wt.title_id)
                sent += 1
                job_status.log_line(slot, f"{job_outcome.CONTENT_MARK}완결 확인 알림: {wt.title}")
            except Exception as e:
                log.error("완결 알림 전송 중 예외 (titleId=%s): %s", wt.title_id, e)

    job_status.log_line(slot, f"완결 확인 알림 {sent}건 전송")


def _log_added(slot: str, lines: list[str] | None) -> None:
    """자동 추가한 작품(디스코드 알림에 쓰는 "- 제목 (`id`)" 줄)을 실행 이력에도 남긴다."""
    for line in lines or []:
        job_status.log_line(slot, f"{job_outcome.CONTENT_MARK}신작 자동 추가: {line.removeprefix('- ')}")


async def run_discovery_job() -> None:
    """정기(스케줄) 실행 — 수동 실행이 돌고 있으면 건너뛰고 그 사실을 [정기] 이력에 남긴다."""
    await JOB.run_scheduled(_run_discovery_job_impl)


async def start_discovery_manual() -> asyncio.Task:
    """수동 실행("지금 실행") — 이미 돌고 있으면 JobBusy."""
    return await JOB.start_manual(_run_discovery_job_impl)


async def _run_discovery_job_impl(slot: str = "discovery") -> None:
    with auto_history.collect(job_status.current_trigger(slot)):  # 바뀐 작가/태그를 플랫폼별 "작가/태그 동기화" 이력으로
        await _scan(slot)


async def _scan(slot: str) -> None:
    """slot: 로그를 남기고 결과를 끝낼 상태 칸(칸의 시작은 부른 쪽이 한다)."""
    settings = get_settings()
    had_error = False

    async with aiohttp.ClientSession() as session:
        try:
            excluded = await tracker.exclude_auto_added_daily_plus(session, settings)
            if excluded:
                job_status.log_line(slot, f"자동 추가된 매일+ 작품 {len(excluded)}개를 제외됨으로 정리했습니다: " + ", ".join(title for _, title in excluded))
        except Exception as e:
            had_error = True
            log.error("매일+ 작품 정리 중 예외: %s", e)
            job_status.log_line(slot, f"매일+ 작품 정리 오류: {e}")

        try:
            job_status.log_line(slot, "썸네일 없는 웹툰 채우는 중")
            filled = await tracker.backfill_missing_thumbnails(session, settings)
            job_status.log_line(slot, f"썸네일 {filled}개 채움")
        except Exception as e:
            had_error = True
            log.error("썸네일 백필 중 예외: %s", e)
            job_status.log_line(slot, f"썸네일 백필 오류: {e}")

        try:
            job_status.log_line(slot, "작가 기반 신작 스캔 시작")
            _log_added(slot, await tracker.scan_subscriptions_for_updates(session, settings))
            job_status.log_line(slot, "작가 기반 신작 스캔 완료")
        except Exception as e:
            had_error = True
            log.error("작가 기반 신작 스캔 중 예외: %s", e)
            job_status.log_line(slot, f"작가 기반 신작 스캔 오류: {e}")

        try:
            job_status.log_line(slot, "미구독 작가 신작 스캔 시작")
            added = await tracker.discover_titles_for_unlinked_watched_authors(session, settings)
            _log_added(slot, added)
            job_status.log_line(slot, f"미구독 작가 신작 스캔 완료 ({len(added)}건 추가)")
        except Exception as e:
            had_error = True
            log.error("미구독 작가 신작 스캔 중 예외: %s", e)
            job_status.log_line(slot, f"미구독 작가 신작 스캔 오류: {e}")

        try:
            job_status.log_line(slot, "태그 기반 신작 스캔 시작")
            _log_added(slot, await tracker.scan_curation_tags(session, settings))
            job_status.log_line(slot, "태그 기반 신작 스캔 완료")
        except Exception as e:
            had_error = True
            log.error("태그 기반 신작 스캔 중 예외: %s", e)
            job_status.log_line(slot, f"태그 기반 신작 스캔 오류: {e}")

        try:
            job_status.log_line(slot, "구독해제/제외됨 정보 갱신 시작")
            refreshed = await tracker.refresh_inactive_metadata(session, settings)
            job_status.log_line(slot, f"구독해제/제외됨 {refreshed}개 정보 갱신 완료")
        except Exception as e:
            had_error = True
            log.error("구독해제/제외됨 정보 갱신 중 예외: %s", e)
            job_status.log_line(slot, f"구독해제/제외됨 정보 갱신 오류: {e}")

        if repository.get_setting("kakao_webtoons_enabled") == "1":  # 쓰지 않는 기능으로 카카오에 요청하지 않는다
            try:
                job_status.log_line(slot, "카카오 구독해제/제외됨 상태 확인 시작")
                checked = await tracker.refresh_inactive_kakao_status(settings)
                job_status.log_line(slot, f"카카오 구독해제/제외됨 {checked}개 상태 확인 완료")
            except Exception as e:
                had_error = True
                log.error("카카오 구독해제/제외됨 상태 확인 중 예외: %s", e)
                job_status.log_line(slot, f"카카오 구독해제/제외됨 상태 확인 오류: {e}")

        if repository.get_setting("kakao_webtoons_enabled") == "1":
            try:
                job_status.log_line(slot, "카카오 작가 확인 시작")
                async with kakao_page_download.new_session() as kakao_session:
                    kakao_client = kakao_page_download.client_or_anonymous(kakao_session, settings.request_timeout_seconds)
                    await tracker.refresh_kakao_authors(kakao_client, settings)
                    kakao_page_download.persist_refreshed_cookies(kakao_client)
                job_status.log_line(slot, "카카오 작가 확인 완료")
            except Exception as e:
                had_error = True
                log.error("카카오 작가 확인 중 예외: %s", e)
                job_status.log_line(slot, f"카카오 작가 확인 오류: {e}")

        try:
            job_status.log_line(slot, "구독해제 웹툰 새 에피소드 확인 시작")
            notified = await new_episode_watch.run(session, settings, job=slot)
            job_status.log_line(slot, f"구독해제 웹툰 새 에피소드 {notified}건 알림")
        except Exception as e:
            had_error = True
            log.error("구독해제 웹툰 새 에피소드 확인 중 예외: %s", e)
            job_status.log_line(slot, f"구독해제 웹툰 새 에피소드 확인 오류: {e}")

        try:
            job_status.log_line(slot, "카카오웹툰 작가 신작 스캔 시작")
            kakao_new_count = await tracker.scan_kakao_authors_for_new_titles(session, settings, job=slot)
            job_status.log_line(slot, f"카카오웹툰 신작 {kakao_new_count}건 자동 추가")
        except Exception as e:
            had_error = True
            log.error("카카오웹툰 신작 스캔 중 예외: %s", e)
            job_status.log_line(slot, f"카카오웹툰 신작 스캔 오류: {e}")

    try:
        await _notify_newly_finished(slot)
    except Exception as e:
        had_error = True
        log.error("완결 알림 처리 중 예외: %s", e)

    job_status.finish(slot, success=not had_error)


async def run_kakao_catalog_refresh_job() -> None:
    """카카오페이지 전체목록 캐시를 3시간마다 백그라운드로 새로 채운다(카카오 기능이 켜져 있을 때만)."""
    if repository.get_setting("kakao_webtoons_enabled") != "1":
        return
    try:
        await kakao_catalog.refresh()
    except Exception as e:
        log.error("카카오 목록 정기 새로고침 중 예외: %s", e)
