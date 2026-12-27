"""카카오 선물 받기·이벤트 알림의 결과를 남기는 곳 — 실행 이력과, 받은 것/새 이벤트가 없을 때·실패했을 때의 디스코드 안내.

성공 알림(받은 선물 목록, 새 이벤트 목록)은 각 작업이 보낸다. 여기서 보내는 "없음/실패" 안내는 버튼으로 실행하면 매번, 자동 실행이면 종류별로 하루(한국시간) 한 번이고
발송하지 않는 시간에는 보내지 않는다(그 뒤 첫 시도에 보낸다).
"""
from dataclasses import dataclass
from datetime import datetime, timezone

from app import daily_schedule, discord_notify, job_status, report_dispatch, repository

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
    return Outcome(lines, FAILED if problems else None, ", ".join(problems), delivered=bool(claimed))


def event_failure(reason: str) -> Outcome:
    return Outcome([f"이벤트 알림 실패: {reason}"], FAILED, reason)


def event_outcome(count: int, complete: bool, sent_how: str = "이벤트 알림 발송 완료") -> Outcome:
    """보낸 이벤트 수와 빠짐없이 확인했는지를 이력에 남길 모양으로."""
    partial = [] if complete else ["일부 작품 모음을 받지 못했습니다"]
    if count:
        return Outcome([*partial, f"{sent_how} ({count}건)"], delivered=True)
    if complete:
        return Outcome(["새 이벤트가 없습니다"], NONE)
    return Outcome(partial, FAILED, partial[0])


def _sent_key(job: str, kind: str) -> str:
    return f"kakao_notice_date:{job}:{kind}"


async def tell(session, job: str, outcome: Outcome, *, manual: bool, now: datetime | None = None) -> None:
    """"없음/실패"를 디스코드로 알린다. 받은 것/보낸 것이 있었던 날은 그 뒤의 자동 확인에서 "없다"고 하지 않는다."""
    now = now or datetime.now(timezone.utc)
    today = daily_schedule.today(now).isoformat()
    if outcome.delivered:
        repository.set_setting(_sent_key(job, NONE), today)
    if outcome.kind is None:
        return
    sent_key = _sent_key(job, outcome.kind)
    if not manual and (report_dispatch.is_quiet(now) or repository.get_setting(sent_key) == today):
        return
    message = _MESSAGES[(job, outcome.kind)] + (f": {outcome.detail}" if outcome.detail else "")
    if await discord_notify.send_webhook_notification(session, message) and not manual:
        repository.set_setting(sent_key, today)


async def record_automatic(session, job: str, outcome: Outcome, trigger: str, now: datetime | None = None) -> None:
    """자동 실행 한 번의 결과 — 실행 이력 한 건을 남기고, 필요하면 안내한다."""
    job_status.record_event(job, outcome.lines, outcome.success, trigger)
    await tell(session, job, outcome, manual=False, now=now)
