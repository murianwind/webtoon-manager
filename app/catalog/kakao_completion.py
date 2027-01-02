"""소식 공지 제목으로 카카오 작품의 완결을 알아낸다.

작품 정보의 연재 상태(on_issue)나 요일 목록에는 완결이 반영되지 않았는데 소식에는 "작품 완결 안내"가 올라온 작품이 있다(실제 예: 던전 리셋,
소마신화전기 완전판). 그래서 공지 **제목**을 최신 것부터 보고, 완결 안내를 먼저 만나면 완결로, 그보다 새로운 "새 시즌 연재/재개" 안내를 먼저 만나면
완결이 아닌 것으로 본다. 시즌·파트·몇 부의 완결이나 "완결 예정"은 작품 완결이 아니다. 본문은 보지 않는다(예고 문장 때문에 잘못 판단하지 않도록).
작품마다 일주일에 한 번만 묻고, 조회에 실패하면 이전 결과를 그대로 두고 하루 뒤에 다시 묻는다.
저장 형태: {작품 번호(문자열): {completed, at, failed}}

공지와 별개로, 작품 정보의 연재 상태가 완결인 작품도 기록해 화면에 "완결"로 보여 준다(받을 회차가 남아 있어도). 추적 중인 작품(제외됨은 빼고)은
목록을 새로 받은 뒤 공지와 같은 주기로 확인하고, 다운로드/상태 확인에서 읽은 값도 바로 반영한다. DB의 is_finished는 "완결이고 다 받음"(알림
기준)이라 화면 표시에는 모자란다. 저장 형태: {작품 번호(문자열): true}, 확인 시각은 {작품 번호(문자열): {at, failed}}
"""
import asyncio
import logging
import re
import time

from app import repository
from app.catalog import kakao_status
from app.core.json_setting import JsonSetting

log = logging.getLogger(__name__)

PAUSE_SECONDS = 0.3  # 작품 사이에 쉬는 시간
RETRY_DAYS = 7
ERROR_RETRY_DAYS = 1

_LOOKUP = JsonSetting("kakao_notice_completion")
_SERIES = JsonSetting("kakao_series_finished")
_CHECKED = JsonSetting("kakao_series_checked")
_COMPLETE = re.compile(r"완결|최종화|연재\s*종료")
_WHOLE = re.compile(r"(전체|작품|최종\s*시즌|마지막\s*시즌)\s*완결")
_PARTIAL = re.compile(r"(시즌|season|파트|part)\s*\d*\s*(완결|최종화|연재\s*종료)|\d+\s*(부|화|권|장)\s*완결", re.IGNORECASE)
_NOT_YET = re.compile(r"(완결|최종화|연재\s*종료)\s*(예정|관련)")  # 예고나 안내는 아직 완결이 아니다
_RESUME = re.compile(r"연재\s*재개|새\s*시즌|시즌\s*\d+.*(연재|재개|복귀)")
_tasks: set[asyncio.Task] = set()


def judge(notices: list[dict], series_title: str) -> bool:
    """공지 목록(각 항목의 title, create_dt)으로 완결인지 판단한다."""
    for notice in sorted(notices, key=lambda n: str(n.get("create_dt") or ""), reverse=True):
        title = str(notice.get("title") or "")
        if series_title:
            title = title.replace(series_title, " ")  # 작품 이름에 든 "완결"/"시즌"은 공지 내용이 아니다
        if _NOT_YET.search(title):
            continue
        if _WHOLE.search(title):
            return True
        if _COMPLETE.search(title) and not _PARTIAL.search(title):
            return True
        if _RESUME.search(title) and not _COMPLETE.search(title):
            return False
    return False


def completed_ids() -> set[int]:
    return {int(series_id) for series_id, entry in _LOOKUP.load().items() if entry.get("completed")}


def record_series_finished(series_id: int, finished: bool) -> None:
    """방금 읽은 작품 정보의 완결 여부를 기록한다(연재 중으로 돌아왔으면 지운다). 화면 표시와, 뷰어가 없을 때 구독해제 완결작을 전부 옮기고 대상을 삭제하는 판단에 쓴다."""
    key = str(series_id)
    if finished != (key in _SERIES.load()):
        _SERIES.edit(lambda data: data.update({key: True}) if finished else data.pop(key, None))


def series_finished_ids() -> set[int]:
    return {int(series_id) for series_id in _SERIES.load()}


def forget_series(series_id: int) -> None:
    """기록과 확인 시각을 지운다(다시 구독할 때) — 다음 목록 갱신에서 바로 다시 확인한다."""
    record_series_finished(series_id, False)
    _CHECKED.edit(lambda data: data.pop(str(series_id), None))


