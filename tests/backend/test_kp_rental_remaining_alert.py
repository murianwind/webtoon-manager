"""완결작에서 기다무/무료 전환으로 받을 회차를 다 받고 대여권 회차만 남았을 때의 회차 목록(RunResult.rental_only_remaining)과 알림 문구."""
from app.download.kakao.engine.models import DownloadPlan, Episode, RunResult
from app.scheduler import kakao_download


def ep(number, *, blocked=True, hidden=False, free_at=None):
    return Episode(product_id=number, title=f"{number}화", number=number, subtitle=f"{number}화", is_free=False, accessible=False, page_count=1, hidden=hidden, waitfree_blocked=blocked, free_change_dt=free_at)


def result(locked, *, waitfree=True, **kwargs):
    base = dict(downloaded=[], downloaded_items=[], failed=None, plan=DownloadPlan(mode="compare", locked=locked), finished=True, waitfree_supported=waitfree)
    return RunResult(**{**base, **kwargs})


numbers = lambda r: [e.number for e in r.rental_only_remaining]
assert numbers(result([ep(89), ep(90)])) == [89, 90]
assert numbers(result([ep(3, blocked=False), ep(89)])) == []                          # 기다무로 받을 회차가 남아 있음
assert numbers(result([ep(3, blocked=False), ep(89)], waitfree=False)) == [3, 89]      # 기다무가 없는 작품
assert numbers(result([ep(3, free_at="2099-01-01T00:00:00+09:00"), ep(89)])) == []    # 무료로 바뀔 회차가 남아 있음
assert numbers(result([ep(3, hidden=True), ep(89)])) == [89]                           # 숨김 회차는 세지 않는다
assert numbers(result([ep(89)], error="x")) == [] and numbers(result([ep(89)], failed=1)) == []
assert numbers(result([ep(88), ep(89)], rental_used=[88], downloaded=[88])) == [89]     # 이번에 대여권으로 연 회차는 뺀다
assert kakao_download.rental_remaining_message("작품", result([ep(89), ep(90), ep(91)]).rental_only_remaining) == "[작품] 완결되었습니다. 대여권으로 받아야 하는 회차가 3화 남아 있습니다. (89번~91번)"
assert kakao_download.rental_remaining_message("작품", [ep(5)]) == "[작품] 완결되었습니다. 대여권으로 받아야 하는 회차가 1화 남아 있습니다. (5번)"
assert numbers(result([ep(89)], rental_skip_mode=True, rental_deferred=True)) == []      # 상한이 차서 다음 실행에서 자동으로 이어 받음
assert numbers(result([ep(89)], rental_skip_mode=True, rental_remaining=2)) == [89]    # 대여권이 남았는데 못 씀(거절 등) — 알림
assert numbers(result([ep(89)], rental_skip_mode=True, rental_remaining=0)) == [89]

# 업데이트 전에 예전 알림("N번부터 대여권 충전")을 받은 작품에도 새 알림은 한 번 간다
import asyncio
from app import db, repository
from app.notify import discord_notify
db.get_connection()
messages = []


async def fake_send(session, message):
    messages.append(message)
    return True


discord_notify.send_webhook_notification = fake_send
repository.upsert_new_kakao_webtoon(1, "작품", status=repository.STATUS_ACTIVE)
db.get_connection().execute("UPDATE kakao_webtoons SET ticket_notified_no = 89 WHERE title_id = 1")
db.get_connection().commit()
for _ in range(2):
    asyncio.run(kakao_download._notify_kakao_ticket_needed(None, repository.get_kakao_webtoon(1), result([ep(89)])))
assert len(messages) == 1, messages
print("ok")
