"""카카오 완결작은 받을 회차가 남아 있어도 "완결"로 표시한다.

결함: 구독 중인 카카오 작품의 완결 표시가 "완결이고 다 받음" 값(is_finished)과 소식 공지에만 의존해서, 작품 정보의 연재 상태가
완결(on_issue N)인데 기다무/대여권 회차가 남고 완결 공지가 없는 작품(모범택시 [19세 완전판], 바리공주, 휘영검전)은 표시가 붙지 않았다.
소식 공지에 완결이 있는 작품(던전 리셋, 도굴왕)은 회차가 남아도 표시가 붙었으므로, 두 출처가 같게 보여야 한다.
완결 확인 알림은 지금처럼 다 받은 뒤에만 동작해야 한다.
"""
import asyncio
import json
import tempfile
import time
from http.cookies import SimpleCookie
from pathlib import Path

import aiohttp

from app import db, repository, scheduler
from app.core import job_status
from app.catalog import kakao_catalog, kakao_completion, kakao_status
from app.download.kakao import kakao_cover, engine as kp, waitfree_sync
from app.sites.kakao import kakao_page_auth as auth
from app.subscription import tracker
from app.api import kakao_webtoons as api
from app.config import get_settings

db.get_connection()
SERIES = {"on_issue": "N", "fail": False}


class R:
    def __init__(self, status=200, data=None, body=b"", ctype="application/json"):
        self.status, self._d, self._b = status, data, body
        self.headers, self.cookies = {"Content-Type": ctype}, SimpleCookie()

    async def json(self, content_type=None):
        return self._d

    async def read(self):
        return self._b

    async def text(self, errors="strict"):
        return ""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


def handler(url, params):
    if url.endswith("/user/get_profile"):
        return R(data={"result_code": 0, "profile": {"uid": 1}})
    if "product/list" in url:
        if SERIES["fail"]:
            return R(status=500, data={})
        rows = [{"cursor_index": o, "item": {"product_id": o, "title": f"남은작 {o}화", "is_free": o == 1, "order_value": o, "page_count": 2, "hidden": False,
                 "slide_type": "SD03", "service_property": {"purchase_info": {"purchase_type": "not_purchased"}}}} for o in (1, 2, 3)]
        title, on_issue = ("남은작", SERIES["on_issue"]) if params["series_id"] == 7 else ("공지작", "Y")
        return R(data={"result_code": 0, "result": {"series_item": {"title": title, "on_issue": on_issue}, "list": rows, "has_next": False}})
    if url.endswith("/ticket/my"):
        return R(data={"result_code": 0, "result": {"waitfree": {"charged_complete": False, "charged_at": "2099-01-01T00:00:00+09:00"}, "my": {}}})
    if "content/about" in url:
        return R(data={"result_code": 0, "result": {"author_list": []}})
    if "viewer/data" in url:
        return R(data={"viewer_data": {"imageDownloadData": {"files": [{"no": 1, "secureUrl": "https://dw-img-page.kakao.com/sdownload/resource?token=a"}]}}})
    if "sdownload" in url:
        return R(body=b"\xff\xd8\xffx", ctype="image/jpeg")
    return R(status=404, data={})


class FakeSession:
    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def get(self, url, params=None, headers=None, timeout=None):
        return handler(str(url), dict(params or {}))

    def post(self, url, data=None, headers=None, timeout=None):
        return handler(str(url), {})


aiohttp.ClientSession = FakeSession
_sleep = asyncio.sleep


async def no_sleep(seconds):
    await _sleep(0)


asyncio.sleep = no_sleep
kakao_cover.fetch_official_cover_bytes = lambda sid, **k: b"\xff\xd8\xffcover"
kakao_catalog.ensure_fresh = lambda: False
kakao_catalog.snapshot = lambda: ([{"title_id": 7, "title_name": "남은작", "thumbnail_url": "", "is_adult": False, "author_names": [], "is_new": False,
                                    "is_paused": False, "has_update": False, "weekdays": ["tue"]}], 1.0)


async def screens():
    """(전체목록의 완결, 전체목록의 요일, 구독 중 목록의 완결)"""
    row = (await api.browse_kakao_list())["items"][0]
    active = await api.list_kakao_webtoons(repository.STATUS_ACTIVE)
    return row["is_finished"], row["weekdays"], [w.is_finished for w in active]


