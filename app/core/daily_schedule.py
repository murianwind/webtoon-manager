""""하루(한국시간) 한 번" 알림이 언제 나가는지의 공용 규칙 — 회차가 늘지 않는 웹툰 알림(stalled_episodes)과 카카오 웹툰 이벤트 알림(kakao_events)이 같이 쓴다.

- 다운로드 리포트에 얹기: 발송하지 않는 시간이 있으면 그날 가장 빠른 종료 시각 이후 첫 리포트에, 없으면 그날 첫 리포트에.
- 단독 발송: 리포트에 못 얹힌 날. 시각은 웹툰 전체목록 알림과 같은 규칙(list_alert.plan: 정해 둔 발송 시각, 없으면 발송하지 않는 시간이 끝난 뒤 30분, 둘 다 없으면 오전 7시).
"""
from datetime import date, datetime, timedelta
from typing import Callable
from zoneinfo import ZoneInfo

from app import repository
from app.notify import discord_config, list_alert, report_dispatch

RETRY_MINUTES = 10  # 단독 전송이 실패하면 이만큼 뒤에 다시 시도한다

_KST = ZoneInfo("Asia/Seoul")


def today(now: datetime) -> date:
    return now.astimezone(_KST).date()


def _minute_of_day(now: datetime) -> int:
    local = now.astimezone(_KST)
    return local.hour * 60 + local.minute


class DailySchedule:
    def __init__(self, done_key: str, retry_key: str, is_enabled: Callable[[], bool]) -> None:
        """done_key: 마지막으로 처리한 날을 담는 설정 키. retry_key: 실패 뒤 다시 시도할 수 있게 되는 시각(UTC ISO) 설정 키. is_enabled: 이 알림이 켜져 있는가."""
        self.done_key = done_key
        self.retry_key = retry_key
        self.is_enabled = is_enabled

    def is_done(self, now: datetime) -> bool:
        return repository.get_setting(self.done_key) == today(now).isoformat()

    def mark_done(self, now: datetime) -> None:
        repository.set_setting(self.done_key, today(now).isoformat())

    def note_failure(self, now: datetime) -> None:
        """단독 전송이 실패했다 — RETRY_MINUTES 뒤에 다시 시도한다(그날은 아직 한 것이 아니다)."""
        repository.set_setting(self.retry_key, (now + timedelta(minutes=RETRY_MINUTES)).isoformat())

    def _retry_blocked(self, now: datetime) -> bool:
        value = repository.get_setting(self.retry_key)
        return bool(value) and now < datetime.fromisoformat(value)

    def should_attach(self, now: datetime) -> bool:
        """지금 나가는 다운로드 리포트에 얹어도 되는가 — 켜져 있고 오늘 아직 안 했고, 발송하지 않는 시간이 있으면 그날 가장 빠른 종료 시각 이후(끝나는 구간이 없는 날은 언제든)."""
        if not self.is_enabled() or self.is_done(now):
            return False
        if not report_dispatch.get_quiet_hours():
            return True
        ends = report_dispatch.quiet_end_minutes(now.astimezone(_KST).weekday())
        return not ends or _minute_of_day(now) >= min(ends)

    def standalone_due(self, now: datetime) -> bool:
        """이 알림만 따로 보낼 때가 됐는가 — 켜져 있고 오늘 아직 안 했고, 디스코드가 있고 발송하지 않는 시간이 아니고 재시도 대기 중이 아니며, 기준 시각이 지났을 때."""
        if not self.is_enabled() or self.is_done(now) or not discord_config.get_webhook_url() or report_dispatch.is_quiet(now) or self._retry_blocked(now):
            return False
        current = list_alert.plan(now)
        if current.anchor_minute is None:
            return False
        wait = list_alert.FALLBACK_MINUTES if current.mode == "quiet" else 0
        return _minute_of_day(now) >= current.anchor_minute + wait
