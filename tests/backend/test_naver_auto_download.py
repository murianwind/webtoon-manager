"""네이버 자동 다운로드(한 작품) 특성 테스트 — 건너뛰는 조건, 성인 쿠키, 폴더 기준 갱신, 순서/이력, 실패 시 중단, 배치 휴식."""
import asyncio
from types import SimpleNamespace as NS

from app import db, repository, scheduler
from app.core import job_status
from app.download import comicinfo
from app.sites.naver import naver_api, cookie_health
db.get_connection()

import tempfile
DL = tempfile.mkdtemp()   # 실제로 폴더가 만들어지는 경로 — 시스템 루트(/dl)가 아니라 임시 폴더를 쓴다(일반 사용자 권한의 CI에서도 되도록)
S = NS(request_timeout_seconds=5, cookie_file_path=DL + "/cookies.json", folder_zero_fill=4, image_zero_fill=3, max_concurrent_downloads=2, delay_seconds=0,
       max_new_episodes_per_title=2, batch_rest_minutes=7, download_root=DL)
EP = lambda n: NS(episode_no=n, subtitle=f"{n}화")
state = {}
async def fake_info(session, title_id, timeout): return state["info"]
async def fake_all(session, title_id, cookies, timeout): state["cookies_used"] = cookies; return state["episodes"]
async def fake_single(**kw):
    state["attempts"].append(kw["episode"].episode_no); state["download_kw"] = kw
    return kw["episode"].episode_no not in state["fail"], None
async def fake_cover(session, d, info, t): state["cover"] += 1
sleeps = []
async def fake_sleep(x):
    sleeps.append(x)
    if x: state.setdefault("xml_at_rest", list(state["xml"]))
naver_api.fetch_title_info = fake_info; naver_api.fetch_all_episodes = fake_all; naver_api.free_episodes_only = lambda eps: list(eps)
scheduler.naver_download.download_single_episode = fake_single; scheduler.naver_download.zip_episode_folders = lambda d: state["zips"].append(str(d))
scheduler.naver_download.find_last_downloaded_episode_no = lambda d, eps, **kw: state["folder_last"]
scheduler.naver_download.get_adult_cookies = lambda path: state["adult_cookies"]
scheduler.naver_download.get_login_cookies = lambda path: state["login_cookies"]
comicinfo.write_comicinfo_file = lambda d, info: state["xml"].append(info.title_name)
comicinfo.needs_comicinfo = lambda d: True; comicinfo.download_cover_image = fake_cover
asyncio.sleep = fake_sleep

def reset(**kw):
    state.update(info=NS(title_name="작품", is_adult=False, webtoon_type="WEBTOON"), episodes=[], fail=set(), attempts=[], zips=[], xml=[], cover=0, folder_last=0, adult_cookies={}, login_cookies={}, cookies_used=None, download_kw=None)
    state.update(kw); state.pop("xml_at_rest", None); sleeps.clear(); job_status.start("download")
async def run(title_id="1", tracker=None, failures=None):
    failures = [] if failures is None else failures
    await scheduler._download_new_episodes_for_one(None, S, title_id, tracker or cookie_health.AdultFetchTracker(), failures); return failures
def rests(): return [x for x in sleeps if x]     # 회차 사이 대기(0초)는 제외하고 배치 휴식만
def clear_history():
    with db.write_transaction() as cx: cx.execute("DELETE FROM episode_history")
def logs(): return "\n".join(job_status.snapshot()["download"]["log"])
def history(): return [(r["episode_no"], r["status"]) for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == "1"]

