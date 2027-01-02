"""네이버 신작 스캔의 두 규칙.
  · "작가 자동 등록"이 꺼져 있으면 스캔(구독 중인 작품의 작가, 작가/태그로 자동 구독한 작품의 작가)도 작가를 켜지 않는다 — 구독할 때와, 카카오 자동 구독과 같은 규칙.
  · 완결로 표시됐던 구독 중인 작품이 연재를 재개하면 완결 표시와 알림 기록을 풀어서 다음 완결 때 다시 알린다(카카오 set_kakao_finished(False)와 같은 규칙).
    작품 정보를 못 받으면 아무것도 바꾸지 않는다."""
import asyncio
from types import SimpleNamespace as NS

from app import db, repository
from app.sites.naver import daily_plus, naver_api
from app.notify import discord_notify
from app.subscription import tracker
from fakes import discord_fake
from app.config import get_settings
db.get_connection()

settings = get_settings()
fake_send = discord_fake([])
tracker.send_webhook_notification = fake_send; discord_notify.send_webhook_notification = fake_send
async def current_ids(timeout_seconds, session=None): return set()
daily_plus.current_ids = current_ids
tracker._matches_enabled_writer = lambda other, ids: True
_o = asyncio.sleep
async def _ns(x): await _o(0)
asyncio.sleep = _ns

FINISHED: dict[str, bool] = {}
UNREACHABLE: set[str] = set()


async def fetch_title_info(session, title_id, timeout):
    if title_id in UNREACHABLE:
        return None
    return NS(title_id=title_id, title_name=f"작품{title_id}", writer_id_name_pairs=[(f"w{title_id}", f"작가{title_id}")], origin_id_name_pairs=[],
              genres_ko=[], tags=[], is_adult=False, thumbnail_url="", is_paused=False, is_new=False, is_finished=FINISHED.get(title_id, False), weekdays=[])
async def no_others(session, title_id, timeout): return []
naver_api.fetch_title_info, naver_api.fetch_other_titles_by_artist = fetch_title_info, no_others


def enabled(author_id):
    return {a.author_id: a.enabled for a in repository.list_watched_authors()}.get(author_id)


def auto_register(on):
    repository.set_setting("auto_register_author_on_subscribe", "1" if on else "0")


def flags(title_id):
    wt = repository.get(title_id)
    return wt.is_finished, wt.finish_notified, wt.finish_ack


async def scan():
    await tracker.scan_subscriptions_for_updates(None, settings)


async def main():
    # Scenario 1: 설정이 꺼져 있으면 구독 중인 작품의 작가를 스캔이 켜지 않는다(후보로만 올린다)
    auto_register(False)
    repository.upsert_new("1", "작품1")
    await scan()
    assert enabled("w1") is False, enabled("w1")
    print("1) 설정 꺼짐 — 구독 중인 작품의 작가는 켜지 않음 OK")

    # Scenario 2: 설정이 꺼져 있으면 작가 신작/태그로 자동 구독한 작품의 작가도 켜지 않는다
    await tracker._add_discovered_titles(None, settings, [{"titleId": "2", "titleName": "작품2"}], set())
    async def tag_name(session, tag_id, timeout): return "태그"
    async def tag_titles(session, tag_id, timeout, delay): return [{"titleId": "3", "titleName": "작품3"}]
    naver_api.fetch_curation_title_name, naver_api.fetch_curation_titles = tag_name, tag_titles
    repository.upsert_watched_tag("77", "태그", enabled=True)
    await tracker.scan_curation_tags(None, settings)
    assert repository.get("2").status == repository.get("3").status == repository.STATUS_ACTIVE
    assert (enabled("w2"), enabled("w3")) == (False, False), (enabled("w2"), enabled("w3"))
    print("2) 설정 꺼짐 — 자동 구독한 작품의 작가도 켜지 않음 OK")

    # Scenario 3: 설정을 켜면 예전처럼 켠다
    auto_register(True)
    await scan()
    assert (enabled("w1"), enabled("w2"), enabled("w3")) == (True, True, True)
    print("3) 설정 켜짐 — 작가를 켬 OK")

    # Scenario 4: 완결 → 알림/알람 제외 기록 → 연재 재개 → 표시와 기록이 풀린다
    FINISHED["1"] = True
    await scan()
    repository.set_finish_notified("1"); repository.acknowledge_finish("1")
    assert flags("1") == (True, True, True)
    FINISHED["1"] = False
    await scan()
    assert flags("1") == (False, False, False), flags("1")
    print("4) 연재 재개 — 완결 표시와 알림 기록 해제 OK")

    # Scenario 5: 다시 완결되면 알림 대상이 된다
    FINISHED["1"] = True
    await scan()
    assert flags("1") == (True, False, False)
    print("5) 다시 완결 — 알림 대상 OK")

    # Scenario 6: 작품 정보를 못 받으면 그대로 둔다
    repository.set_finish_notified("1")
    UNREACHABLE.add("1")
    await scan()
    assert flags("1") == (True, True, False)
    print("6) 조회 실패 — 그대로 OK")


asyncio.run(main())
