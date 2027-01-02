"""수동 실행의 카카오 카드 — "카카오 선물 받기"와 "카카오 이벤트 알림" 버튼(app/scheduler/kakao_manual.py)."""
import asyncio

from app import db, repository
from app.notify import discord_config, discord_notify, kakao_events
from app.core import job_status
from app.download.kakao import kakao_gifts, engine as kakao_page_download
from app.sites.kakao import kakao_page_auth
from app.download.kakao.engine.models import TodayGift
from app.scheduler import kakao_manual, report_job
from app.scheduler.split_job import JobBusy
from fakes import discord_fake

db.get_connection()
run = asyncio.run
sent = []
discord_notify.send_webhook_notification = discord_fake(sent)
kakao_gifts._DELAY_SECONDS = 0


class Client:
    """선물 목록과 받기만 흉내 내는 가짜 카카오페이지 클라이언트."""

    def __init__(self, gifts, ok=True):
        self.gifts, self.ok, self.claimed, self.gift_list_problem = gifts, ok, [], "HTTP 500"

    async def today_gifts(self):
        return self.gifts

    async def claim_gift(self, gift):
        self.claimed.append(gift.uid)
        return self.ok, "" if self.ok else "기간 만료"


current = {"client": None, "login": True, "events": ([], True)}


async def fake_login(client):
    return current["login"]


async def fake_collect(session, timeout, *, now=None, include_seen=False):
    assert include_seen is False, "새 이벤트만 보낸다"
    return current["events"]


kakao_page_download.client_from_saved_cookies = lambda session, timeout: current["client"]
kakao_page_download.persist_refreshed_cookies = lambda client: None
kakao_page_auth.check_login_confirmed = fake_login
kakao_events.collect = fake_collect


async def no_new_titles(*args, **kwargs):
    return [], []


report_job.collect_new_title_section = no_new_titles  # 거절을 확인하려고 리포트 버튼 함수를 부르므로, 혹시 시작돼도 실제 목록을 부르지 않게

repository.upsert_new_kakao_webtoon(101, "구독작", status=repository.STATUS_ACTIVE)
repository.upsert_new_kakao_webtoon(999, "남의작", status=repository.STATUS_UNSUBSCRIBED)
repository.set_setting("kakao_webtoons_enabled", "1")


def state(slot):
    st = job_status.snapshot()[slot]
    return st["status"], "\n".join(st["log"])


def press(start):
    sent.clear()

    async def go():
        await (await start())

    run(go())


# Scenario: 자동 받기를 꺼 뒀어도 버튼을 누르면 구독작의 선물을 받고, 수동 이력으로 남는다
kakao_gifts.set_enabled(False)
current["client"] = client = Client([TodayGift(1, 101, "구독작", 2), TodayGift(2, 999, "남의작", 1)])
press(kakao_manual.start_gift_claim)
status, logs = state("kakao_gift")
assert client.claimed == [1] and status == "success" and "선물 2장을 받았습니다" in logs and "1건" in logs, (client.claimed, status, logs)
entry = repository.list_job_history(limit_per_job=1)[0]
assert (entry["job_name"], entry["trigger_type"]) == ("kakao_gift", "manual"), entry
kakao_gifts.set_enabled(True)
print("1) 선물 받기 OK")

# Scenario: 받을 선물이 없으면 성공, 목록 실패·받기 실패는 실패
current["client"] = Client([])
press(kakao_manual.start_gift_claim)
assert state("kakao_gift")[0] == "success" and "받을 선물이 없습니다" in state("kakao_gift")[1], state("kakao_gift")
for client in (Client(None), Client([TodayGift(1, 101, "구독작", 1)], ok=False)):
    current["client"] = client
    press(kakao_manual.start_gift_claim)
    assert state("kakao_gift")[0] == "error", state("kakao_gift")
print("2) 결과 OK")

# Scenario: 관리 꺼짐, 쿠키 없음, 로그인 풀림이면 받지 않고 이유를 남긴다
for setup, reason in ((("0", Client([]), True), "카카오웹툰 관리"), (("1", None, True), "쿠키"), (("1", Client([]), False), "로그인이 풀려")):
    repository.set_setting("kakao_webtoons_enabled", setup[0])
    current["client"], current["login"] = setup[1], setup[2]
    press(kakao_manual.start_gift_claim)
    assert state("kakao_gift")[0] == "error" and reason in state("kakao_gift")[1], (reason, state("kakao_gift"))
repository.set_setting("kakao_webtoons_enabled", "1")
current["login"] = True
print("3) 조건 OK")


# Scenario: 카카오 다운로드/리포트가 도는 중이면 시작하지 않는다
async def busy(lock, start, word):
    async with lock:
        try:
            await start()
        except JobBusy as e:
            assert word in str(e), e
        else:
            raise AssertionError("JobBusy가 나야 한다")


