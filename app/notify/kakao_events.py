"""카카오페이지 웹툰 이벤트 알림 — 이벤트 화면 "웹툰" 탭의 배너를 웹툰 전체목록/구독/구독해제 작품과 대조해서 새로 맞은 것을 디스코드로 알린다.

- 대조: 작품 모음으로 가는 배너는 작품 번호로, 별도 이벤트 페이지(hash_uid)로 가는 배너는 배너 제목이 작품 제목과 같을 때만(공백/전각 차이는 무시).
  "제외됨" 작품과 제목에 "단행본"이 있는 작품은 뺀다.
- 작품 모음 조회 결과는 그날만 기억한다(나중에 추가된 작품을 놓치지 않게, 빈 목록은 기억하지 않는다). 못 받은 모음이 있으면 "빠짐없이 확인하지 못했다"고 알려 다시 시도하게 한다.
- 한 번만: (배너 주소, 문구, 작품)마다 한 번. 문구가 바뀌면 새 이벤트다. 전송에 성공한 뒤에만 기록한다(호출부 책임 — remember).
- 언제: SCHEDULE(app/core/daily_schedule.py). 메시지 모양은 scheduler/report_message.py, 보내는 일은 scheduler/report_job.py.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import aiohttp

from app import repository
from app.sites.kakao import kakao_api
from app.catalog import kakao_catalog
from app.core.daily_schedule import DailySchedule, today
from app.core.file_utils import title_key
from app.core.json_setting import JsonSetting
from app.sites.kakao.kakao_filters import is_excluded_title

SETTING_ENABLED = "kakao_event_alert_enabled"  # 꺼져 있으면 "0"(기본 켜짐)
SETTING_STATE = "kakao_event_alert_state"  # {"sent": [알린 키], "series": {작품 모음 주소: [series_id]}, "series_day": 그 모음을 받은 날(한국시간)}
MAX_SENT = 5000
MAX_DAILY_TRIES = 4  # 작품 모음을 못 받았을 때 하루에 확인하는 횟수(처음 + 재확인)
_SERIES_LIST_PATH = "/landing/series/list"
_EVENT_PAGE_PATH = "/webview/event"

_state = JsonSetting(SETTING_STATE, lambda: {"sent": [], "series": {}, "series_day": "", "incomplete_day": "", "incomplete_count": 0})


@dataclass(frozen=True)
class Event:
    key: str  # 알림을 한 번만 보내기 위한 식별값
    status: str  # "구독중" | "구독해제" | "미구독"
    title: str  # 작품 제목
    event_title: str  # 배너 제목
    caption: str  # 배너 문구
    url: str


def is_enabled() -> bool:
    return repository.get_setting(SETTING_ENABLED) != "0"


def set_enabled(enabled: bool) -> None:
    repository.set_setting(SETTING_ENABLED, "1" if enabled else "0")


SCHEDULE = DailySchedule(
    "kakao_event_alert_done_date", "kakao_event_alert_retry_at",
    lambda: is_enabled() and repository.get_setting("kakao_webtoons_enabled") == "1",
)


def note_incomplete(now: datetime) -> bool:
    """이번 확인에서 못 받은 작품 모음이 있었다고 기록하고, 오늘 다시 확인해도 되는지 돌려준다(계속 실패하는 모음 때문에 하루 종일 되풀이하지 않게)."""
    day = today(now).isoformat()

    def _count(state: dict) -> None:
        state["incomplete_count"] = state["incomplete_count"] + 1 if state["incomplete_day"] == day else 1
        state["incomplete_day"] = day

    return _state.edit(_count)["incomplete_count"] < MAX_DAILY_TRIES


def _target_titles() -> dict[int, tuple[str, str]]:
    """알림 대상 작품 — {series_id: (상태, 제목)}. 웹툰 전체목록 + 구독/구독해제 기록(완결해서 목록에서 빠진 것 포함)에서 제외됨을 뺀 것."""
    catalog, _ = kakao_catalog.snapshot()
    if not catalog:
        raise RuntimeError("카카오 웹툰 전체목록이 아직 없습니다")
    targets = {item["title_id"]: ("미구독", item["title_name"]) for item in catalog}
    labels = {repository.STATUS_ACTIVE: "구독중", repository.STATUS_UNSUBSCRIBED: "구독해제"}
    for series_id, record in repository.get_kakao_webtoons_map().items():
        if record["status"] == repository.STATUS_EXCLUDED:
            targets.pop(series_id, None)
        elif not is_excluded_title(record["title"]):
            targets[series_id] = (labels.get(record["status"], "미구독"), record["title"])
    return targets


async def _match_banner(
    session: aiohttp.ClientSession, banner: dict, targets: dict, ids_by_title: dict, series_cache: dict, timeout_seconds: int,
) -> tuple[str, list[int]] | None:
    """배너 하나 → (바로가기 주소, 맞은 series_id들). 다룰 수 없는 배너(리캡 등)는 빈 목록, 작품 목록을 못 받았으면 None."""
    scheme = urlsplit(banner.get("scheme") or "")
    query = parse_qs(scheme.query)
    if scheme.path == _SERIES_LIST_PATH and "reference" in query:
        reference = query["reference"][0]
        series_ids = series_cache.get(reference)
        if series_ids is None:
            series_ids = await kakao_api.fetch_landing_series_ids(session, reference, timeout_seconds)
            if series_ids is None:
                return None
            if series_ids:
                series_cache[reference] = series_ids
        return f"https://page.kakao.com/landing/series/list/{reference}/", [i for i in series_ids if i in targets]
    if scheme.path == _EVENT_PAGE_PATH and "hash_uid" in query:
        return f"https://page.kakao.com/event/{query['hash_uid'][0]}", ids_by_title.get(title_key(banner.get("title") or ""), [])
    return "", []


async def collect(
    session: aiohttp.ClientSession, timeout_seconds: int, *, now: datetime | None = None, include_seen: bool = False,
) -> tuple[list[Event], bool]:
    """(지금 진행 중인 이벤트 중 대상 작품의 것, 빠짐없이 확인했는가). include_seen이 아니면 아직 안 알린 것만. 이벤트 목록이나 웹툰 전체목록이 없으면 RuntimeError."""
    targets = await asyncio.to_thread(_target_titles)
    banners = await kakao_api.fetch_webtoon_events(session, timeout_seconds)
    if banners is None:
        raise RuntimeError("카카오 이벤트 목록을 받지 못했습니다")
    ids_by_title: dict[str, list[int]] = {}
    for series_id, (_, title) in targets.items():
        ids_by_title.setdefault(title_key(title), []).append(series_id)
    state = await asyncio.to_thread(_state.load)
    sent = set(state["sent"])
    day = today(now or datetime.now(timezone.utc)).isoformat()
    series_cache = dict(state["series"]) if state["series_day"] == day else {}
    events: list[Event] = []
    complete = True
    for banner in banners:
        matched = await _match_banner(session, banner, targets, ids_by_title, series_cache, timeout_seconds)
        if matched is None:
            complete = False
            continue
        url, series_ids = matched
        for series_id in series_ids:
            caption = banner.get("caption") or ""
            key = f"{banner['scheme']}|{caption}|{series_id}"
            if include_seen or key not in sent:
                status, title = targets[series_id]
                events.append(Event(key, status, title, banner.get("title") or "", caption, url))
    listed = {reference for banner in banners for reference in parse_qs(urlsplit(banner.get("scheme") or "").query).get("reference", [])}
    await asyncio.to_thread(_state.update, series_day=day, series={reference: ids for reference, ids in series_cache.items() if reference in listed})  # 끝난 이벤트의 것은 버린다
    return events, complete


def remember(events: list[Event]) -> None:
    """알린 이벤트를 기록한다(오래된 것부터 잊음)."""
    keys = [event.key for event in events]
    _state.edit(lambda state: state.update(sent=(state["sent"] + keys)[-MAX_SENT:]))
