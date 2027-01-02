"""완결 알림의 디스코드 버튼: 네이버·카카오 × 구독해제/알람 제외의 동작을 고정한다."""
import asyncio

import discord

from app import db, repository
from app.notify import discord_bot

db.get_connection()


class Resp:
    def __init__(self): self.msgs, self.edits, self._done = [], [], False
    async def send_message(self, content, ephemeral=False): self.msgs.append((content, ephemeral)); self._done = True
    async def edit_message(self, content=None, view="unset"): self.edits.append((content, view)); self._done = True
    def is_done(self): return self._done


class Inter:
    def __init__(self, custom_id, type_=discord.InteractionType.component):
        self.type = type_; self.data = {"custom_id": custom_id}; self.response = Resp()


async def main():
    bot = discord_bot.CompletionBotClient(1)

    async def click(custom_id, **kw):
        inter = Inter(custom_id, **kw); await bot.on_interaction(inter); return inter.response

    def naver(tid):
        repository.upsert_new(title_id=tid, title=f"네이버{tid}", added_source=repository.SOURCE_MANUAL); repository.mark_finished(tid)

    def kakao(sid):
        repository.upsert_new_kakao_webtoon(sid, f"카카오{sid}", status=repository.STATUS_ACTIVE); repository.set_kakao_finished(sid, True)

    # ── 1. 구독해제 ──
    naver("1"); kakao(1)
    r = await click("webtoon_unsubscribe:1")
    assert r.edits == [("✅ **네이버1** 구독해제했습니다.", None)] and r.msgs == [], (r.edits, r.msgs)
    assert repository.get("1").status == "unsubscribed" and repository.get_kakao_webtoon(1)["status"] == "active"     # 같은 번호의 다른 플랫폼은 그대로
    r = await click("kakao_unsubscribe:1")
    assert r.edits == [("✅ **[카카오] 카카오1** 구독해제했습니다.", None)] and repository.get_kakao_webtoon(1)["status"] == "unsubscribed"
    print("1) 구독해제 OK")

    # ── 2. 알람 제외 ──
    naver("2"); kakao(2)
    r = await click("webtoon_ack:2")
    assert r.edits == [("🔕 **네이버2** 완결 알림을 껐습니다 (구독은 유지됩니다).", None)], r.edits
    assert repository.get("2").finish_ack and repository.get("2").status == "active" and not repository.get_kakao_webtoon(2)["finish_ack"]
    r = await click("kakao_ack:2")
    assert r.edits == [("🔕 **[카카오] 카카오2** 완결 알림을 껐습니다 (구독은 유지됩니다).", None)], r.edits
    assert repository.get_kakao_webtoon(2)["finish_ack"] and repository.get_kakao_webtoon(2)["status"] == "active"
    print("2) 알람 제외 OK")

    # ── 3. 없는 작품 ──
    for custom_id in ("webtoon_unsubscribe:999", "webtoon_ack:999", "kakao_unsubscribe:999", "kakao_ack:999"):
        r = await click(custom_id)
        assert r.msgs == [("이미 처리된 웹툰입니다.", True)] and r.edits == [], (custom_id, r.msgs, r.edits)
    print("3) 없는 작품 안내 OK")

    # ── 4. 잘못된 값, 우리 버튼이 아닌 상호작용 ──
    r = await click("kakao_ack:abc"); assert r.msgs == [("처리 중 오류가 발생했습니다.", True)]
    for custom_id, kw in (("other:1", {}), ("", {}), ("webtoon_ack:1", {"type_": discord.InteractionType.ping})):
        r = await click(custom_id, **kw); assert r.msgs == [] and r.edits == [], custom_id
    assert not repository.get("1").finish_ack
    print("4) 잘못된 값·다른 상호작용 OK")


asyncio.run(main())
