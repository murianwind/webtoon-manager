"""수동 다운로드(download_selected)가 끝나면 설정의 "다운로드 예정" 목록에 쓰는 남은 회차 수(waitfree_left/rental_left)도 다시 세어 저장한다.

예전에는 자동 다운로드(download_new)만 이 숫자를 갱신해서, 대여권 회차 5개 중 2개를 수동으로 받아도 목록에는 5회가 그대로 남았다.
- 이번 실행에서 기다무/대여권으로 연 회차는 남은 것에서 뺀다.
- 아무것도 열지 않았으면(무료 회차만 받음 등) 저장된 값을 건드리지 않는다.
- 구독 중이 아닌(추적하지 않는) 작품은 아무것도 저장하지 않고 오류도 내지 않는다.
"""
import asyncio
import tempfile

from app import db, repository
db.get_connection()
from app import kakao_page_download as kp
from app import kakao_cover
from fake_kakao_rental_site import JPG, Site, item

_orig = asyncio.sleep
async def _ns(x): await _orig(0)
asyncio.sleep = _ns
kakao_cover.fetch_official_cover_bytes = lambda sid, **k: JPG


async def manual(site, numbers, series_id=1, rental=True):
    client = kp.KakaoPageClient(site, {}, 10)
    return await kp.download_selected(client, series_id=series_id, title=None, numbers=numbers, download_root=tempfile.mkdtemp(), on_progress=None, use_rental_tickets=rental)


def left(series_id=1):
    row = repository.get_kakao_webtoon(series_id)
    return (row["waitfree_left"], row["rental_left"]) if row else None


async def main():
    repository.upsert_new_kakao_webtoon(1, "작품", status=repository.STATUS_ACTIVE)

    # Scenario 1: 대여권 회차 3개(2,3,4번) 중 2개를 수동으로 받으면 남은 대여권 회차는 1회 — 저장돼 있던 3회가 1회로 바뀐다
    repository.set_kakao_waitfree_remaining(1, 0, 3, 1440)
    site = Site([item(1, free=True), item(2, blocked=True), item(3, blocked=True), item(4, blocked=True)], rental=2)
    r = await manual(site, [2, 3])
    assert r.rental_used == [2, 3], r.rental_used
    assert left() == (0, 1), left()
    print("1) 대여권 회차를 수동으로 받으면 남은 대여권 회차 수가 줄어든다 OK")

    # Scenario 2: 기다무로 연 회차도 남은 기다무 회차에서 뺀다 — 기다무로 열 회차 2개(2,3번) 중 1개를 열면 1회, 대여권 회차(4번)는 그대로 1회
    repository.set_kakao_waitfree_remaining(1, 0, 0, 1440)
    site = Site([item(1, free=True), item(2), item(3), item(4, blocked=True)], rental=1, waitfree=True)
    r = await manual(site, [2])
    assert r.ticket_used == [2], r.ticket_used
    assert left() == (1, 1), left()
    print("2) 기다무로 연 회차도 남은 기다무 회차에서 빠진다 OK")

    # Scenario 3: 기다무/대여권으로 연 회차가 없으면(무료 회차만 받음) 저장된 값을 건드리지 않는다
    repository.set_kakao_waitfree_remaining(1, 2, 5, 1440)
    site = Site([item(1, free=True), item(2, blocked=True)], rental=2)
    r = await manual(site, [1])
    assert r.downloaded == [1] and r.rental_used == [] and r.ticket_used == [], (r.downloaded, r.rental_used)
    assert left() == (2, 5), left()
    print("3) 연 회차가 없으면 저장된 값을 그대로 둔다 OK")

    # Scenario 4: 충전 주기를 이번 실행에서 알 수 없어도(작품 정보에도 없고 이용권을 조회하지 않음) 저장돼 있던 충전 주기를 0(모름)으로 지우지 않는다
    repository.set_kakao_waitfree_remaining(1, 0, 3, 720)
    site = Site([item(1, free=True), item(2, blocked=True), item(3, blocked=True)], rental=1, series_period=0)
    await manual(site, [2])
    assert repository.get_kakao_webtoon(1)["waitfree_period_minutes"] == 720, repository.get_kakao_webtoon(1)["waitfree_period_minutes"]
    print("4) 충전 주기를 모르면 저장된 값을 유지한다 OK")

    # Scenario 5: 구독 중이 아닌(추적하지 않는) 작품은 오류 없이 지나가고 아무것도 저장하지 않는다
    site = Site([item(1, free=True), item(2, blocked=True)], rental=1)
    r = await manual(site, [2], series_id=2)
    assert r.rental_used == [2] and left(2) is None
    print("5) 추적하지 않는 작품은 저장하지 않고 오류도 없다 OK")

asyncio.run(main())
print("ALL OK")
