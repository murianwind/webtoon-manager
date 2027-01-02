"""카카오페이지 선물함 자동 받기 — 자동 다운로드 직전에 구독중인 작품의 선물만 받는다(app/download/kakao/kakao_gifts.py)."""
import asyncio

from app import db, repository
from app.notify import discord_config, discord_notify, kakao_notices
from app.download.kakao import kakao_gifts, engine as kakao_page_download
from app.sites.kakao import kakao_page_auth
from app.config import get_settings
from app.download.kakao.engine import client as client_module
from app.scheduler import kakao_download
from fakes import AsyncResponse, discord_fake

db.get_connection()
run = asyncio.run


def gift(uid, series_id, title, count=1, received=False):
    return {"title": title, "series_id": series_id, "service_property": {"today_gift": {
        "today_gift_uid": uid, "ticket_type": "RT06", "ticket_count": count, "is_received": received, "series_id": series_id}}}


class Site:
    """선물 목록(GET)과 받기(POST)만 흉내 내는 가짜 카카오페이지. answers[uid]: 받기 응답(None이면 응답 끊김), applies[uid]: 실제로 받아지는지."""

    def __init__(self, gifts, answers=None, applies=None, list_status=200, recheck=None):
        self.recheck = recheck  # 두 번째 조회부터 대신 돌려줄 (상태, 본문)
        self.gifts, self.answers, self.applies = gifts, answers or {}, applies or {}
        self.list_status, self.posts, self.lists = list_status, [], 0

    def get(self, url, params=None, **kwargs):
        assert url == client_module.TODAY_GIFT_LIST_URL and params == {"category_uid": 10}, (url, params)
        self.lists += 1
        if self.lists > 1 and self.recheck:
            return AsyncResponse(*self.recheck)
        # 실제 응답 모양: 목록은 result 안에 있다(2026-12-26 카카오페이지에서 확인)
        return AsyncResponse(self.list_status, {"result_code": 0, "result": {"list": self.gifts}})

    def post(self, url, data=None, **kwargs):
        assert url == client_module.TODAY_GIFT_CLAIM_URL, url
        self.posts.append(data)
        uid = data["uid"]
        if self.applies.get(uid, True):
            for item in self.gifts:
                if item["service_property"]["today_gift"]["today_gift_uid"] == uid:
                    item["service_property"]["today_gift"]["is_received"] = True
        answer = self.answers.get(uid, {"result_code": 0})
        if answer is None:
            raise TimeoutError("끊김")
        return AsyncResponse(200, answer)


def client_for(site):
    return kakao_page_download.KakaoPageClient(site, {"_kpwtkn": "x"}, 10)


sent, logs = [], []
discord_notify.send_webhook_notification = discord_fake(sent)
kakao_gifts.job_status.log_download = logs.append
kakao_gifts._DELAY_SECONDS = 0


def claim(site, series_ids=frozenset({101, 102})):
    sent.clear(); logs.clear()
    result = run(kakao_gifts.claim_for_subscribed(client_for(site), set(series_ids)))
    return None if result is None else result.claimed


# Scenario: 실제 선물함 응답 모양(2026-12-26 확인, 선물 번호만 가짜)을 그대로 읽는다
real = {"result_code": 0, "result": {"num_receivable_ticket": 1, "list": [{
    "series_id": 64612703, "title": "나 혼자만 레벨업 : 라그나로크",
    "service_property": {"today_gift": {"today_gift_uid": 1, "ticket_type": "RT06", "ticket_count": 1, "is_received": False, "series_id": 64612703}}}]}}
site = Site([], recheck=(200, real)); site.lists = 1
assert run(client_for(site).today_gifts()) == [client_module.TodayGift(1, 64612703, "나 혼자만 레벨업 : 라그나로크", 1)]
print("0) 실제 응답 모양 OK")

# Scenario: 구독중인 작품의 아직 안 받은 선물만 받고, 디스코드 메시지 하나로 모아 알린다
site = Site([gift(1, 101, "구독작", 2), gift(2, 999, "남의작"), gift(3, 102, "둘째작"), gift(4, 101, "구독작", received=True)])
assert [g.uid for g in claim(site)] == [1, 3]
assert site.posts == [{"uid": 1, "series_id": 101, "type": "TODAY_GIFT"}, {"uid": 3, "series_id": 102, "type": "TODAY_GIFT"}], site.posts
assert sent == [], "알림은 kakao_notices가 보낸다(발송하지 않는 시간을 따른다)"
message = kakao_notices.gift_message(kakao_notices.gift_outcome([kakao_gifts.TodayGift(1, 101, "구독작", 2), kakao_gifts.TodayGift(3, 102, "둘째작", 1)], []).gifts)
assert "2건" in message and "구독작 · 2장" in message and "둘째작 · 1장" in message, message
print("1) 구독작만 받기 OK")

# Scenario: 받을 선물이 없으면 받기 요청도 알림도 없다
site = Site([gift(2, 999, "남의작")])
assert claim(site) == [] and site.posts == [] and sent == []
print("2) 없음 OK")