def _is_due(entry: dict | None, now: float) -> bool:
    if entry is None:
        return True
    keep_days = ERROR_RETRY_DAYS if entry.get("failed") else RETRY_DAYS
    return now - entry.get("at", 0) >= keep_days * 86400


async def refresh(targets: list[tuple[int, str]], *, now: float | None = None) -> int:
    """targets((작품 번호, 제목)) 중 다시 볼 때가 된 작품의 공지를 확인해 저장한다. 확인에 성공한 작품 수를 돌려준다."""
    from app.download.kakao import engine as kakao_page_download  # 순환 임포트를 피하려고 함수 안에서

    now = time.time() if now is None else now
    lookup = _LOOKUP.load()
    due = [(series_id, title) for series_id, title in targets if _is_due(lookup.get(str(series_id)), now)]
    if not due:
        return 0
    checked = 0
    async with kakao_page_download.new_session() as session:
        client = kakao_page_download.client_or_anonymous(session, 10)
        for series_id, title in due:
            try:
                notices = await client.fetch_notices(series_id)
            except Exception as e:
                log.warning("카카오 소식 확인 실패 (series_id=%s): %s", series_id, e)
                notices = None
            previous = _LOOKUP.load().get(str(series_id), {})
            completed = previous.get("completed", False) if notices is None else judge(notices, title)
            entry = {"completed": completed, "at": now, "failed": notices is None}
            _LOOKUP.edit(lambda data: data.update({str(series_id): entry}))
            checked += notices is not None
            await asyncio.sleep(PAUSE_SECONDS)
    return checked


async def refresh_series(series_ids: list[int], *, now: float | None = None) -> None:
    """다시 볼 때가 된 작품의 작품 정보를 읽어 완결 여부를 기록한다. 못 읽으면 이전 기록을 두고 하루 뒤에 다시 묻는다."""
    from app.download.kakao import engine as kakao_page_download  # 순환 임포트를 피하려고 함수 안에서

    now = time.time() if now is None else now
    lookup = _CHECKED.load()
    due = [series_id for series_id in series_ids if _is_due(lookup.get(str(series_id)), now)]
    if not due:
        return
    async with kakao_page_download.new_session() as session:
        client = kakao_page_download.client_or_anonymous(session, 10)
        for series_id in due:
            try:
                http, series_item = await client.fetch_series_status(series_id)
            except Exception as e:
                log.warning("카카오 작품 정보 확인 실패 (series_id=%s): %s", series_id, e)
                http, series_item = None, None
            on_issue = (series_item or {}).get("on_issue")
            if on_issue is not None:
                record_series_finished(series_id, on_issue == "N")
            # 작품 정보가 없는 것(서비스 종료)은 일시 오류가 아니다 — 하루가 아니라 평소 주기 뒤에 다시 묻는다
            entry = {"at": now, "failed": on_issue is None and http not in kakao_status.ENDED_HTTP}
            _CHECKED.edit(lambda data: data.update({str(series_id): entry}))
            await asyncio.sleep(PAUSE_SECONDS)


async def refresh_for_catalog(items: list[dict]) -> int:
    """전체 목록(요일별 목록)과 추적 중인 작품(제외됨은 빼고)의 공지, 추적 중인 작품의 작품 정보로 완결 여부를 확인한다."""
    tracked = await asyncio.to_thread(repository.get_kakao_webtoons_map)
    titles = {item["title_id"]: item["title_name"] for item in items}
    titles.update({series_id: row["title"] for series_id, row in tracked.items()})
    excluded = {series_id for series_id, row in tracked.items() if row["status"] == repository.STATUS_EXCLUDED}
    await refresh_series([series_id for series_id in tracked if series_id not in excluded])  # 작품 수가 적어서 먼저 확인한다
    for item in items:  # 목록 카드가 완결인 추적 작품도 기록해서 구독해제 탭/기다무 목록이 전체목록과 같게 보이게 한다(카드 완결을 우선)
        if item.get("is_finished") and item["title_id"] in tracked and item["title_id"] not in excluded:
            record_series_finished(item["title_id"], True)
    return await refresh([(series_id, title) for series_id, title in titles.items() if series_id not in excluded])


def start_refresh(items: list[dict]) -> None:
    """백그라운드로 확인을 시작한다(이미 하고 있으면 아무것도 안 한다)."""
    if _tasks:
        return
    task = asyncio.create_task(refresh_for_catalog(items))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
