"""카카오 선물 받기·이벤트 알림의 실행 이력(정기/기다무/수동)과 "없음/실패" 디스코드 안내(app/notify/kakao_notices.py)."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, repository
from app.notify import discord_config, discord_notify, kakao_events
from app.core import job_status
from app.download.kakao import kakao_gifts, engine as kakao_page_download, waitfree_sync
from app.sites.kakao import kakao_page_auth
from app.config import get_settings
from app.download.kakao.engine.models import TodayGift
from app.scheduler import kakao_download, kakao_manual, report_job, waitfree_job
from fakes import discord_fake

db.get_connection()
run = asyncio.run
sent = []
discord_notify.send_webhook_notification = discord_fake(sent)
kakao_gifts._DELAY_SECONDS = 0
NOON = datetime.now(timezone(timedelta(hours=9))).replace(hour=12, minute=0, second=0, microsecond=0).astimezone(timezone.utc)  # 오늘 한국시간 낮 12시 — 하루 한 번 기록은 실제 날짜를 쓰므로 날짜를 고정하면 그날이 지난 뒤 실패한다
current = {"gifts": [], "login": True, "events": ([], True), "collect_error": False}


class Client:
    gift_list_problem = "HTTP 500"

    async def today_gifts(self):
        return current["gifts"]

    async def claim_gift(self, gift):
        return True, ""


async def fake_login(client):
    return current["login"]


async def fake_title(client, settings, webtoon, *args, **kwargs):
    return None


async def fake_collect(session, timeout, *, now=None, include_seen=False):
    if current["collect_error"]:
        raise RuntimeError("조회 실패")
    return current["events"]


async def no_new_titles(*args, **kwargs):
    return [], []


kakao_page_download.client_from_saved_cookies = lambda session, timeout: Client()
kakao_page_download.persist_refreshed_cookies = lambda client: None
kakao_page_auth.check_login_confirmed = fake_login
kakao_download._download_kakao_title = fake_title
kakao_events.collect = fake_collect
report_job.collect_new_title_section = no_new_titles
repository.upsert_new_kakao_webtoon(101, "구독작", status=repository.STATUS_ACTIVE)
repository.set_setting("kakao_webtoons_enabled", "1")
discord_config.set_webhook_url("https://discord.test/hook")


def history(job):
    return sorted((e for e in repository.list_job_history(limit_per_job=50) if e["job_name"] == job), key=lambda e: e["id"])


def last(job):
    e = history(job)[-1]
    return e["status"], e["trigger_type"], "\n".join(e["log"])


def reset():
    sent.clear()
    repository.clear_job_history()
    for job in ("kakao_gift", "kakao_event"):
        for kind in ("none", "failed"):
            repository.set_setting(f"kakao_notice_date:{job}:{kind}", None)
    repository.set_setting("kakao_pending_notices", None)


def scheduled_download():
    run(kakao_download._download_kakao_subscriptions(get_settings(), []))


# Scenario: 정기 자동 받기 — 시도할 때마다 이력이 남고, "없음"은 하루 한 번만 디스코드로 보낸다
reset()
scheduled_download(); scheduled_download()
assert len(history("kakao_gift")) == 2 and last("kakao_gift")[:2] == ("success", "scheduled") and "받을 선물이 없습니다" in last("kakao_gift")[2], history("kakao_gift")
assert len(sent) == 1 and "받을 선물이 없습니다" in sent[0], sent
print("1) 없음 OK")

# Scenario: "없음"을 이미 보낸 날에도 실패는 한 번 알린다. 받으면 지금처럼 매번 알린다
sent.clear(); current["gifts"] = None
scheduled_download(); scheduled_download()
assert last("kakao_gift")[0] == "error" and "HTTP 500" in last("kakao_gift")[2], last("kakao_gift")
assert len(sent) == 1 and "실패" in sent[0] and "HTTP 500" in sent[0], sent
sent.clear(); current["gifts"] = [TodayGift(1, 101, "구독작", 2)]
scheduled_download()
assert last("kakao_gift")[0] == "success" and "구독작" in last("kakao_gift")[2] and len(sent) == 1 and "1건" in sent[0], (last("kakao_gift"), sent)
print("2) 실패·성공 OK")

# Scenario: 로그인이 풀려 시도하지 못한 것도 실패 이력으로 남는다
reset(); current["login"] = False
scheduled_download()
assert last("kakao_gift")[0] == "error" and "로그인" in last("kakao_gift")[2], last("kakao_gift")
current["login"] = True
print("3) 로그인 풀림 OK")

# Scenario: 발송하지 않는 시간에는 이력만 남기고, 그 뒤 첫 시도에 보낸다
from app.notify import report_dispatch

reset(); current["gifts"] = []
real_quiet, report_dispatch.is_quiet = report_dispatch.is_quiet, lambda now: True
scheduled_download()
assert sent == [] and len(history("kakao_gift")) == 1, sent
report_dispatch.is_quiet = real_quiet
scheduled_download()
assert len(sent) == 1, sent
print("4) 발송하지 않는 시간 OK")

# Scenario: 기다무 충전 시각 다운로드는 다운로드 이력도 선물 이력도 "기다무"로 남는다
reset()
waitfree_sync.is_enabled = lambda: True
waitfree_sync.due_webtoons = lambda now: [repository.get_kakao_webtoon(101)]
run(waitfree_job.run_waitfree_due_job())
assert last("download")[1] == "waitfree" and last("kakao_gift")[1] == "waitfree", (history("download"), history("kakao_gift"))
job_status.start("download")
job_status.finish("download", success=True)
assert last("download")[1] == "scheduled", "다음 정기 실행은 다시 정기"
print("5) 기다무 OK")


# Scenario: 이벤트 단독 발송 — 없음·실패·성공이 모두 이력에 남는다
def event_alert():
    run(report_job.send_event_alert(NOON))


reset()
event_alert(); event_alert()
assert len(history("kakao_event")) == 2 and last("kakao_event")[:2] == ("success", "scheduled"), history("kakao_event")
assert len(sent) == 1 and "새 이벤트가 없습니다" in sent[0], sent
sent.clear(); current["collect_error"] = True
event_alert(); event_alert()
assert last("kakao_event")[0] == "error" and "조회 실패" in last("kakao_event")[2] and len(sent) == 1 and "실패" in sent[0], (last("kakao_event"), sent)
current["collect_error"] = False
sent.clear(); repository.set_setting("kakao_notice_date:kakao_event:failed", None); current["events"] = ([], False)
event_alert()
assert last("kakao_event")[0] == "error" and "일부" in last("kakao_event")[2] and len(sent) == 1, (last("kakao_event"), sent)
event = kakao_events.Event("k1", "구독중", "구독작", "기획전", "3다무", "https://page.kakao.com/x")
sent.clear(); current["events"] = ([event], True)
event_alert()
assert last("kakao_event")[0] == "success" and "1건" in last("kakao_event")[2] and len(sent) == 1 and "구독작" in sent[0], (last("kakao_event"), sent)
print("6) 이벤트 단독 OK")

# Scenario: 다운로드 리포트에 얹어 보낼 때도 같은 이력·안내가 남는다(테스트 발송은 남기지 않는다)
rows = [{"status": "success", "title_name": "구독작", "title_id": "101", "episode_no": 1, "subtitle": "", "platform": "kakao", "error_msg": "", "downloaded_at": NOON.isoformat()}]
report_job._select_report_rows = lambda test, until: (rows, False)


async def fake_message(*args, **kwargs):
    return None


report_job._send_message = fake_message
report_job.report_seen.remember_rows = lambda rows: None
kakao_events.SCHEDULE.should_attach = lambda now: True


def batch_report(test=False):
    async def go():
        job_status.start("report")
        await report_job._run_report(test=test, until=NOON.isoformat(), now=NOON, slot="report")

    run(go())


for events, error, status, word in ((([], True), False, "success", "새 이벤트가 없습니다"), (([event], True), False, "success", "1건"), (([], True), True, "error", "조회 실패")):
    reset(); current["events"], current["collect_error"] = events, error
    batch_report()
    assert last("kakao_event")[0] == status and word in last("kakao_event")[2], (word, history("kakao_event"))
    assert len(sent) == (0 if events[0] else 1), (word, sent)
reset(); current["events"], current["collect_error"] = ([], True), False
batch_report(test=True)
assert history("kakao_event") == [] and sent == [], (history("kakao_event"), sent)
print("7) 리포트에 얹기 OK")


def press(start):
    async def go():
        await (await start())

    run(go())


# Scenario: 버튼 실행은 "없음/실패"를 누를 때마다 보낸다
reset(); current["gifts"] = []
press(kakao_manual.start_gift_claim); press(kakao_manual.start_gift_claim)
press(kakao_manual.start_event_alert); press(kakao_manual.start_event_alert)
assert len(sent) == 4, sent
assert last("kakao_gift")[1] == "manual" and len(history("kakao_gift")) == 2, history("kakao_gift")
sent.clear(); current["gifts"] = None; current["collect_error"] = True
press(kakao_manual.start_gift_claim); press(kakao_manual.start_event_alert)
assert len(sent) == 2 and all("실패" in m for m in sent), sent
assert last("kakao_event")[0] == "error", last("kakao_event")
current["collect_error"] = False
print("8) 버튼 OK")

# Scenario: 재시작해도 수동 실행 화면에는 버튼 실행 결과만 되살아난다
reset(); current["gifts"] = []
press(kakao_manual.start_gift_claim)
current["gifts"] = None
scheduled_download()
job_status._statuses["kakao_gift"] = job_status._JobStatus()
job_status.restore_last_runs()
assert job_status.snapshot()["kakao_gift"]["status"] == "success", job_status.snapshot()["kakao_gift"]
print("9) 복원 OK")


# Scenario: 그날 이미 선물을 받았거나 이벤트를 보냈으면, 다시 확인해서 새것이 없어도 "없다"고 보내지 않는다(이력은 남긴다)
kakao_events.SCHEDULE.should_attach = lambda now: False
reset(); current["collect_error"] = False
current["gifts"] = [TodayGift(2, 101, "구독작", 1)]
scheduled_download()
current["gifts"] = []
scheduled_download()
assert len(history("kakao_gift")) == 2 and len(sent) == 1 and "1건" in sent[0], sent
sent.clear(); current["events"] = ([event], False)
event_alert()
current["events"] = ([], True)
event_alert()
assert len(history("kakao_event")) == 2 and len(sent) == 1 and "구독작" in sent[0], sent
reset(); current["events"] = ([event], True)
press(kakao_manual.start_event_alert)  # 버튼으로 보낸 날의 자동 확인도 같다
current["events"] = ([], True)
sent.clear(); run(report_job.send_event_alert())
assert sent == [], sent
print("9-2) 보낸 날 OK")

# Scenario: 다운로드 리포트가 일부만 실어 보낸 뒤 단독 재확인에서 새것이 없어도 "없다"고 보내지 않는다
kakao_events.SCHEDULE.should_attach = lambda now: True
reset(); current["events"] = ([event], False)
batch_report()
current["events"] = ([], True)
event_alert()
assert [e["status"] for e in history("kakao_event")] == ["success", "success"] and sent == [], (history("kakao_event"), sent)
print("9-3) 리포트 뒤 재확인 OK")

# Scenario: 발송하지 않는 시간의 선물 결과(받음·실패·없음)는 보관했다가 그 뒤 첫 다운로드 리포트를 보낼 때 함께 보낸다. 받은 것이 있으면 "없음"은 버린다
from datetime import timedelta

from app.scheduler import report_tick

kakao_events.SCHEDULE.should_attach = lambda now: False
loud = discord_notify.send_webhook_notification


def quiet(on):
    report_dispatch.is_quiet = (lambda now: True) if on else real_quiet_off


real_quiet_off = lambda now: False
reset(); quiet(True)
current["gifts"] = []; scheduled_download()
current["gifts"] = [TodayGift(3, 101, "구독작", 1)]; scheduled_download()
current["gifts"] = None; scheduled_download(); scheduled_download()
current["gifts"] = []; scheduled_download()
assert sent == [] and len(history("kakao_gift")) == 5, sent
batch_report()
assert sent == [], "발송하지 않는 시간에는 보관한 것을 내보내지 않는다"
quiet(False)
batch_report(test=True)
assert sent == [], "테스트 발송은 보관한 것을 내보내지 않는다"
batch_report()
assert len(sent) == 2 and "1건" in sent[0] and "구독작 · 1장" in sent[0] and "실패" in sent[1] and "HTTP 500" in sent[1], sent
sent.clear(); batch_report()
assert sent == [], "한 번 보낸 것은 다시 보내지 않는다"
print("11) 보관 후 리포트와 함께 OK")

# Scenario: 보관한 것이 "없음"뿐이면 첫 리포트에서 한 번 보내고, 그날 뒤이은 시도에서는 다시 보내지 않는다
reset(); quiet(True); current["gifts"] = []; scheduled_download(); scheduled_download()
quiet(False); batch_report(); scheduled_download()
assert len(sent) == 1 and "받을 선물이 없습니다" in sent[0], sent
print("12) 없음 보관 OK")

# Scenario: 발송하지 않는 시간이 끝난 뒤 30분 안에 리포트가 없으면 따로 보낸다
reset(); quiet(True); scheduled_download()
run(report_tick.run_report_tick(NOON - timedelta(hours=1)))
quiet(False)
run(report_tick.run_report_tick(NOON))
run(report_tick.run_report_tick(NOON + timedelta(minutes=29)))
assert sent == [], sent
run(report_tick.run_report_tick(NOON + timedelta(minutes=30)))
run(report_tick.run_report_tick(NOON + timedelta(minutes=31)))
assert len(sent) == 1 and "받을 선물이 없습니다" in sent[0], sent
print("13) 리포트 없는 날 OK")

# Scenario: 보관한 것의 전송이 실패하면 남겨 두었다가 10분 뒤 다시 보낸다
reset(); quiet(True); scheduled_download(); quiet(False)
async def refuse(session, message):
    return False


discord_notify.send_webhook_notification = refuse
run(report_tick.run_report_tick(NOON))
run(report_tick.run_report_tick(NOON + timedelta(minutes=30)))
discord_notify.send_webhook_notification = loud
run(report_tick.run_report_tick(NOON + timedelta(minutes=31)))
assert sent == [], sent
run(report_tick.run_report_tick(NOON + timedelta(minutes=40)))
assert len(sent) == 1, sent
print("14) 전송 실패 재시도 OK")

# Scenario: 리포트 뒤의 전송이 실패해도 30분이 아니라 10분 뒤에 다시 보낸다
reset(); quiet(True); scheduled_download(); quiet(False)
discord_notify.send_webhook_notification = refuse
batch_report()
discord_notify.send_webhook_notification = loud
run(report_tick.run_report_tick(NOON + timedelta(minutes=9)))
assert sent == [], sent
run(report_tick.run_report_tick(NOON + timedelta(minutes=10)))
assert len(sent) == 1, sent
print("14-1) 리포트 경로 재시도 OK")

# Scenario: 계속 거절당하면 리포트와 같은 횟수까지만 시도하고 보관분을 버린다
reset(); quiet(True); scheduled_download(); quiet(False)
tries = []


async def count_refuse(session, message):
    tries.append(message)
    return False


discord_notify.send_webhook_notification = count_refuse
for i in range(report_dispatch.MAX_SEND_ATTEMPTS + 6):
    run(report_tick.run_report_tick(NOON + timedelta(minutes=10 * i)))
discord_notify.send_webhook_notification = loud
assert len(tries) == report_dispatch.MAX_SEND_ATTEMPTS, len(tries)
batch_report()
assert sent == [], sent
print("14-2) 재시도 상한 OK")

# Scenario: 실패는 바로 보내되 같은 사유는 하루 한 번, 새 사유는 바로 보낸다
reset(); current["gifts"] = None
scheduled_download(); scheduled_download()
current["login"] = False; scheduled_download(); scheduled_download()
current["login"] = True; scheduled_download()
notices = [m for m in sent if "카카오 선물" in m]  # 로그인 풀림 경고(쿠키 만료)는 따로 나가는 알림이다
assert len(notices) == 2 and "HTTP 500" in notices[0] and "로그인" in notices[1], sent
print("15) 사유별 실패 OK")

# Scenario: 버튼 실행은 발송하지 않는 시간에도 바로 보내고, 받았으면 보관한 "없음"을 버린다
reset(); quiet(True); current["gifts"] = []; scheduled_download()
current["gifts"] = [TodayGift(4, 101, "구독작", 1)]
press(kakao_manual.start_gift_claim)
assert len(sent) == 1 and "1건" in sent[0], sent
sent.clear(); quiet(False); batch_report()
assert sent == [], sent
report_dispatch.is_quiet = real_quiet
print("16) 버튼·없음 버림 OK")

# Scenario: 실행 이력은 "기다무"로도 거를 수 있다
async def api():
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as http:
        res = await http.get("/api/jobs/history", params={"trigger_type": "waitfree"})
    assert res.status_code == 200, res.text


run(api())
print("10) API OK")