# Scenario: 거절된 선물은 알리지 않고 이유를 남기며, 나머지는 계속 받는다(다시 보내지 않는다)
site = Site([gift(1, 101, "구독작"), gift(3, 102, "둘째작")], answers={1: {"result_code": -1, "message": "기간 만료"}}, applies={1: False})
assert [g.uid for g in claim(site)] == [3]
assert len(site.posts) == 2 and sent == [], (site.posts, sent)
assert any("구독작" in line and "기간 만료" in line for line in logs), logs
print("3) 거절 OK")

# Scenario: 응답이 끊기거나 result_code가 없으면 목록을 다시 조회해 확인한다(다시 보내지 않는다)
for answer in (None, {}):
    site = Site([gift(1, 101, "구독작")], answers={1: answer})
    assert [g.uid for g in claim(site)] == [1] and len(site.posts) == 1 and site.lists == 2, (answer, site.posts, site.lists)
    site = Site([gift(1, 101, "구독작")], answers={1: answer}, applies={1: False})
    assert claim(site) == [] and len(site.posts) == 1 and sent == [], (answer, site.posts)
print("4) 확인 OK")

# Scenario: 재조회가 오류 응답이거나 그 선물이 목록에 없으면 받은 것으로 세지 않는다(받은 선물은 is_received=true로 목록에 남는다)
for recheck in ((200, {"result_code": -1, "result": {"list": []}}), (500, {}), (200, {"result_code": 0, "result": {"list": []}})):
    site = Site([gift(1, 101, "구독작")], answers={1: None}, recheck=recheck)
    assert claim(site) == [] and len(site.posts) == 1 and sent == [], (recheck, site.posts, sent)
    assert any("확인하지 못했습니다" in line for line in logs), logs
print("4-1) 재조회 오류 OK")

# Scenario: 선물 목록을 못 받으면 아무것도 보내지 않고 로그만 남긴다
site = Site([gift(1, 101, "구독작")], list_status=500)
assert claim(site) is None and site.posts == [] and any("선물" in line for line in logs), logs
assert any("HTTP 500" in line for line in logs), logs
# 오류 코드나 모르는 응답 모양도 로그에 이유가 남는다
for body, reason in (({"result_code": -401}, "result_code=-401"), ({"result_code": 0}, "목록 없음")):
    site = Site([], recheck=(200, body)); site.lists = 1
    assert claim(site) is None and any(reason in line for line in logs), (body, logs)
print("5) 목록 실패 OK")

# Scenario: 정기 자동 다운로드는 다운로드 전에 받고, 수동 실행이나 설정을 끈 경우에는 받지 않는다
repository.upsert_new_kakao_webtoon(101, "구독작", status=repository.STATUS_ACTIVE)
repository.upsert_new_kakao_webtoon(999, "남의작", status=repository.STATUS_UNSUBSCRIBED)
discord_config.set_webhook_url("https://discord.test/hook")
order = []


async def fake_login(client):
    return True


async def fake_title(client, settings, webtoon, *args, **kwargs):
    order.append(f"download {webtoon['title_id']}")
    return None


async def fake_claim(client, series_ids):
    order.append(f"claim {sorted(series_ids)}")
    return kakao_gifts.ClaimResult([], [])


real_claim = kakao_gifts.claim_for_subscribed
kakao_gifts.claim_for_subscribed = fake_claim
kakao_page_download.client_from_saved_cookies = lambda session, timeout: client_for(Site([]))
kakao_page_download.persist_refreshed_cookies = lambda client: None
kakao_page_auth.check_login_confirmed = fake_login
kakao_download._download_kakao_title = fake_title
settings = get_settings()


def download(**kwargs):
    order.clear()
    run(kakao_download._download_kakao_subscriptions(settings, [], **kwargs))
    return order


assert download() == ["claim [101]", "download 101"], order
assert download(trigger_type=repository.JOB_TRIGGER_MANUAL) == ["download 101"], order
# 기다무 충전 시각 실행(only)도 구독작 전체의 선물을 받는다
assert download(only=[repository.get_kakao_webtoon(101)]) == ["claim [101]", "download 101"], order
kakao_gifts.set_enabled(False)
assert kakao_gifts.is_enabled() is False and download() == ["download 101"], order
kakao_gifts.set_enabled(True)
print("6) 실행 시점 OK")

# Scenario: 모든 작품이 충전 대기라 받을 게 없어도 선물은 받는다
real_waiting = kakao_download.waitfree_sync.is_waiting
kakao_download.waitfree_sync.is_waiting = lambda webtoon, now: True
assert download(skip_waiting=True) == ["claim [101]"], order
kakao_download.waitfree_sync.is_waiting = real_waiting
print("7) 충전 대기 OK")


# Scenario: 선물 받기에서 예외가 나도 다운로드는 진행한다
async def broken_claim(client, series_ids):
    raise RuntimeError("boom")


kakao_gifts.claim_for_subscribed = broken_claim
assert download() == ["download 101"], order
kakao_gifts.claim_for_subscribed = real_claim
print("8) 예외 OK")


# Scenario: 설정 API — 기본 켜짐, 끄면 저장된다
async def api():
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    repository.set_setting(kakao_gifts.SETTING_ENABLED, None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        assert (await http.get("/api/settings/kakao-gift-claim")).json() == {"enabled": True}
        assert (await http.post("/api/settings/kakao-gift-claim", json={"enabled": False})).json() == {"enabled": False}


run(api())
print("9) 설정 API OK")
