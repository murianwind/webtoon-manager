"""카카오페이지 감상 기록 — 회차를 받으면 카카오페이지 사이트에서도 그 회차가 "감상한 회차"로 보이게 한다.
웹 뷰어는 회차를 끝까지 보면 viewer/last_page(series_id, product_id, rate=10000, spine_index=1, is_done=true)를 보내고, 서버는 이 값으로 회차 목록에 마지막으로 본 기록(last_view)을 남긴다
(실제 캡처: 기다무.har / 카카오_무료.har). 자동/수동/기다무가 모두 거치는 저장 지점(download_episode)에서 받기에 성공했을 때만 보낸다.
감상 기록은 덤이라서 실패해도(서버 거절/끊김) 받은 회차는 그대로 성공이다. 실제 응답 형태를 따른 가짜 서버(fake_kakao_rental_site)를 쓴다."""
import asyncio
import tempfile
from pathlib import Path

from app import db, repository
from app.download.kakao import kakao_cover, waitfree_sync
db.get_connection()
from app.download.kakao import engine as kp
from fake_kakao_rental_site import JPG, Site, item

_orig = asyncio.sleep
async def _ns(x): await _orig(0)
asyncio.sleep = _ns
kakao_cover.fetch_official_cover_bytes = lambda sid, **k: JPG

free = lambda n: item(n, free=True)
locked = lambda n: item(n)
as_text = lambda form: {k: str(v) for k, v in form.items()}   # 요청 본문은 폼 값이라 숫자/문자 표기와 상관없이 같은 값인지만 본다


def select(site, numbers, *, root=None):
    root = root or Path(tempfile.mkdtemp())
    client = kp.KakaoPageClient(site, {}, 10)
    result = asyncio.run(kp.download_selected(client, series_id=1, title=None, numbers=numbers, download_root=str(root), on_progress=lambda m: None, use_rental_tickets=False))
    return result, root


def auto(site, *, root=None, series_id=2):
    root = root or tempfile.mkdtemp()
    repository.upsert_new_kakao_webtoon(series_id, "작품"); waitfree_sync.remember(series_id, "2099-01-01T00:00:00+09:00")
    client = kp.KakaoPageClient(site, {}, 10)
    result = asyncio.run(kp.run_download(client, series_id=series_id, title=None, download_root=root, max_episodes=5, on_progress=lambda m: None, use_rental_tickets=False))
    return result, root


zips = lambda root: sorted(p.name for p in Path(root).rglob("*.zip"))

# Scenario 1: 받은 회차마다 번호순으로 감상 기록을 보낸다 — 웹 뷰어가 끝까지 본 뒤 보내는 값(rate=10000, spine_index=1, is_done=true) 그대로
site = Site([free(1), free(2)])
result, root = select(site, [2, 1])
assert result.downloaded == [1, 2] and len(zips(root)) == 2, result
assert [as_text(r) for r in site.reads] == [
    {"series_id": "1", "product_id": "5001", "rate": "10000", "spine_index": "1", "is_done": "true"},
    {"series_id": "1", "product_id": "5002", "rate": "10000", "spine_index": "1", "is_done": "true"},
], site.reads
print("1) 받은 회차마다 감상 기록 OK")

# Scenario 2: 잠긴 회차를 기다무로 열면 "열기 → 받기 → 감상 기록" 순서 (연 뒤에 받고, 받은 뒤에 기록한다)
site = Site([locked(3)], waitfree=True)
result, _ = select(site, [3])
assert result.ticket_used == [3] and result.downloaded == [3], result
assert site.events == [("use", 5003), ("read", 5003)], site.events
print("2) 기다무로 연 회차 순서 OK")

# Scenario 3: 받지 못한 회차(이미지가 안 옴)와 열지 못해 건너뛴 회차에는 감상 기록을 보내지 않는다 — 안 본 회차를 본 것으로 만들면 안 된다
site = Site([free(1), free(2), locked(3)], no_image=[5001])
result, _ = select(site, [1, 2, 3])
assert result.failed == [1] and result.downloaded == [2] and result.skipped_locked == [3], result
assert [r["product_id"] for r in site.reads] == [5002], site.reads
print("3) 못 받은 회차는 기록하지 않음 OK")

# Scenario 4: 감상 기록이 실패해도(서버 거절 / 요청 끊김) 받은 회차는 그대로 성공이고 다음 회차도 계속 받아서 기록한다
for kwargs in ({"fail_read": [5001]}, {"lose_read": [5001]}):
    site = Site([free(1), free(2)], **kwargs)
    result, root = select(site, [1, 2])
    assert result.downloaded == [1, 2] and result.failed == [] and len(zips(root)) == 2, (kwargs, result)
    assert [r["product_id"] for r in site.reads] == [5001, 5002], (kwargs, site.reads)
print("4) 감상 기록 실패는 받기에 영향 없음 OK")

# Scenario 5: 자동 다운로드도 같은 지점을 거친다 — 새로 받은 회차만 번호순으로 기록하고, 이미 받아 둔 회차는 다시 기록하지 않는다
site = Site([free(1), free(2), free(3)])
result, root = auto(site)
assert result.downloaded == [1, 2, 3], result
assert [r["product_id"] for r in site.reads] == [5001, 5002, 5003], site.reads
site2 = Site([free(1), free(2), free(3)])
result, _ = auto(site2, root=root)
assert result.downloaded == [] and site2.reads == [], (result, site2.reads)
print("5) 자동 다운로드 OK")

# Scenario 6: 이미 받은 회차를 다시 받아 교체해도(수동) 감상 기록은 다시 보낸다 — 교체도 "받기 성공"이다
site = Site([free(1)])
_, root = select(site, [1])
site_again = Site([free(1)])
result, _ = select(site_again, [1], root=root)
assert result.replaced == [1] and [r["product_id"] for r in site_again.reads] == [5001], (result, site_again.reads)
print("ALL OK")
