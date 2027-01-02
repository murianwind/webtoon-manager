"""소식 공지 제목으로 카카오 작품의 완결을 알아내 화면과 완결 알림에 반영한다(app/catalog/kakao_completion.py).

공지 제목은 2026-12-28에 카카오페이지 소식 API에서 실제로 조회한 것이다.
"""
import asyncio

from app import db, repository
from app.catalog import kakao_catalog, kakao_completion, kakao_status
from app.download.kakao import engine as kakao_page_download, waitfree_sync
from app.api import kakao_webtoons as api
from app.scheduler import kakao_download

db.get_connection()
run = asyncio.run
kakao_completion.PAUSE_SECONDS = 0


def notices(*rows):
    return [{"uid": i, "title": title, "create_dt": f"{date}T00:00:00+09:00"} for i, (date, title) in enumerate(rows)]


# (작품 제목, 공지들, 완결인가)
CASES = [
    ("던전 리셋", notices(("2025-09-30", "작품 완결 안내"), ("2024-01-15", "<던전 리셋> 시즌3 완결 및 시즌3 안내")), True),
    ("소마신화전기 완전판", notices(("2020-10-30", "* 소마신화전기 완결 공지 드립니다 *"), ("2019-10-27", "소마신화전기 완결 관련 공지 입니다.")), True),
    ("왜란종결자", notices(("2022-04-08", "완결 안내")), True),
    ("도굴왕", notices(("2023-03-27", "<도굴왕> 외전 최종 완결, 8권 예판 안내"), ("2023-01-30", "<도굴왕> 완결&외전 안내")), True),
    ("나 혼자만 레벨업", notices(("2023-05-31", "웹툰 <나 혼자만 레벨업> 전체 완결 안내"), ("2023-01-10", "웹툰 <나 혼자만 레벨업> 외전 연재 안내"), ("2020-07-14", "8월 1일 토요일, 시즌2 재개!")), True),
    ("묵향 디 오리진", notices(("2021-08-12", "<묵향 디 오리진> 완결 안내")), True),
    ("계시록", notices(("2022-09-08", "<계시록> 9/11 완결 안내")), True),
    ("모범택시:Recall", notices(("2023-12-05", "<모범택시:Recall> 완결 안내")), True),
    ("모범택시:Born in black [19세 완전판]", notices(("2026-06-11", "[안내] 완결 안내 "), ("2025-10-11", "[안내] 매주 토요일 22시 연재")), True),
    ("사령왕 카르나크", notices(("2024-12-12", "<사령왕 카르나크> 시즌1 완결 안내")), False),
    ("궁 [컬러판]", notices(("2023-05-24", "시즌4 완결 안내 (164화 시즌4 완결)")), False),
    ("묵향 다크레이디", notices(("2026-12-11", "<묵향 다크레이디> 307화 휴재 안내"), ("2026-01-25", "시즌6 완결 안내(1/26)")), False),
    ("이 나라를 없앨 예정인데요", notices(("2026-01-16", "💀<이 나라를 없앨 예정인데요>시즌 1완결")), False),
    ("SSS급 죽어야 사는 헌터", notices(("2025-08-15", "시즌4 완결 예정 안내(9/5)")), False),
    ("선산", notices(("2023-12-04", "<선산> 파트1 완결 및 파트2 일정 안내")), False),
    ("미완결", notices(("2025-12-19", "<미완결> 2부 흑백 원고 관련 안내")), False),
    ("새 시즌", notices(("2026-02-01", "<새 시즌> 시즌2 연재 안내"), ("2025-01-01", "<새 시즌> 완결 안내")), False),
    ("재개작", notices(("2026-02-01", "연재 재개 안내"), ("2025-01-01", "완결 안내")), False),
    ("최종 시즌작", notices(("2026-02-01", "최종 시즌 완결 안내")), True),
    ("예정작", notices(("2026-02-01", "작품 완결 예정 안내")), False),
    ("예정작", notices(("2026-02-01", "최종 시즌 완결 예정")), False),
    ("시즌작", notices(("2026-02-01", "시즌1 최종화 안내")), False),
    ("시즌작", notices(("2026-02-01", "시즌1 연재 종료")), False),
    ("빈 작품", [], False),
]
for series_title, rows, expected in CASES:
    assert kakao_completion.judge(rows, series_title) is expected, (series_title, expected)

# ── 소식 API 응답 읽기: 마지막 쪽이 아니면 2쪽까지, 실패하면 None ──
pages = {0: {"result": {"notice_list": [{"uid": 1, "title": "가"}], "top_notice": {"uid": 2, "title": "고정"}, "is_end": False}}, 1: {"notice_list": [{"uid": 3, "title": "나"}], "is_end": False}}
real = kakao_page_download.KakaoPageClient(None, {}, 5)


async def fake_json(method, url, *, params=None, label="", data=None):
    return (200, pages[params["page"]]) if params["series_id"] == 1 else (500, None)


