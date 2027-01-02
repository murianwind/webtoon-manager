"""긴 알림이 여러 조각으로 나갈 때 디스코드 속도 제한(429)에 걸리면 그 조각만 기다렸다 다시 보낸다(app/notify/discord_notify.py)."""
import asyncio

from app import db
from app.notify import discord_config, discord_notify
from fakes import AsyncResponse

db.get_connection()
discord_config.set_webhook_url("https://discord.test/hook")
waits = []
real_sleep = asyncio.sleep
async def fake_sleep(seconds): waits.append(seconds)
discord_notify.asyncio.sleep = fake_sleep


class Hook:
    def __init__(self, statuses): self.statuses, self.sent = list(statuses), []

    def post(self, url, json=None, **kwargs):
        status = self.statuses.pop(0) if self.statuses else 204
        if status == 204:
            self.sent.append(json["content"])
        return AsyncResponse(status, {}, headers={"Retry-After": "2"} if status == 429 else {})


message = "\n".join(["가" * 1500, "나" * 1500, "다" * 1500])

# Scenario: 두 번째 조각이 429 → 2초 기다리고 그 조각만 다시 — 앞 조각은 중복되지 않는다
hook = Hook([204, 429, 204, 204])
assert asyncio.run(discord_notify.send_webhook_notification(hook, message)) is True
assert [c[0] for c in hook.sent] == ["가", "나", "다"] and waits == [2.0], (waits, len(hook.sent))
print("1) 429 재시도 OK")

# Scenario: 계속 429면 정해진 횟수만 시도하고 실패를 알린다
waits.clear(); hook = Hook([429] * 20)
assert asyncio.run(discord_notify.send_webhook_notification(hook, "짧은 알림")) is False and len(waits) == 3, waits
print("2) 재시도 한도 OK")
