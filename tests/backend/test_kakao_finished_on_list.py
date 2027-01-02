"""작품 정보의 완결도 소식 공지와 같은 시점(목록을 새로 받은 뒤)에 확인해서, 다운로드 없이 "완결"로 표시한다.

결함: 소식 공지로 아는 완결은 목록을 새로 받으면 표시되는데, 작품 정보(on_issue N)로 아는 완결은 다운로드를 해야만 표시됐다.
"""
import asyncio

from app import db, repository
from app.catalog import kakao_catalog, kakao_completion
from app.download.kakao import engine as kakao_page_download
from app.api import kakao_webtoons as api

db.get_connection()
run = asyncio.run
kakao_completion.PAUSE_SECONDS = 0
kakao_catalog.ensure_fresh = lambda: False
ON_ISSUE = {1: "N", 2: "N", 3: "N", 4: "Y"}
asked = []


class Client:
    async def fetch_notices(self, series_id):
        return []

    async def fetch_series_status(self, series_id):
        asked.append(series_id)
        value = ON_ISSUE[series_id]
        if value == "error":
            raise RuntimeError("일시 오류")
        if value == "ended":
            return 404, None
        return (200, {"on_issue": value}) if value else (500, None)


kakao_page_download.client_or_anonymous = lambda session, timeout: Client()


def item(title_id, *, finished=False):
    return {"title_id": title_id, "title_name": f"작품{title_id}", "thumbnail_url": "", "is_adult": False, "author_names": [], "is_new": False,
            "is_paused": False, "has_update": False, "is_finished": finished, "weekdays": ["tue"]}


CATALOG = [item(1), item(4), item(9, finished=True)]
kakao_catalog.snapshot = lambda: (CATALOG, 1.0)


def shown():
    return {r["title_id"]: r["is_finished"] for r in run(api.browse_kakao_list())["items"]}


for series_id, status in ((1, repository.STATUS_ACTIVE), (2, repository.STATUS_UNSUBSCRIBED), (3, repository.STATUS_EXCLUDED), (4, repository.STATUS_ACTIVE)):
    repository.upsert_new_kakao_webtoon(series_id, f"작품{series_id}", status=repository.STATUS_ACTIVE)
    repository.set_kakao_webtoon_status(series_id, status)
repository.upsert_new_kakao_webtoon(2, "작품2", status=repository.STATUS_UNSUBSCRIBED)

# Given 목록 카드에 완결(N)이 있는 추적하지 않는 작품 / Then 추가 조회 없이 완결
assert shown()[9] is True

# When 목록을 새로 받은 뒤의 완결 확인이 돈다(다운로드 없음) / Then 구독·구독해제 작품을 확인하고 제외됨은 묻지 않는다
run(kakao_completion.refresh_for_catalog(CATALOG))
assert sorted(asked) == [1, 2, 4], asked
assert shown()[1] is True and shown()[4] is False, shown()
assert [w.is_finished for w in run(api.list_kakao_webtoons(repository.STATUS_UNSUBSCRIBED)) if w.title_id == 2] == [True]
# And "다 받음"(알림 기준)은 건드리지 않는다
assert not repository.get_kakao_webtoon(1)["is_finished"] and repository.list_kakao_finish_pending() == []

# Then 일주일 안에는 다시 묻지 않는다
asked.clear()
run(kakao_completion.refresh_for_catalog(CATALOG))
assert asked == [], asked


def age_checks(days):
    kakao_completion._CHECKED.edit(lambda data: data.update({k: {**v, "at": v["at"] - days * 86400} for k, v in data.items()}))


# Given 일주일이 지났고 조회가 실패한다 / Then 이전 표시를 지우지 않고 하루 뒤에 다시 묻는다
age_checks(8)
ON_ISSUE.update({1: "error", 2: None})
run(kakao_completion.refresh_for_catalog(CATALOG))
assert shown()[1] is True and 2 in kakao_completion.series_finished_ids()
age_checks(2)
asked.clear()
ON_ISSUE.update({1: "Y", 2: "N"})
run(kakao_completion.refresh_for_catalog(CATALOG))
assert sorted(asked) == [1, 2], asked
# Then 연재로 돌아온 작품은 표시가 풀린다
assert shown()[1] is False, shown()


# Given 구독해제 작품을 다시 구독한다 / Then 표시를 지우고 다음 목록 갱신에서 바로 다시 확인한다
async def no_about(series_id):
    return None


api._kakao_about = no_about
run(api.subscribe_kakao_webtoon(2, api.KakaoWebtoonEntryIn(title="작품2")))
assert 2 not in kakao_completion.series_finished_ids()
asked.clear()
run(kakao_completion.refresh_for_catalog(CATALOG))
assert asked == [2] and 2 in kakao_completion.series_finished_ids(), asked
# Given 서비스가 끝난 작품(404) / When 이틀 뒤 목록을 다시 받는다 / Then 일시 오류처럼 매일 묻지 않는다
age_checks(8)
ON_ISSUE.update({1: "ended", 2: "N"})
run(kakao_completion.refresh_for_catalog(CATALOG))
age_checks(2)
asked.clear()
run(kakao_completion.refresh_for_catalog(CATALOG))
assert 1 not in asked, asked

# Given 구독해제 작품의 목록 카드가 완결이다(작품 정보 확인은 그전에 연재 중이었다) / Then 모든 화면이 같은 값을 보여 준다
repository.set_kakao_webtoon_status(2, repository.STATUS_UNSUBSCRIBED)
kakao_completion.record_series_finished(2, False)
CATALOG.append(item(2, finished=True))
run(kakao_completion.refresh_for_catalog(CATALOG))
assert shown()[2] is True
assert [w.is_finished for w in run(api.list_kakao_webtoons(repository.STATUS_UNSUBSCRIBED)) if w.title_id == 2] == [True]
print("ok")
