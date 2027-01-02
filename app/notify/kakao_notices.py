"""카카오 선물 받기·이벤트 알림의 결과를 남기는 곳 — 실행 이력과 디스코드 알림.

보내는 것: 받은 선물 목록, "없음", "실패". 새 이벤트 목록은 리포트 작업이 보낸다(그 작업은 발송하지 않는 시간에는 돌지 않는다).
- 버튼으로 실행하면 바로 보낸다.
- 자동 실행은 발송하지 않는 시간이면 보관했다가, 그 뒤 첫 다운로드 리포트를 보낼 때 함께 보낸다(FALLBACK_MINUTES 안에 리포트가 없으면 따로).
  그 외의 시간에는 바로 보내되 같은 실패 사유와 "없음"은 하루(한국시간) 한 번만 보낸다.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app import repository
from app.core import daily_schedule, job_outcome, job_status
from app.notify import discord_config, discord_notify, list_alert, report_dispatch
from app.core.json_setting import JsonSetting

GIFT = "kakao_gift"  # 실행 이력의 작업 이름
EVENT = "kakao_event"
NONE = "none"
FAILED = "failed"

_MESSAGES = {
    (GIFT, NONE): "🎁 카카오 선물: 받을 선물이 없습니다",
    (GIFT, FAILED): "⚠️ 카카오 선물 받기 실패",
    (EVENT, NONE): "🎁 카카오 웹툰 이벤트: 새 이벤트가 없습니다",
    (EVENT, FAILED): "⚠️ 카카오 웹툰 이벤트 알림 실패",
}


@dataclass(frozen=True)
class Outcome:
    lines: list[str]  # 실행 이력에 남길 줄. 마지막 줄이 요약이다
    kind: str | None = None  # 안내가 필요하면 NONE/FAILED
    detail: str = ""  # 실패 사유
    delivered: bool = False  # 받은 선물이나 보낸 이벤트가 있었는가
    gifts: tuple[str, ...] = ()  # 받은 선물 알림에 넣을 줄

    @property
    def success(self) -> bool:
        return self.kind != FAILED


def gift_failure(reason: str) -> Outcome:
    return Outcome([f"선물 받기 실패: {reason}"], FAILED, reason)


def gift_outcome(claimed: list, problems: list[str]) -> Outcome:
    """받은 선물(claimed)과 받지 못한 이유(problems, "제목: 사유")를 이력에 남길 모양으로."""
    if not claimed and not problems:
        return Outcome(["구독 중인 작품에 받을 선물이 없습니다"], NONE)
    lines = [f"[{gift.title}] 선물 {gift.count}장을 받았습니다" for gift in claimed] + problems
    lines.append(f"선물 받기 완료 — 받음 {len(claimed)}건 / 실패 {len(problems)}건")
    return Outcome(lines, FAILED if problems else None, ", ".join(problems), delivered=bool(claimed),
                   gifts=tuple(f"• {gift.title} · {gift.count}장" for gift in claimed))


def event_failure(reason: str) -> Outcome:
    return Outcome([f"이벤트 알림 실패: {reason}"], FAILED, reason)


def event_content_lines(events: list) -> list[str]:
    """보낸 이벤트(kakao_events.Event) 한 건에 한 줄 — 실행 이력에서 무엇을 보냈는지 알 수 있게."""
    return [
        f"{job_outcome.CONTENT_MARK}[{e.status}] {e.title}{'' if e.event_title == e.title else f' · {e.event_title}'} · {e.caption}"
        for e in events
    ]


def event_outcome(count: int, complete: bool, sent_how: str = "이벤트 알림 발송 완료", events: list = ()) -> Outcome:
    """보낸 이벤트 수와 빠짐없이 확인했는지를 이력에 남길 모양으로."""
    partial = [] if complete else ["일부 작품 모음을 받지 못했습니다"]
    if count:
        return Outcome([*partial, *event_content_lines(events), f"{sent_how} ({count}건)"], delivered=True)
    if complete:
        return Outcome(["새 이벤트가 없습니다"], NONE)
    return Outcome(partial, FAILED, partial[0])


def gift_message(gifts) -> str:
    return "\n".join([f"🎁 카카오 선물 {len(gifts)}건을 받았습니다:", *gifts])


# 보관 중인 알림: {작업 이름: {"gifts": [...], "failed": [사유, ...], "none": bool}, "ready_at": 시간이 끝난 것을 처음 본 시각, "retry_at": 다시 보낼 시각, "send_failures": 연달아 실패한 횟수}
_PENDING = JsonSetting("kakao_pending_notices")
_JOBS = (GIFT, EVENT)


def _failure_message(job: str, reason: str) -> str:
    return _MESSAGES[(job, FAILED)] + (f": {reason}" if reason else "")


def _sent_key(job: str, kind: str) -> str:
    return f"kakao_notice_date:{job}:{kind}"


_FAILED_SENT = {job: JsonSetting(_sent_key(job, FAILED)) for job in _JOBS}  # {"date": 한국시간 날짜, "reasons": [그날 보낸 실패 사유]}


def _failure_sent(job: str, reason: str, today: str) -> bool:
    data = _FAILED_SENT[job].load()
    return data.get("date") == today and reason in data.get("reasons", [])


def _note_failure_sent(job: str, reason: str, today: str) -> None:
    def change(data: dict) -> None:
        if data.get("date") != today:
            data.clear()
            data.update(date=today, reasons=[])
        data["reasons"].append(reason)

    _FAILED_SENT[job].edit(change)


def _part(data: dict, job: str) -> dict:
    return data.setdefault(job, {"gifts": [], "failed": [], "none": False})


def _hold(job: str, outcome: Outcome) -> None:
    def change(data: dict) -> None:
        part = _part(data, job)
        part["gifts"] += outcome.gifts
        if outcome.kind == FAILED and outcome.detail not in part["failed"]:
            part["failed"].append(outcome.detail)
        if outcome.kind == NONE and not part["gifts"]:
            part["none"] = True
        if outcome.delivered:
            part["none"] = False

    _PENDING.edit(change)


def _drop_pending_none(job: str) -> None:
    _PENDING.edit(lambda data: data[job].update(none=False) if job in data else None)


async def _send(session, message: str) -> bool:
    return await discord_notify.send_webhook_notification(session, message) is not False


async def _send_gifts(session, gifts) -> bool:
    if await _send(session, gift_message(gifts)):
        return True
    job_status.log_download("선물 받기 알림을 보내지 못했습니다(웹훅 없음/전송 실패)")
    return False


async def tell(session, job: str, outcome: Outcome, *, manual: bool, now: datetime | None = None) -> None:
    """실행 한 번의 결과를 디스코드로 알린다. 받은 것/보낸 것이 있었던 날은 그 뒤의 자동 확인에서 "없다"고 하지 않는다."""
    now = now or datetime.now(timezone.utc)
    today = daily_schedule.today(now).isoformat()
    if outcome.delivered:
        repository.set_setting(_sent_key(job, NONE), today)
        _drop_pending_none(job)
    if not manual and report_dispatch.is_quiet(now):
        if (outcome.gifts or outcome.kind) and discord_config.get_webhook_url():
            _hold(job, outcome)
        return
    if outcome.gifts:
        await _send_gifts(session, outcome.gifts)
    if outcome.kind == FAILED:
        if manual or not _failure_sent(job, outcome.detail, today):
            if await _send(session, _failure_message(job, outcome.detail)) and not manual:
                _note_failure_sent(job, outcome.detail, today)
    elif outcome.kind == NONE:
        if manual or repository.get_setting(_sent_key(job, NONE)) != today:
            if await _send(session, _MESSAGES[(job, NONE)]) and not manual:
                repository.set_setting(_sent_key(job, NONE), today)


async def flush(session, now: datetime | None = None) -> None:
    """보관한 알림을 보낸다. 보내지 못한 것은 남겨 두고 RETRY_MINUTES 뒤에 다시 시도하며, 리포트와 같은 횟수(MAX_SEND_ATTEMPTS)만큼 실패하면 버린다."""
    now = now or datetime.now(timezone.utc)
    pending = _PENDING.load()
    if not pending or report_dispatch.is_quiet(now) or not discord_config.get_webhook_url():
        return
    today = daily_schedule.today(now).isoformat()
    failed_to_send = False
    for job in _JOBS:
        part = pending.get(job)
        if not part:
            continue
        gifts, sent_reasons, none_done = part["gifts"], [], False
        if gifts and not await _send_gifts(session, gifts):
            gifts, failed_to_send = [], True
        for reason in part["failed"]:
            if _failure_sent(job, reason, today):
                sent_reasons.append(reason)
            elif await _send(session, _failure_message(job, reason)):
                _note_failure_sent(job, reason, today)
                sent_reasons.append(reason)
            else:
                failed_to_send = True
        if part["none"]:
            if part["gifts"] or repository.get_setting(_sent_key(job, NONE)) == today:
                none_done = True
            elif await _send(session, _MESSAGES[(job, NONE)]):
                repository.set_setting(_sent_key(job, NONE), today)
                none_done = True
            else:
                failed_to_send = True

        def remove(data: dict, job=job, count=len(gifts), reasons=sent_reasons, none_done=none_done) -> None:
            # 보내는 동안 새로 보관된 것은 남긴다
            current = _part(data, job)
            del current["gifts"][:count]
            current["failed"] = [r for r in current["failed"] if r not in reasons]
            if none_done:
                current["none"] = False
            if not (current["gifts"] or current["failed"] or current["none"]):
                del data[job]

        _PENDING.edit(remove)

    def finish(data: dict) -> None:
        if not any(job in data for job in _JOBS):
            data.clear()
        elif not failed_to_send:
            data.pop("retry_at", None)
            data.pop("send_failures", None)
        elif data.get("send_failures", 0) + 1 >= report_dispatch.MAX_SEND_ATTEMPTS:
            job_status.log_download(f"카카오 알림 전송을 {report_dispatch.MAX_SEND_ATTEMPTS}번 시도했지만 실패해 건너뜁니다")
            data.clear()
        else:
            data["send_failures"] = data.get("send_failures", 0) + 1
            data["retry_at"] = (now + timedelta(minutes=daily_schedule.RETRY_MINUTES)).isoformat()

    _PENDING.edit(finish)


async def flush_if_due(session, now: datetime) -> None:
    """리포트에 못 얹힌 보관 알림 — 발송하지 않는 시간이 끝난 것을 처음 본 뒤 FALLBACK_MINUTES가 지나면 따로 보낸다(1분 확인이 부른다).
    전송이 실패한 적이 있으면 그 대기 대신 retry_at만 본다."""
    pending = _PENDING.load()
    if not any(job in pending for job in _JOBS):
        return
    if report_dispatch.is_quiet(now):
        _PENDING.edit(lambda data: [data.pop(key, None) for key in ("ready_at", "retry_at", "send_failures")])
        return
    retry_at = pending.get("retry_at")
    if retry_at:
        if now >= datetime.fromisoformat(retry_at):
            await flush(session, now)
        return
    ready_at = pending.get("ready_at")
    if ready_at is None:
        _PENDING.update(ready_at=now.isoformat())
    elif now - datetime.fromisoformat(ready_at) >= timedelta(minutes=list_alert.FALLBACK_MINUTES):
        await flush(session, now)


async def record_automatic(session, job: str, outcome: Outcome, trigger: str, now: datetime | None = None) -> None:
    """자동 실행 한 번의 결과 — 실행 이력 한 건을 남기고, 필요하면 알린다."""
    job_status.record_event(job, outcome.lines, outcome.success, trigger)
    await tell(session, job, outcome, manual=False, now=now)
