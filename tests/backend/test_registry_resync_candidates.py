"""작가/태그 동기화(네이버) — 버튼은 작가/태그 관리의 "사용 가능"만 채운다. "선택됨"에 올리는 것은 "작가 자동 등록"(구독할 때와 신작 스캔의 구독 중 작품)과 사용자의 직접 선택이다."""
import asyncio
from app import db, repository
from app.subscription import tracker
from app.core import job_status
from app.sites.naver import naver_api
db.get_connection()
from app.config import get_settings
from app.models import TitleInfo

async def fake_info(session, title_id, timeout):
    return TitleInfo(title_id=title_id, title_name=f"작품{title_id}", synopsis="", is_adult=False, webtoon_type="webtoon", is_finished=False, thumbnail_url="", writer_id_name_pairs=[(f"a{title_id}", f"작가{title_id}")])
naver_api.fetch_title_info = fake_info
_sleep = asyncio.sleep
async def no_sleep(_): await _sleep(0)
tracker.asyncio.sleep = no_sleep

ROWS = (("1", "active"), ("2", "unsubscribed"), ("3", "excluded"), ("4", "unregistered"), ("5", "active"), ("6", "active"))

async def main():
    # Given 상태별 작품, 이미 "선택됨"인 작가, 직접 뺀 작가, 자동 등록 설정 켜짐
    for title_id, status in ROWS:
        repository.upsert_new(title_id, f"작품{title_id}")
        with db.write_transaction() as conn:
            conn.execute("UPDATE webtoons SET status = ? WHERE title_id = ?", (status, title_id))
    repository.upsert_watched_author("a5", "작가5", enabled=True)
    repository.set_watched_author_enabled("a6", False, "작가6")
    repository.set_setting("auto_register_author_on_subscribe", "1")
    job_status.start("registry")
    # When 작가/태그 동기화를 실행한다
    count = await tracker.resync_registry(None, get_settings())
    # Then 새로 알게 된 작가는 "사용 가능"(꺼짐)에만 올라가고, "선택됨"과 직접 뺀 작가는 그대로다
    watched = {a.author_id: a.enabled for a in repository.list_watched_authors()}
    assert watched == {"a1": False, "a2": False, "a3": False, "a4": False, "a5": True, "a6": False}, watched
    assert count == 6, count
    log = "\n".join(job_status.snapshot()["registry"]["log"])
    assert "[작품1] 작가 확인: 작가1" in log and "등록:" not in log, log
    print("작가/태그 동기화는 '사용 가능'만 채움 OK")

asyncio.run(main())