async def main():
    repository.upsert_new(title_id="1", title="작품")
    get = lambda: repository.get("1")

    # ── 1. 대상이 아니면 아무것도 안 한다 ──
    reset(); await run("999"); assert state["attempts"] == [] and state["xml"] == []                               # 모르는 작품
    repository.set_status("1", repository.STATUS_UNSUBSCRIBED); reset(episodes=[EP(1)]); await run(); assert state["attempts"] == [] and state["xml"] == []   # 구독 중이 아님
    repository.set_status("1", repository.STATUS_ACTIVE)
    reset(info=None); await run(); assert "정보 조회 실패, 건너뜀" in logs() and state["xml"] == []                   # 정보 조회 실패
    print("1) 건너뛰는 조건 OK")

    # ── 2. 성인 웹툰: 쿠키 없으면 건너뜀 / 있으면 쿠키로 받고 쿠키 만료 감지용으로 회차 수를 기록 ──
    reset(info=NS(title_name="작품", is_adult=True, webtoon_type="WEBTOON"), episodes=[EP(1)]); await run()
    assert "성인 웹툰 인증 쿠키 없음, 건너뜀" in logs() and state["attempts"] == [] and get().is_adult is True
    tracker = cookie_health.AdultFetchTracker(); recorded = []; tracker.record = lambda n: recorded.append(n)
    reset(info=NS(title_name="작품", is_adult=True, webtoon_type="WEBTOON"), episodes=[EP(1), EP(2)], adult_cookies={"NID": "x"}); await run(tracker=tracker)
    assert recorded == [2] and state["cookies_used"] == {"NID": "x"} and state["attempts"] == [1, 2]
    repository.update_last_downloaded_no("1", 0); repository.update_is_adult("1", False)
    print("2) 성인 웹툰 OK")

    # ── 2-1. 감상 기록: 일반 웹툰도 로그인 쿠키가 있으면 회차 페이지 요청에만 실어 보낸다(네이버는 로그인한 사용자가 회차를 열면 감상 기록을 남긴다) — 목록 조회/이미지에는 보내지 않는다 ──
    login = {"NID_AUT": "a", "NID_SES": "s"}
    reset(episodes=[EP(1)], login_cookies=login); await run()
    kw = state["download_kw"]; assert kw["page_cookies"] == login and kw["cookies"] == {} and state["cookies_used"] == {} and state["attempts"] == [1], (kw, state["cookies_used"])
    reset(episodes=[EP(1)]); repository.update_last_downloaded_no("1", 0); await run()          # 쿠키가 없으면 예전과 똑같이(로그인 없이) 받는다
    assert state["download_kw"]["page_cookies"] == {} and state["download_kw"]["cookies"] == {} and state["attempts"] == [1]
    repository.update_last_downloaded_no("1", 0)
    reset(info=NS(title_name="작품", is_adult=True, webtoon_type="WEBTOON"), episodes=[EP(1)], adult_cookies={"NID": "x"}, login_cookies=login); await run()
    assert state["download_kw"]["page_cookies"] == {"NID": "x"} and state["download_kw"]["cookies"] == {"NID": "x"}, "성인 웹툰은 성인 인증 쿠키가 회차 페이지에도 그대로 간다"
    repository.update_last_downloaded_no("1", 0); repository.update_is_adult("1", False)
    print("2-1) 감상 기록용 로그인 쿠키 OK")

    # ── 3. 받을 게 없으면: 폴더 기준으로 마지막 회차만 갱신 — 정보 파일/표지는 새 회차를 받았을 때만(카카오와 같은 규칙) ──
    repository.update_last_downloaded_no("1", 1)
    reset(episodes=[EP(1), EP(2), EP(3)], folder_last=3); await run()
    assert state["attempts"] == [] and get().last_downloaded_no == 3 and get().latest_episode_no == 3                # DB(1)보다 폴더(3)가 앞서면 폴더 기준으로
    assert "폴더 확인 결과 3화까지 완료 (DB 기록 1화에서 갱신)" in logs() and state["xml"] == [] and state["cover"] == 0 and "새 회차" not in logs()
    print("3) 받을 게 없을 때 OK")

    # ── 4. 새 회차: 번호순으로 받고 압축 + 이력 + 마지막 회차 갱신 (상한 2개씩, 배치 사이 휴식) ──
    repository.update_last_downloaded_no("1", 0); clear_history()
    reset(episodes=[EP(n) for n in range(1, 6)]); await run()
    assert state["attempts"] == [1, 2, 3, 4, 5] and len(state["zips"]) == 5 and get().last_downloaded_no == 5
    assert sorted(history()) == [(n, "success") for n in range(1, 6)] and state["xml"] == ["작품"] and state["cover"] == 1
    assert {r["trigger_type"] for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == "1"} == {"scheduled"}      # 정기 다운로드로 받은 이력은 "정기"로 남는다
    assert state["xml_at_rest"] == ["작품"], "첫 배치를 받고 쉬는 동안에도 정보 파일이 있다"
    assert rests() == [7 * 60, 7 * 60] and "새 회차 5개 다운로드 시작" in logs() and "2화 받음, 남은 3화는 7분 쉬었다가 이어받기" in logs()   # 2+2+1 → 배치 사이 휴식 2번
    kw = state["download_kw"]; assert kw["title_id"] == "1" and kw["folder_zero_fill"] == 4 and kw["image_zero_fill"] == 3 and kw["max_concurrent_downloads"] == 2 and kw["download_root"] == DL
    print("4) 새 회차 다운로드 OK (순서, 압축, 이력, 배치 휴식)")

    # ── 4-1. 실행 화면의 "수동 실행"으로 돈 경우는 같은 이력이 "수동"으로 남는다(성공도 실패도) ──
    repository.update_last_downloaded_no("1", 0); clear_history()
    reset(episodes=[EP(n) for n in range(1, 4)], fail={2})
    await scheduler._download_new_episodes_for_one(None, S, "1", cookie_health.AdultFetchTracker(), [], trigger_type=repository.JOB_TRIGGER_MANUAL)
    assert {(r["episode_no"], r["status"], r["trigger_type"]) for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == "1"} == {(1, "success", "manual"), (2, "failed", "manual")}
    repository.update_last_downloaded_no("1", 0); clear_history()
    print("4-1) 수동 실행 구분 OK")

    # ── 5. 실패하면 그 작품은 거기서 중단: 실패 이력/알림 목록에 기록, 남은 회차는 안 받음, 마지막 회차는 성공한 데까지 ──
    repository.update_last_downloaded_no("1", 0)
    clear_history()
    reset(episodes=[EP(n) for n in range(1, 6)], fail={3}); failures = await run()
    assert state["attempts"] == [1, 2, 3] and get().last_downloaded_no == 2 and sorted(history()) == [(1, "success"), (2, "success"), (3, "failed")]
    assert failures == [{"title_name": "작품", "episode_no": 3, "subtitle": "3화"}] and "3화 다운로드 실패 — 다음 실행에서 재시도" in logs() and rests() == [7 * 60]   # 1·2화(첫 배치) 뒤 휴식은 했고, 실패한 뒤에는 더 쉬지도 받지도 않는다
    print("5) 실패 시 중단 OK")

    # ── 6. 상한이 0이면 한 번에 전부(휴식 없음) ──
    S.max_new_episodes_per_title = 0; repository.update_last_downloaded_no("1", 0)
    reset(episodes=[EP(n) for n in range(1, 4)]); await run(); assert state["attempts"] == [1, 2, 3] and rests() == []
    print("6) 상한 없음 OK")
asyncio.run(main())
print("\n전부 통과")