async def main():
    settings = get_settings()
    repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, str(Path(tempfile.mkdtemp())))
    auth.save_cookies(auth.parse_cookie_export(json.dumps(
        [{"domain": ".kakao.com", "name": n, "value": "v", "path": "/", "expirationDate": time.time() + 25 * 86400} for n in auth.REQUIRED_COOKIES])))
    job_status.start("download")
    repository.upsert_new_kakao_webtoon(7, "남은작", status=repository.STATUS_ACTIVE)

    # Given 구독 중인 완결작에 잠긴 회차가 남아 있고 완결 공지는 없다 / When 자동 다운로드가 돈다
    await scheduler._download_kakao_subscriptions(settings, [])
    # Then 전체목록/구독 목록/기다무 예정 목록에 완결로 보이고 "기타"로 간다
    assert await screens() == (True, [], [True]), await screens()
    repository.set_kakao_waitfree_next_at(7, "2099-01-01T00:00:00+00:00")
    assert [i["is_finished"] for i in waitfree_sync.schedule_view()] == [True], waitfree_sync.schedule_view()
    # And 다 받은 것은 아니므로 완결 알림 대상(is_finished 저장값)은 아니다
    assert not repository.get_kakao_webtoon(7)["is_finished"] and repository.list_kakao_finish_pending() == []

    # Given 소식 공지에만 완결이 있는 작품도 회차가 남아 있다 / Then 작품 정보로 안 완결과 똑같이 보인다
    repository.upsert_new_kakao_webtoon(8, "공지작", status=repository.STATUS_ACTIVE)
    kakao_completion._LOOKUP.edit(lambda data: data.update({"8": {"completed": True, "at": time.time(), "failed": False}}))
    await scheduler._download_kakao_subscriptions(settings, [])
    snapshot = kakao_catalog.snapshot
    kakao_catalog.snapshot = lambda: ([{**snapshot()[0][0], "title_id": i, "title_name": t} for i, t in ((7, "남은작"), (8, "공지작"))], 1.0)
    shown = {r["title_id"]: (r["is_finished"], r["weekdays"]) for r in (await api.browse_kakao_list())["items"]}
    assert shown == {7: (True, []), 8: (True, [])}, shown
    assert {w.title_id: w.is_finished for w in await api.list_kakao_webtoons(repository.STATUS_ACTIVE)} == {7: True, 8: True}
    assert not repository.get_kakao_webtoon(8)["is_finished"] and repository.list_kakao_finish_pending() == []
    kakao_catalog.snapshot = snapshot
    repository.set_kakao_webtoon_status(8, repository.STATUS_UNSUBSCRIBED)

    # Given 조회가 실패한다 / When 다시 돈다 / Then 표시를 지우지 않는다
    SERIES["fail"] = True
    await scheduler._download_kakao_subscriptions(settings, [])
    assert (await screens())[0] is True
    SERIES["fail"] = False

    # When 빠른 상태 스캔이 완결을 확인한다 / Then 회차가 남았으면 "다 받음"으로 저장하지 않는다
    async with kp.new_session() as session:
        await tracker.refresh_one_kakao_status(kp.client_or_anonymous(session, 5), 7, {7})
    assert not repository.get_kakao_webtoon(7)["is_finished"] and repository.list_kakao_finish_pending() == []
    assert (await screens())[0] is True

    # Given 새 시즌으로 돌아왔다 / When 다음 다운로드 / Then 지난 조회 결과("N")가 남아 있어도 표시가 풀린다
    assert kakao_status.get_lookup()["7"]["on_issue"] == "N"
    SERIES["on_issue"] = "Y"
    await scheduler._download_kakao_subscriptions(settings, [])
    assert await screens() == (False, ["tue"], [False]), await screens()

    # Given 다 받아 알림까지 보낸 완결 작품 / When 상태 확인이 연재 재개("Y")를 읽는다 / Then 표시와 다 받음·알림 기록을 모두 지운다
    kakao_completion.record_series_finished(7, True)
    repository.set_kakao_finished(7, True)
    repository.set_kakao_finish_notified(7)
    async with kp.new_session() as session:
        await tracker.refresh_one_kakao_status(kp.client_or_anonymous(session, 5), 7, {7})
    row = repository.get_kakao_webtoon(7)
    assert not row["is_finished"] and not row["finish_notified"], row
    assert await screens() == (False, ["tue"], [False]), await screens()

    # Given 완결로 표시된 작품을 구독해제했다가 다시 구독한다 / Then 예전 표시는 지운다
    SERIES["on_issue"] = "N"
    await scheduler._download_kakao_subscriptions(settings, [])
    repository.set_kakao_webtoon_status(7, repository.STATUS_UNSUBSCRIBED)
    kakao_status.save(7, on_issue="Y", http=200)

    async def no_about(series_id):
        return None

    api._kakao_about = no_about
    await api.subscribe_kakao_webtoon(7, api.KakaoWebtoonEntryIn(title="남은작"))
    assert await screens() == (False, ["tue"], [False]), await screens()
    print("ok")


asyncio.run(main())