run(busy(kakao_page_download.download_lock, kakao_manual.start_gift_claim, "카카오 다운로드"))
run(busy(report_job.JOB.lock, kakao_manual.start_event_alert, "다운로드 리포트"))
print("4) 겹침 OK")

# Scenario: 이벤트 알림 — 설정이 꺼져 있어도 누르면 새 이벤트를 보내고 알린 것으로 기록한다
discord_config.set_webhook_url("https://discord.test/hook")
kakao_events.set_enabled(False)
event = kakao_events.Event("k1", "구독중", "구독작", "기획전", "3다무", "https://page.kakao.com/x")
current["events"] = ([event], True)
press(kakao_manual.start_event_alert)
assert state("kakao_event")[0] == "success" and len(sent) == 1 and "구독작" in sent[0], (state("kakao_event"), sent)
assert kakao_events._state.load()["sent"] == ["k1"]
current["events"] = ([], False)
press(kakao_manual.start_event_alert)
assert state("kakao_event")[0] == "error" and "새 이벤트가 없습니다" in state("kakao_event")[1] and "일부" in state("kakao_event")[1], state("kakao_event")  # 다 확인하지 못했고 보낸 것도 없으면 실패
assert len(sent) == 1 and "실패" in sent[0], sent
print("5) 이벤트 OK")

# Scenario: 웹훅이 없으면 보내지 않고 이유를 남긴다
repository.set_setting(discord_config._KEY_WEBHOOK_URL, None)
current["events"] = ([event], True)
press(kakao_manual.start_event_alert)
assert state("kakao_event")[0] == "error" and "웹훅" in state("kakao_event")[1] and sent == [], state("kakao_event")
print("6) 웹훅 OK")


# Scenario: API — 시작하면 started, 겹치면 409
async def api():
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    current["client"] = Client([])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        for path in ("/api/jobs/kakao-gift/run", "/api/jobs/kakao-event/run"):
            assert (await http.post(path)).json() == {"status": "started"}, path
            await asyncio.sleep(0.2)
        async with kakao_page_download.download_lock:
            assert (await http.post("/api/jobs/kakao-gift/run")).status_code == 409


run(api())
print("7) API OK")


# Scenario: 이벤트 알림·선물 받기가 잠금을 잡고 있을 때, 다른 버튼의 거절 사유가 "정기"·"자동" 실행으로 잘못 안내되지 않는다
async def wrong_reason():
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    discord_config.set_webhook_url("https://discord.test/hook")
    gate = asyncio.Event()

    async def slow(*args, **kwargs):
        await gate.wait()
        return [], True

    original_collect, kakao_events.collect = kakao_events.collect, slow
    original_load, kakao_page_auth.load_cookies = kakao_page_auth.load_cookies, lambda: {"k": "v"}
    task = await kakao_manual.start_event_alert()
    try:
        await report_job.start_report_manual()
    except JobBusy as e:
        assert "정기" not in str(e) and "다운로드 리포트" in str(e), e
    else:
        raise AssertionError("JobBusy가 나야 한다")
    gate.set()
    await task
    kakao_events.collect = original_collect

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        async with kakao_page_download.download_lock:
            res = await http.post("/api/kakao-manual/run", json={"series_id": 101, "numbers": [1], "use_rental_tickets": False})
    assert res.status_code == 409 and "자동 다운로드" not in res.json()["detail"] and "선물 받기" in res.json()["detail"], res.json()
    kakao_page_auth.load_cookies = original_load


run(wrong_reason())
print("8) 거절 사유 OK")

# Scenario: 설정 읽기가 예외를 내도 상태가 "실행 중"에 멈추지 않고 다시 누를 수 있다
original_get = repository.get_setting


def broken(key, *args, **kwargs):
    if key == "kakao_webtoons_enabled":
        raise RuntimeError("DB 오류")
    return original_get(key, *args, **kwargs)


repository.get_setting = broken
current["client"] = Client([])
press(kakao_manual.start_gift_claim)
assert state("kakao_gift")[0] == "error" and "DB 오류" in state("kakao_gift")[1], state("kakao_gift")
repository.get_setting = original_get
press(kakao_manual.start_gift_claim)
assert state("kakao_gift")[0] == "success", state("kakao_gift")
print("9) 설정 오류 OK")

# Scenario: 디스코드 전송이 실패하면 오류로 남고, 알린 것으로 기록하지 않는다
discord_notify.send_webhook_notification = discord_fake(sent, result=False)
report_job.discord_notify.send_webhook_notification = discord_notify.send_webhook_notification
current["events"] = ([kakao_events.Event("k2", "구독중", "구독작", "기획전", "선물", "https://page.kakao.com/y")], True)
press(kakao_manual.start_event_alert)
assert state("kakao_event")[0] == "error" and "k2" not in kakao_events._state.load()["sent"], state("kakao_event")
print("10) 전송 실패 OK")
