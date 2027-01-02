"""리포트 작업 — 신규 회차/완결 요약을 모아 디스코드로 보낸다.
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from zoneinfo import ZoneInfo

import aiohttp

from app import repository
from app.core import daily_schedule, job_status
from app.notify import discord_notify, kakao_events, kakao_notices, list_alert, report_dispatch, report_seen, stalled_episodes
from app.viewer import webtoon_server_client


from app.config import get_settings


from app.core.file_utils import remove_forbidden_str, remove_forbidden_str_kakao
from app.scheduler.report_message import build_event_message, build_list_alert_message, build_report_message, build_stalled_message, report_log_lines
from app.scheduler.split_job import SplitJob
from app.scheduler.report_sections import collect_new_episode_sections, collect_new_title_section

log = logging.getLogger(__name__)

JOB = SplitJob("report", "다운로드 리포트")  # 정기 발송 "report" 칸 / 수동 발송(버튼) "report_manual" 칸. 잠금은 1분 확인(report_tick)과 버튼이 같이 쓴다


_SETTING_KEY_REPORT_LAST_SENT_AT = report_dispatch.LAST_SENT_KEY


_SETTING_KEY_WEBTOON_SERVER_URL = "webtoon_server_url"
_MAX_LINK_LINES = 10  # 실행 이력에 풀어서 남기는 "링크를 못 찾은 작품" 수


_KST = ZoneInfo("Asia/Seoul")


async def start_report_manual() -> asyncio.Task:
    """리포트 발송 버튼(테스트 발송) — 오늘(없으면 어제) 기록과 새 에피소드 요약을 보낸다. 이미 알린 회차도 보여 주고, 발송 기준 시각과 "알렸다"는 기록은 건드리지 않는다.
    정기 발송 등이 돌고 있으면 시작하지 않고 JobBusy를 낸다."""
    return await JOB.start_manual(lambda slot: _run_report(test=True, slot=slot))


async def send_batch_report(until: str, now: datetime | None = None) -> bool:
    """자동 발송 — 1분 확인(report_tick)이 묶음을 확정하고 부른다(그쪽에서 JOB.lock을 잡고 있다). until: 이번 묶음의 끝 — 지난 발송 기준 시각부터 이 시각까지의 이력만 담고,
    보낸 뒤(또는 보낼 것이 없을 때) 발송 기준 시각도 이 값으로 둔다. 받은 이력이 있을 때만 보낸다. 웹툰 전체목록 알림(신규 웹툰 + 새 에피소드)은 하루 한 번,
    list_alert.should_attach가 허락하는 리포트에만 얹힌다(발송하지 않는 시간이 끝난 뒤 처음 나가는 리포트). now: 지금 시각(테스트에서 바꿀 수 있게).
    전송에 실패했으면 False(호출한 쪽이 묶음을 끝내지 않고 다시 시도한다). 보낼 것이 없었거나 보냈으면 True."""
    job_status.start("report")
    return await _run_report(test=False, until=until, now=now, slot="report")


async def send_list_alert(now: datetime | None = None) -> None:
    """웹툰 전체목록 알림(신규 웹툰 + 새 에피소드)만 따로 보낸다 — 정해진 발송 시각이나, 발송하지 않는 시간이 끝난 뒤 30분 안에 다운로드 리포트가 안 나갔을 때(report_tick이 부른다,
    그쪽에서 JOB.lock을 잡고 있다). 보낼 것이 없으면 아무것도 안 보내고 그날은 확인한 것으로 친다. 전송이 실패하면 그날 안에 다시 시도한다(list_alert.RETRY_MINUTES 뒤)."""
    now = now or datetime.now(timezone.utc)
    settings = get_settings()
    job_status.start("report")
    try:
        async with aiohttp.ClientSession() as session:
            naver_new, kakao_new = await collect_new_title_section(session, settings, force_test=False)
            naver_eps, kakao_eps = await collect_new_episode_sections(session, settings, force_test=False)
            message = build_list_alert_message(naver_new, kakao_new, naver_eps, kakao_eps, repository.get_setting("app_public_base_url") or "")
            if not message:
                job_status.log_line("report", "웹툰 전체목록 알림: 알릴 신규 웹툰/새 에피소드가 없습니다")
            else:
                await _send_or_raise(session, message)
                report_seen.remember(naver_eps, kakao_eps)
                report_seen.remember_new(naver_new, kakao_new)
                _log_contents("report", report_log_lines(naver_new=naver_new, kakao_new=kakao_new, naver_episodes=naver_eps, kakao_episodes=kakao_eps))
                job_status.log_line("report", f"웹툰 전체목록 알림 발송 완료 (신규 웹툰 {len(naver_new) + len(kakao_new)}개, 새 에피소드 {len(naver_eps) + len(kakao_eps)}개)")
        list_alert.mark_done(now)
        job_status.finish("report", success=True)
    except Exception as e:
        log.error("웹툰 전체목록 알림 발송 중 예외: %s", e)
        list_alert.note_failure(now)
        job_status.log_line("report", f"오류: {e}")
        job_status.finish("report", success=False)


async def send_stalled_alert(now: datetime | None = None) -> None:
    """회차가 늘지 않는 작품 알림만 따로 보낸다 — 다운로드 리포트에 못 얹힌 날(report_tick이 부른다, 그쪽에서 JOB.lock을 잡고 있다). 보낼 작품이 없으면
    아무것도 안 보내고 그날은 확인한 것으로 친다. 전송이 실패하면 그날 안에 다시 시도한다(daily_schedule.RETRY_MINUTES 뒤)."""
    now = now or datetime.now(timezone.utc)
    job_status.start("report")
    try:
        stalled = stalled_episodes.due(now)
        message = build_stalled_message(stalled)
        if not message:
            job_status.log_line("report", "회차가 늘지 않는 웹툰 알림: 알릴 작품이 없습니다")
        else:
            async with aiohttp.ClientSession() as session:
                await _send_or_raise(session, message)
            stalled_episodes.mark_notified([item["title_id"] for item in stalled])
            _log_contents("report", report_log_lines(stalled=stalled))
            job_status.log_line("report", f"회차가 늘지 않는 웹툰 알림 발송 완료 ({len(stalled)}개)")
        stalled_episodes.SCHEDULE.mark_done(now)
        job_status.finish("report", success=True)
    except Exception as e:
        log.error("회차가 늘지 않는 웹툰 알림 발송 중 예외: %s", e)
        stalled_episodes.SCHEDULE.note_failure(now)
        job_status.log_line("report", f"오류: {e}")
        job_status.finish("report", success=False)


async def send_event_alert(now: datetime | None = None) -> None:
    """카카오 웹툰 이벤트 알림만 따로 보낸다 — 다운로드 리포트에 못 얹힌 날(report_tick이 부른다, 그쪽에서 JOB.lock을 잡고 있다). 새 이벤트가 없으면 아무것도
    안 보내고 그날은 확인한 것으로 친다. 조회(일부라도)나 전송이 실패하면 그날 안에 다시 시도한다(daily_schedule.RETRY_MINUTES 뒤)."""
    now = now or datetime.now(timezone.utc)
    job_status.start("report")
    try:
        events, complete = await send_new_events(now, "report")
        await _record_events(kakao_notices.event_outcome(len(events), complete, events=events), now)
        _close_event_day(now, complete, "report")
        job_status.finish("report", success=True)
    except Exception as e:
        log.error("카카오 웹툰 이벤트 알림 발송 중 예외: %s", e)
        kakao_events.SCHEDULE.note_failure(now)
        job_status.log_line("report", f"오류: {e}")
        await _record_events(kakao_notices.event_failure(str(e)), now)
        job_status.finish("report", success=False)


def _log_contents(slot: str, lines: list[str]) -> None:
    for line in lines:
        job_status.log_line(slot, line)


async def _record_events(outcome: kakao_notices.Outcome, now: datetime) -> None:
    """자동 이벤트 알림 한 번의 결과를 "카카오 이벤트 알림" 이력으로 남긴다(리포트 이력과 따로)."""
    async with aiohttp.ClientSession() as session:
        await kakao_notices.record_automatic(session, kakao_notices.EVENT, outcome, repository.JOB_TRIGGER_SCHEDULED, now)


async def send_new_events(now: datetime, slot: str) -> tuple[list, bool]:
    """아직 안 알린 이벤트를 보내고 알린 것으로 기록한다. (보낸 이벤트, 빠짐없이 확인했는가). 조회나 전송이 실패하면 예외."""
    async with aiohttp.ClientSession() as session:
        events, complete = await kakao_events.collect(session, get_settings().request_timeout_seconds, now=now)
        if not events:
            job_status.log_line(slot, "카카오 웹툰 이벤트 알림: 알릴 새 이벤트가 없습니다")
        else:
            await _send_or_raise(session, build_event_message(events))
            kakao_events.remember(events)
            _log_contents(slot, kakao_notices.event_content_lines(events))
            job_status.log_line(slot, f"카카오 웹툰 이벤트 알림 발송 완료 ({len(events)}건)")
    return events, complete


def _close_event_day(now: datetime, complete: bool, slot: str) -> None:
    """빠짐없이 확인했으면 오늘은 끝. 못 받은 작품 모음이 있었으면 잠시 뒤 다시 확인하고(알린 것은 다시 안 나간다), 하루 확인 횟수를 다 쓰면 마감한다."""
    if not complete:
        if kakao_events.note_incomplete(now):
            kakao_events.SCHEDULE.note_failure(now)
            job_status.log_line(slot, f"카카오 웹툰 이벤트: 일부 작품 모음을 받지 못해 {daily_schedule.RETRY_MINUTES}분 뒤 다시 확인합니다")
            return
        job_status.log_line(slot, "카카오 웹툰 이벤트: 일부 작품 모음을 계속 받지 못해 오늘은 그만 확인합니다")
    kakao_events.SCHEDULE.mark_done(now)


async def _collect_events_for_report(
    session: aiohttp.ClientSession, settings, *, test: bool, now: datetime, slot: str,
) -> tuple[list | None, bool]:
    """리포트에 얹을 (이벤트, 빠짐없이 확인했는가) — 조회에 실패해도 리포트는 나가야 해서 이벤트를 None으로 돌려준다(그날은 확인한 것으로 치지 않는다). 테스트 발송은 이미 알린 것도 보여준다."""
    try:
        return await kakao_events.collect(session, settings.request_timeout_seconds, now=now, include_seen=test)
    except Exception as e:
        log.error("카카오 웹툰 이벤트 확인 실패(리포트는 계속): %s", e)
        job_status.log_line(slot, f"카카오 웹툰 이벤트 확인 실패: {e}")
        if not test:
            await _record_events(kakao_notices.event_failure(str(e)), now)
        return None, False


async def _flush_held_notices(now: datetime) -> None:
    """발송하지 않는 시간에 보관한 카카오 알림을 리포트에 이어 보낸다. 실패해도 리포트는 이미 나간 것이라 로그만 남긴다."""
    try:
        async with aiohttp.ClientSession() as session:
            await kakao_notices.flush(session, now)
    except Exception as e:
        log.error("보관한 카카오 알림 발송 중 오류: %s", e)


async def _send_or_raise(session: aiohttp.ClientSession, message: str) -> None:
    """웹훅으로 보낸다. 웹훅 전송은 실패해도 예외 대신 False를 돌려주므로(디스코드가 204가 아닌 상태로 거절한 경우 등) 그것도 예외로 바꾼다 —
    그래야 호출부가 "알렸다"는 기록과 발송 기준 시각을 남기지 않고 다음에 다시 시도한다. (None은 성공으로 본다 — 값을 안 돌려주는 예전 가짜 전송 호환)"""
    if await discord_notify.send_webhook_notification(session, message) is False:
        raise RuntimeError("웹훅 전송 실패")


def _kst_day_range_utc(day) -> tuple[str, str]:
    """한국시간 하루(day)의 [시작, 끝)을 UTC ISO 문자열로."""
    start_kst = datetime.combine(day, datetime.min.time(), tzinfo=_KST)
    end_kst = start_kst + timedelta(days=1)
    return start_kst.astimezone(timezone.utc).isoformat(), end_kst.astimezone(timezone.utc).isoformat()


def _select_report_rows(test: bool, until: str | None) -> tuple[list[dict], bool]:
    """리포트에 담을 다운로드 이력과, 어제 기록으로 대체했는지(테스트 발송에서만).

    자동 발송은 "지난 발송 기준 시각 ~ 묶음의 끝(until)"의 이력 중 아직 알리지 않은 회차다(기준 시각이 없으면 담을 것이 없다 — 옛 이력이 몰려 나가지 않게).
    테스트 발송은 그 누적 로직을 아예 안 쓴다 — 오늘(한국시간) 다운로드한 것만 보내고, 오늘 게 없으면 어제 것만 보낸다. 전체 이력이 몰려서 나오는 걸 막기 위해 날짜 하루 단위로 딱 끊는다."""
    if not test:
        since = repository.get_setting(_SETTING_KEY_REPORT_LAST_SENT_AT)
        if not since:
            return [], False
        return report_seen.reportable_rows(repository.list_episode_history_window(since, until)), False
    today = datetime.now(_KST).date()
    rows = repository.list_episode_history_between(*_kst_day_range_utc(today))
    if rows:
        return rows, False
    rows = repository.list_episode_history_between(*_kst_day_range_utc(today - timedelta(days=1)))
    return rows, bool(rows)


async def _resolve_reader_urls(session: aiohttp.ClientSession, settings, success_rows: list[dict]) -> dict[str, str]:
    """받은 작품의 웹툰 뷰어 바로가기 링크(뷰어 서버가 설정돼 있을 때만). 키: 네이버는 제목, 카카오는 "kakao:제목".
    웹툰서버는 실제 디스크 폴더명 기준으로 매칭하는데, 폴더를 만들 때는 ':' 같은 금지문자를 치환해서 저장한다 — 네이버는 전각 문자로
    (예: "제목 : 부제" → "제목 ： 부제"), 카카오는 밑줄 규칙으로. 원본 제목을 그대로 조회하면 문자가 안 맞아 실패한 사례가 있어서
    폴더명 생성과 같은 치환을 거쳐 조회한다."""
    webtoon_server_url = repository.get_setting(_SETTING_KEY_WEBTOON_SERVER_URL) or ""
    urls: dict[str, str] = {}
    if not webtoon_server_url:
        return urls
    missing: list[str] = []  # 링크를 못 찾은 작품(표시 이름)
    looked_up = 0
    for platform, folder_name, key_prefix in (("naver", remove_forbidden_str, ""), ("kakao", remove_forbidden_str_kakao, "kakao:")):
        for title in sorted({r["title_name"] for r in success_rows if (r.get("platform") or "naver") == platform}):
            looked_up += 1
            url = await webtoon_server_client.fetch_reader_url(session, webtoon_server_url, folder_name(title), settings.request_timeout_seconds)
            if url:
                urls[f"{key_prefix}{title}"] = url
            else:
                missing.append(f"[카카오] {title}" if platform == "kakao" else title)
    if looked_up:  # 실행 이력("웹툰 서버 연동")에 이번 리포트의 링크 조회 결과를 한 건으로 남긴다
        lines = [f"다운로드 리포트 — 웹툰 서버에서 바로가기 링크를 조회했습니다 ({looked_up}개 작품: 성공 {looked_up - len(missing)}, 실패 {len(missing)})"]
        lines += [f"- {name}: 링크를 찾지 못함" for name in missing[:_MAX_LINK_LINES]]
        if len(missing) > _MAX_LINK_LINES:
            lines.append(f"… 외 {len(missing) - _MAX_LINK_LINES}개 작품")
        job_status.record_event("viewer_server", lines, success=not missing)
    return urls


async def _send_message(
    session: aiohttp.ClientSession, settings, rows: list[dict], unregistered_new_episodes: list, kakao_new_episodes: list, used_fallback: bool,
    new_titles: list, kakao_new_titles: list, stalled: list[dict], events: list,
) -> None:
    """리포트 메시지를 만들어(받은 작품의 뷰어 링크 포함) 디스코드로 보낸다. 실패하면 예외가 그대로 올라간다."""
    success_rows = [r for r in rows if r["status"] == "success"]
    failed_rows = [r for r in rows if r["status"] == "failed"]
    reader_urls = await _resolve_reader_urls(session, settings, success_rows)
    message = build_report_message(
        success_rows, failed_rows, reader_urls, unregistered_new_episodes, repository.get_setting("app_public_base_url") or "", kakao_new_episodes,
        new_titles=new_titles, kakao_new_titles=kakao_new_titles, stalled=stalled, events=events,
    )
    if used_fallback:
        message = "🧪 **[테스트 발송 — 오늘 기록 없어 어제 기록으로 대체됨]**\n" + message
    await _send_or_raise(session, message)


async def _run_report(*, test: bool, until: str | None = None, now: datetime | None = None, slot: str = "report") -> bool:
    """리포트 한 통을 만들어 보낸다(test: 테스트 발송, 아니면 until까지의 묶음 발송). 다시 시도해야 하는 실패(메시지를 못 보냄)면 False.
    메시지가 이미 나간 뒤의 오류(기록 저장 등)는 같은 메시지를 또 보내지 않도록 True로 돌려준다(기록이 안 남아서 이력이 다음 리포트에 한 번 더 나올 수는 있다).
    slot: 로그를 남기고 끝낼 상태 칸(칸의 시작은 부른 쪽이 한다)."""
    now = now or datetime.now(timezone.utc)
    settings = get_settings()
    rows, used_fallback = _select_report_rows(test, until)
    attach_list_alert = test or list_alert.should_attach(now)  # 웹툰 전체목록 알림은 테스트 발송이거나 오늘 얹을 차례인 리포트에만
    attach_stalled = test or stalled_episodes.SCHEDULE.should_attach(now)  # 회차가 늘지 않는 작품 알림도 같은 식(각자 하루 한 번)
    attach_events = (test and kakao_events.SCHEDULE.is_enabled()) or kakao_events.SCHEDULE.should_attach(now)  # 카카오 웹툰 이벤트도 같은 식
    delivered = False  # 메시지가 실제로 나갔는가
    events = None  # 리포트에 얹은 카카오 웹툰 이벤트(확인하지 않았으면 None)

    try:
        async with aiohttp.ClientSession() as session:
            naver_new, kakao_new, unregistered_new_episodes, kakao_new_episodes = [], [], [], []
            if attach_list_alert:
                naver_new, kakao_new = await collect_new_title_section(session, settings, force_test=test)
                unregistered_new_episodes, kakao_new_episodes = await collect_new_episode_sections(session, settings, force_test=test, job=slot)
            # 자동 발송은 받은 이력이 있을 때만 보낸다(웹툰 전체목록 알림은 이력과 함께만). 테스트 발송은 알림만 있어도 보낸다.
            stalled = stalled_episodes.due(now) if attach_stalled else []
            events, events_complete = None, False
            if attach_events and (rows or test):  # 리포트가 안 나가는 회차에는 조회하지 않는다(단독 발송이 맡는다)
                events, events_complete = await _collect_events_for_report(session, settings, test=test, now=now, slot=slot)
            has_list_alert = bool(naver_new or kakao_new or unregistered_new_episodes or kakao_new_episodes or stalled or events)
            if not rows and (not test or not has_list_alert):
                job_status.log_line(slot, "발송할 내용 없음 (다운로드 기록도, 새 에피소드도 없음)")
                if not test:
                    repository.set_setting(_SETTING_KEY_REPORT_LAST_SENT_AT, until)
                job_status.finish(slot, success=True)
                return True

            await _send_message(session, settings, rows, unregistered_new_episodes, kakao_new_episodes, used_fallback, naver_new, kakao_new, stalled, events or [])
            delivered = True
            if not test:
                # 전송이 성공한 뒤에만 기록(실패하면 다음에 다시 시도)
                report_seen.remember(unregistered_new_episodes, kakao_new_episodes)
                report_seen.remember_new(naver_new, kakao_new)
                report_seen.remember_rows(rows)
                if attach_list_alert:
                    list_alert.mark_done(now)  # 얹을 차례였으면(알릴 것이 없었어도) 오늘은 확인한 것
                if attach_stalled:
                    stalled_episodes.mark_notified([item["title_id"] for item in stalled])
                    stalled_episodes.SCHEDULE.mark_done(now)
                if events is not None:
                    kakao_events.remember(events)
                    await _record_events(kakao_notices.event_outcome(len(events), events_complete, "다운로드 리포트에 실어 보냈습니다", events=events), now)
                    _close_event_day(now, events_complete, slot)

        if not test:
            repository.set_setting(_SETTING_KEY_REPORT_LAST_SENT_AT, until)
            await _flush_held_notices(now)
        _log_contents(slot, report_log_lines(
            rows=rows, naver_new=naver_new, kakao_new=kakao_new, naver_episodes=unregistered_new_episodes, kakao_episodes=kakao_new_episodes, stalled=stalled,
        ))
        job_status.log_line(slot, f"리포트 발송 완료 (성공 {sum(1 for r in rows if r['status'] == 'success')}건, 실패 {sum(1 for r in rows if r['status'] == 'failed')}건)")
        job_status.finish(slot, success=True)
        return True
    except Exception as e:
        log.error("리포트 발송 중 예외: %s", e)
        job_status.log_line(slot, f"오류: {e}")
        if events and not test and not delivered:
            await _record_events(kakao_notices.event_failure(str(e)), now)
        job_status.finish(slot, success=False)
        return delivered
