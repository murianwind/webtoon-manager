"""네이버 완결 알림은 받을 수 있는(무료) 회차를 다 받은 뒤에만 보낸다. 남은 유료 회차가 있으면 알림에 적는다."""
import asyncio

from app import db, repository
from app.notify import discord_bot
from app.sites.naver import naver_api
from app.models import EpisodeInfo
from app.scheduler import discovery_job

db.get_connection()
run = asyncio.run
sent = []


async def fake_prompt(title_id, title, platform="naver", note=""):
    sent.append((title_id, note))
    return True


EPISODES = {
    "1": [EpisodeInfo(n, f"{n}화", False) for n in (1, 2, 3)],                                        # 전부 무료
    "2": [EpisodeInfo(1, "1화", False), EpisodeInfo(2, "2화", True), EpisodeInfo(3, "3화", True)],     # 유료 2화
    "3": [],                                                                                           # 목록을 못 받음
}


async def fake_episodes(session, title_id, cookies, timeout):
    if title_id == "4":
        raise naver_api.NaverApiError("x")
    return EPISODES[title_id]


discord_bot.send_completion_prompt = fake_prompt
naver_api.fetch_all_episodes = fake_episodes
for title_id in "1234":
    repository.upsert_new(title_id=title_id, title=f"작품{title_id}", added_source=repository.SOURCE_MANUAL)
    repository.mark_finished(title_id)
repository.update_last_downloaded_no("1", 2)

run(discovery_job._notify_newly_finished())
assert sent == [] and not repository.get("1").finish_notified, sent      # 덜 받았으면 보내지 않고 기록도 안 한다

repository.update_last_downloaded_no("1", 3)
repository.update_last_downloaded_no("2", 1)
run(discovery_job._notify_newly_finished())
assert sent == [("1", ""), ("2", "남은 유료 회차 2화는 받을 수 없습니다.")], sent
assert repository.get("1").finish_notified and not repository.get("3").finish_notified and not repository.get("4").finish_notified

run(discovery_job._notify_newly_finished())
assert len(sent) == 2


async def bot_not_ready(title_id, title, platform="naver", note=""):
    return False


discord_bot.send_completion_prompt = bot_not_ready
repository.upsert_new(title_id="5", title="작품5", added_source=repository.SOURCE_MANUAL)
repository.mark_finished("5")
EPISODES["5"] = EPISODES["1"]
repository.update_last_downloaded_no("5", 3)
run(discovery_job._notify_newly_finished())
assert not repository.get("5").finish_notified                            # 전송에 실패하면 기록하지 않아 다음에 다시 보낸다
print("ok")
