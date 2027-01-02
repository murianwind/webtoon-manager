"""수동 실행 화면의 카카오 카드 — "카카오 선물 받기"와 "카카오 이벤트 알림". 둘 다 버튼을 누른 것이 곧 요청이라 자동 실행 설정(켜기/끄기)은 보지 않는다.

잠금은 같은 일을 하는 자동 실행과 같이 쓴다: 선물 받기는 카카오 다운로드(자동 받기가 그 안에서 돈다), 이벤트 알림은 다운로드 리포트(같은 이벤트를 두 번 보내지 않게).
"""
import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

import aiohttp

from app import repository
from app.core import background, job_status
from app.notify import discord_config, kakao_notices
from app.download.kakao import engine as kakao_page_download
from app.config import get_settings
from app.scheduler import report_job
from app.scheduler.kakao_download import claim_gifts_for_active, open_logged_in_client
from app.scheduler.split_job import JobBusy, run_guarded

GIFT_SLOT = "kakao_gift"
EVENT_SLOT = "kakao_event"


async def _start(slot: str, label: str, lock: asyncio.Lock, lock_label: str, body: Callable[[str], Awaitable[None]]) -> asyncio.Task:
    """lock을 잡고 백그라운드에서 body를 돌린다. 같은 버튼이 도는 중이거나 lock을 쓰는 작업이 있으면 JobBusy."""
    if job_status.snapshot()[slot]["status"] == "running":
        raise JobBusy(label, scheduled=False)
    if lock.locked():
        raise JobBusy(lock_label, scheduled=False)
    await lock.acquire()  # 위에서 비어 있음을 확인했고 그 사이에 양보하지 않으므로 바로 잡힌다
    job_status.start(slot)

    async def _run() -> None:
        try:
            await run_guarded(label, slot, _require_kakao_enabled(body))
        finally:
            lock.release()

    return background.spawn(_run())


def _require_kakao_enabled(body: Callable[[str], Awaitable[None]]) -> Callable[[str], Awaitable[None]]:
    """카카오웹툰 관리가 켜져 있을 때만 body를 돌린다(설정 읽기 실패도 run_guarded가 상태를 마무리하도록 본문 안에서 확인)."""
    async def checked(slot: str) -> None:
        if await asyncio.to_thread(repository.get_setting, "kakao_webtoons_enabled") != "1":
            job_status.log_line(slot, "카카오웹툰 관리가 꺼져 있어 실행하지 않았습니다(설정 > 카카오웹툰 관리)")
            job_status.finish(slot, success=False)
            return
        await body(slot)

    return checked


async def start_gift_claim() -> asyncio.Task:
    return await _start(GIFT_SLOT, "카카오 선물 받기", kakao_page_download.download_lock, "카카오 다운로드", _claim_gifts)


async def start_event_alert() -> asyncio.Task:
    return await _start(EVENT_SLOT, "카카오 이벤트 알림", report_job.JOB.lock, "다운로드 리포트", _send_events)


async def _claim_gifts(slot: str) -> None:
    """구독 중인 작품의 선물을 받는다. 받은 작품별 줄은 받는 도중에 남으므로 여기서는 요약 줄만 더한다."""
    with job_status.download_slot(slot):  # 로그인 확인·선물 받기가 남기는 다운로드 로그를 이 칸으로 모은다
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
            client, problem = await open_logged_in_client(session, get_settings())
            if client is None:
                outcome = kakao_notices.gift_failure(problem)
            else:
                outcome = await claim_gifts_for_active(client)
                kakao_page_download.persist_refreshed_cookies(client)
            await kakao_notices.tell(session, kakao_notices.GIFT, outcome, manual=True)
    job_status.log_line(slot, outcome.lines[-1])
    job_status.finish(slot, success=outcome.success)


async def _send_events(slot: str) -> None:
    """아직 안 알린 카카오 웹툰 이벤트를 지금 보낸다(발송 시간·하루 한 번 제한 없음)."""
    if not discord_config.get_webhook_url():
        job_status.log_line(slot, "디스코드 웹훅이 설정되지 않아 보낼 수 없습니다")
        job_status.finish(slot, success=False)
        return
    try:
        events, complete = await report_job.send_new_events(datetime.now(timezone.utc), slot)
    except Exception as e:
        await _tell_event(kakao_notices.event_failure(str(e)))
        raise  # run_guarded가 오류 줄을 남기고 실패로 마무리한다
    if not complete:
        job_status.log_line(slot, "일부 작품 모음을 받지 못했습니다 — 잠시 뒤 다시 눌러 주세요")
    outcome = kakao_notices.event_outcome(len(events), complete)
    await _tell_event(outcome)
    job_status.finish(slot, success=outcome.success)


async def _tell_event(outcome: kakao_notices.Outcome) -> None:
    async with aiohttp.ClientSession() as session:
        await kakao_notices.tell(session, kakao_notices.EVENT, outcome, manual=True)