real._request_json = fake_json
assert [n["title"] for n in run(real.fetch_notices(1))] == ["가", "고정", "나"]
assert run(real.fetch_notices(2)) is None

# ── 조회: 일주일에 한 번, 실패하면 이전 결과 유지 ──
answers = {101: notices(("2026-01-01", "완결 안내")), 102: notices(("2026-01-01", "시즌1 완결 안내")), 103: None}
asked = []


class Client:
    async def fetch_notices(self, series_id):
        asked.append(series_id)
        return answers[series_id]


kakao_page_download.client_or_anonymous = lambda session, timeout: Client()
NOW = 1_000_000_000.0
assert run(kakao_completion.refresh([(101, "가"), (102, "나"), (103, "다")], now=NOW)) == 2
assert kakao_completion.completed_ids() == {101}
asked.clear()
run(kakao_completion.refresh([(101, "가"), (102, "나"), (103, "다")], now=NOW + 3600))
assert asked == [], asked
run(kakao_completion.refresh([(103, "다")], now=NOW + 2 * 86400))
assert asked == [103]  # 실패한 작품은 하루 뒤에 다시
answers[101] = None
run(kakao_completion.refresh([(101, "가")], now=NOW + 8 * 86400))
assert kakao_completion.completed_ids() == {101}  # 조회 실패가 완결 표시를 지우지 않는다

# ── 화면 ──
kakao_catalog.ensure_fresh = lambda: False


def item(title_id, title):
    return {"title_id": title_id, "title_name": title, "thumbnail_url": "", "is_adult": False, "author_names": [], "is_new": False, "is_paused": False, "has_update": False, "weekdays": ["tue"]}


kakao_catalog.snapshot = lambda: ([item(101, "가"), item(102, "나")], 1.0)
rows = {r["title_id"]: r for r in run(api.browse_kakao_list())["items"]}
assert rows[101]["is_finished"] is True and rows[101]["weekdays"] == [], rows[101]
assert rows[102]["is_finished"] is False and rows[102]["weekdays"] == ["tue"]

repository.upsert_new_kakao_webtoon(101, "가", status=repository.STATUS_ACTIVE)
repository.set_kakao_webtoon_status(101, repository.STATUS_UNSUBSCRIBED)
unsub = run(api.list_kakao_webtoons(repository.STATUS_UNSUBSCRIBED))
assert [(w.title_id, w.is_finished, w.weekdays) for w in unsub] == [(101, True, [])], unsub

repository.set_kakao_webtoon_status(101, repository.STATUS_ACTIVE)
repository.set_kakao_waitfree_next_at(101, "2026-12-28T00:00:00+00:00")
assert waitfree_sync.schedule_view()[0]["is_finished"] is True

# ── 다운로드 결과: 공지 완결이면 작품 정보의 완결과 똑같이 다룬다 ──
class Result:
    def __init__(self):
        self.finished, self.serving = False, True


done, ongoing = Result(), Result()
kakao_download.apply_notice_completion(done, 101)
kakao_download.apply_notice_completion(ongoing, 102)
assert (done.finished, done.serving, ongoing.finished, ongoing.serving) == (True, False, False, True)

# ── 지난 조회의 on_issue "N"은 지금 구독 중인 작품에는 쓰지 않는다(새 시즌으로 돌아온 작품) ──
kakao_status.save(102, on_issue="N", http=200)
repository.upsert_new_kakao_webtoon(102, "나", status=repository.STATUS_ACTIVE)
rows = {r["title_id"]: r for r in run(api.browse_kakao_list())["items"]}
assert rows[102]["is_finished"] is False and rows[102]["weekdays"] == ["tue"], rows[102]
assert [w.is_finished for w in run(api.list_kakao_webtoons(repository.STATUS_ACTIVE)) if w.title_id == 102] == [False]
repository.set_kakao_webtoon_status(102, repository.STATUS_UNSUBSCRIBED)
rows = {r["title_id"]: r for r in run(api.browse_kakao_list())["items"]}
assert rows[102]["is_finished"] is True and rows[102]["weekdays"] == []

# ── 저장된 완결 표시는 다시 구독할 때 지운다(새 시즌). 이미 구독 중인 작품을 또 구독해도 알림 기록은 그대로 ──
async def no_about(series_id):
    return None


api._kakao_about = no_about
payload = api.KakaoWebtoonEntryIn(title="나")
repository.set_kakao_finished(102, True)
kakao_status.save(102, on_issue="Y", http=200)
run(api.subscribe_kakao_webtoon(102, payload))
rows = {r["title_id"]: r for r in run(api.browse_kakao_list())["items"]}
assert rows[102]["is_finished"] is False and rows[102]["weekdays"] == ["tue"], rows[102]
repository.set_kakao_finished(102, True)
repository.set_kakao_finish_notified(102)
run(api.subscribe_kakao_webtoon(102, payload))
assert repository.get_kakao_webtoon(102)["is_finished"] and repository.get_kakao_webtoon(102)["finish_notified"]
print("ok")
