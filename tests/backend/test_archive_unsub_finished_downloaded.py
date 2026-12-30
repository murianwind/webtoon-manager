"""정기 아카이빙(뷰어 미설정): 구독해제한 완결작의 모든 회차를 받았으면 마지막 회차까지 전부 옮기고 완결 처리한다.

- 조건: 뷰어 미설정 + 아카이빙 대상(켜짐) + 구독해제 + 완결 + 다운로드 폴더에 옮길 것이 있음 + 사이트 회차를 모두 받음.
- 처리: 마지막 회차까지 이동, 폴더 정리, 문제없이 끝나면 대상 설정 삭제. 이력 구분은 "unsubscribed_finished".
- 네이버는 받은 번호 기록만으로는 중간 누락을 모르므로, 다운로드 폴더와 보관 폴더의 회차 zip(같은 이름은 한 번, 0KB·info.xml·표지 제외)이 사이트 회차 수 이상이어야 한다.
- 조건이 아니거나 사이트/폴더 조회에 실패하면 지금처럼 마지막 회차를 남긴다. 뷰어를 설정했으면 읽음 규칙만 쓴다. 수동 "지금 이동"은 바뀌지 않는다.
"""
import asyncio
import shutil
import tempfile
from pathlib import Path

from app import archiver, db, kakao_completion, kakao_cover, naver_api, rclone_client, rclone_updater, repository
from app import kakao_page_download as kp
from app.config import get_settings
from app.models import EpisodeInfo
from app.scheduler import archive_job

db.get_connection()
kakao_cover.fetch_official_cover_bytes = lambda sid, **k: b"\xff\xd8\xffcover"
async def no_update(): return "rclone 최신"
rclone_updater.check_and_update = no_update

st = get_settings(); A = Path(st.archive_root); D = Path(st.download_root); K = Path(tempfile.mkdtemp())
A.mkdir(parents=True, exist_ok=True); D.mkdir(parents=True, exist_ok=True)
repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, str(K))


def make(root, title, nums=(1, 2, 3)):
    d = root / title
    if d.exists(): shutil.rmtree(d)
    d.mkdir(parents=True)
    for n in nums: (d / f"{n:04d} {n}화.zip").write_bytes(f"zip{n}".encode())
    (d / "info.xml").write_text("<ComicInfo/>", encoding="utf-8"); (d / "cover.jpg").write_bytes(b"C")
    return d


def naver(title_id, title, status=repository.STATUS_UNSUBSCRIBED, finished=True, last=3):
    repository.upsert_new(title_id, title)
    repository.set_status(title_id, status)
    repository.update_is_finished(title_id, finished)
    repository.update_last_downloaded_no(title_id, last)
    repository.upsert_archive_target(title_id, f"보관{title_id}", enabled=True)


def names(path): return sorted(p.name for p in Path(path).glob("*.zip"))
ALL3 = ["0001 1화.zip", "0002 2화.zip", "0003 3화.zip"]


def run(answers, prog=None, read=None):
    """answers: {title_id: True/False/None} — 조회 함수를 주입해 정기 아카이빙을 한 번 돌리고, 물어본 id 목록을 돌려준다."""
    asked = []
    def check(title_id, held):
        asked.append(title_id)
        return answers.get(title_id, False)
    archiver.run_periodic_archive(st.archive_root, st.download_root, "", (prog.append if prog is not None else None), None, None, str(K), read, check)
    return asked


# Scenario 1: Given 구독해제 완결작의 모든 회차를 받음 / When 정기 아카이빙 / Then 마지막 회차까지 이동, 폴더 정리, 대상 삭제, 이력 구분
src = make(D, "완결다받음1"); naver("901", "완결다받음1")
prog = []; asked = run({"901": True}, prog)
assert asked == ["901"] and not src.exists() and names(A / "보관901") == ALL3, (asked, names(A / "보관901"))
assert (A / "보관901" / "info.xml").exists() and repository.get_archive_target("901") is None
history, _ = repository.list_archive_history(page=1, page_size=50)
assert {h["trigger_type"] for h in history if h["title_id"] == "901"} == {"unsubscribed_finished"}, history
assert any("완결작" in line and "모두 받" in line for line in prog), prog
print("1) 구독해제 완결작 + 모두 받음 → 전체 이동 OK")

# Scenario 2: Given 못 받은 회차가 있음 / Then 마지막 회차는 남고 대상 유지
src = make(D, "덜받음2"); naver("902", "덜받음2")
run({"902": False})
assert names(src) == ["0003 3화.zip"] and repository.get_archive_target("902") is not None, names(src)
print("2) 다 받지 않음 → 마지막 회차 남김 OK")

# Scenario 3: Given 사이트 조회 실패 / Then 마지막 회차는 남기고 로그에 이유를 남긴다
src = make(D, "조회실패3"); naver("903", "조회실패3")
prog = []; run({"903": None}, prog)
assert names(src) == ["0003 3화.zip"] and repository.get_archive_target("903") is not None
assert any("조회실패3" in line and "확인하지 못해" in line for line in prog), prog
print("3) 조회 실패 → 마지막 회차 남김 OK")

# Scenario 4: Given 구독 중이거나 완결이 아님 / Then 사이트에 묻지도 않고 마지막 회차를 남긴다
a = make(D, "구독중4"); naver("904", "구독중4", status=repository.STATUS_ACTIVE)
b = make(D, "연재중4"); naver("905", "연재중4", finished=False)
asked = run({"904": True, "905": True})
assert "904" not in asked and "905" not in asked and names(a) == ["0003 3화.zip"] and names(b) == ["0003 3화.zip"], asked
print("4) 구독 중/연재 중은 해당 없음 OK")

# Scenario 5: Given 뷰어 설정(읽음 조회 함수 있음) / Then 읽음 규칙만 쓴다
src = make(D, "뷰어있음5"); naver("906", "뷰어있음5")
asked = run({"906": True}, read=lambda title, k: frozenset())
assert asked == [] and names(src) == ALL3, (asked, names(src))
print("5) 뷰어가 있으면 읽음 규칙만 OK")

# Scenario 6: Given 다운로드 폴더가 없음 / Then 묻지 않고 대상 유지. Given 정보 파일만 남음 / Then 마무리한다
repository.upsert_archive_target("906", "보관906", enabled=False)
naver("907", "폴더없음6"); meta = make(D, "정보만6", nums=()); naver("908", "정보만6")
asked = run({"907": True, "908": True})
assert "907" not in asked and repository.get_archive_target("907") is not None
assert not meta.exists() and (A / "보관908" / "info.xml").exists() and repository.get_archive_target("908") is None
print("6) 폴더 없음은 그대로, 정보 파일만 남으면 마무리 OK")

# Scenario 7: Given 카카오 구독해제 작품이 완결(소식 공지로 확인) / Then 전체 이동
src = make(K, "카카오완결7"); repository.upsert_new_kakao_webtoon(9907, "카카오완결7", status=repository.STATUS_UNSUBSCRIBED, author_summary="작가")
repository.upsert_archive_target("kakao_9907", "보관k7", enabled=True)
kakao_completion.record_series_finished(9907, True)
run({"kakao_9907": True})
assert not src.exists() and names(A / "보관k7") == ALL3 and repository.get_archive_target("kakao_9907") is None
print("7) 카카오 완결작 전체 이동 OK")

# Scenario 8: 수동 "지금 이동"은 그대로 마지막 회차를 남긴다
src = make(D, "수동8"); naver("909", "수동8")
archiver.manual_archive_now(st.archive_root, st.download_root, ["909"])
assert names(src) == ["0003 3화.zip"] and repository.get_archive_target("909") is not None
print("8) 수동 실행은 그대로 OK")
repository.upsert_archive_target("909", "보관909", enabled=False)

# Scenario 9: 정기 아카이빙 작업(실제 조회 함수) — 네이버는 마지막 받은 번호가 사이트 마지막 회차 이상일 때만, 카카오는 받은 번호가 사이트 회차를 모두 덮을 때만 옮긴다
site = [EpisodeInfo(episode_no=n, subtitle=f"{n}화", is_locked=(n == 3)) for n in (1, 2, 3)]
listing = {"value": site}
async def fake_fetch(session, title_id, cookies, timeout):
    if isinstance(listing["value"], Exception): raise listing["value"]
    return listing["value"]
naver_api.fetch_all_episodes = fake_fetch

class Ep:
    def __init__(self, n): self.number = n
class FakeClient:
    async def list_episodes(self, series_id):
        return None if listing["value"] is None else ({}, [Ep(1), Ep(2), Ep(3)])
kp.client_or_anonymous = lambda session, timeout: FakeClient()

n_ok = make(D, "작업9"); naver("910", "작업9", last=3)
n_short = make(D, "작업9덜"); naver("911", "작업9덜", last=2)
k_ok = make(K, "카작업9"); repository.upsert_new_kakao_webtoon(9909, "카작업9", status=repository.STATUS_UNSUBSCRIBED, author_summary="작가")
repository.set_kakao_finished(9909, True); repository.set_kakao_downloaded_numbers(9909, {1, 2, 3}); repository.upsert_archive_target("kakao_9909", "보관k9", enabled=True)
k_short = make(K, "카작업9덜", nums=(2, 3)); repository.upsert_new_kakao_webtoon(9910, "카작업9덜", status=repository.STATUS_UNSUBSCRIBED, author_summary="작가")
repository.set_kakao_finished(9910, True); repository.set_kakao_downloaded_numbers(9910, {2, 3}); repository.upsert_archive_target("kakao_9910", "보관k10", enabled=True)
for tid in ("902", "903", "904", "905", "907"): repository.delete_archive_target(tid)
asyncio.run(archive_job.run_archive_job())
assert not n_ok.exists() and repository.get_archive_target("910") is None
assert names(n_short) == ["0003 3화.zip"] and repository.get_archive_target("911") is not None, names(n_short)
assert not k_ok.exists() and repository.get_archive_target("kakao_9909") is None
assert names(k_short) == ["0003 3화.zip"] and repository.get_archive_target("kakao_9910") is not None, names(k_short)
print("9) 작업에서 받은 기록과 사이트 회차 비교 OK")

# Scenario 10: 사이트 조회가 비었거나(접근 불가) 오류면 마지막 회차를 남긴다
for i, broken in enumerate(([], naver_api.NaverApiError("끊김"))):
    listing["value"] = broken
    src = make(D, f"작업10-{i}"); naver(f"92{i}", f"작업10-{i}", last=3)
    asyncio.run(archive_job.run_archive_job())
    assert names(src) == ["0003 3화.zip"] and repository.get_archive_target(f"92{i}") is not None, (broken, names(src))
print("10) 빈 목록/오류 → 마지막 회차 남김 OK")
# Scenario 11: 네이버 중간 회차 누락 — 마지막 받은 번호가 3이어도 가진 파일이 2개면 남긴다
listing["value"] = site
def job(): asyncio.run(archive_job.run_archive_job())
def dest(title_id, *file_names, content=b"z"):
    d = A / f"보관{title_id}"; d.mkdir(exist_ok=True)
    for name in file_names: (d / name).write_bytes(content)
    return d
gap = make(D, "누락11", nums=(1, 3)); naver("931", "누락11")
job()
assert names(gap) == ["0003 3화.zip"] and repository.get_archive_target("931") is not None, names(gap)
print("11) 중간 누락 → 남김 OK")

# Scenario 12: 앞 회차를 이미 보관 폴더로 옮긴 경우 — 두 폴더를 합쳐 세서 옮긴다
split = make(D, "나뉨12", nums=(3,)); naver("932", "나뉨12"); dest("932", "0001 1화.zip", "0002 2화.zip")
job()
assert not split.exists() and repository.get_archive_target("932") is None and names(A / "보관932") == ALL3, names(A / "보관932")
print("12) 다운로드+보관 폴더 합산 OK")

# Scenario 13: 이름 바꿔 저장한 중복 "(2)"와 0KB 찌꺼기, 정보 파일/표지는 세지 않는다
dup = make(D, "중복13", nums=(3,)); naver("933", "중복13")
d = dest("933", "0001 1화.zip", "0001 1화 (2).zip", "info.xml", "cover.jpg"); (d / "0002 2화.zip").write_bytes(b"")
job()
assert names(dup) == ["0003 3화.zip"] and repository.get_archive_target("933") is not None, names(dup)
print("13) 중복/0KB/정보 파일 제외 OK")

# Scenario 14: rclone 보관 폴더 — 목록을 합쳐 세고, 목록을 못 읽으면 남기고 로그를 남긴다
conf = K / "rclone.conf"; conf.write_text("[od]\n", encoding="utf-8")
rclone_client.create_folder = lambda *a, **k: None
held_args = []
def check_held(title_id, held): held_args.append((title_id, held)); return False
remote_names = {"value": ["0001 1화.zip", "0002 2화.zip", "info.xml"]}
def fake_list(config, remote, path):
    if isinstance(remote_names["value"], Exception): raise remote_names["value"]
    return remote_names["value"]
rclone_client.list_top_level_files = fake_list
for t in ("911", "931", "933"): repository.delete_archive_target(t)
rc = make(D, "원격14", nums=(3,)); naver("934", "원격14"); repository.upsert_archive_target("934", "od:보관", enabled=True, dest_type="rclone")
def run_rclone(prog=None):
    held_args.clear()
    archiver.run_periodic_archive(st.archive_root, st.download_root, str(conf), (prog.append if prog is not None else None), None, None, str(K), None, check_held)
    return dict(held_args)
assert run_rclone()["934"] == 3
remote_names["value"] = rclone_client.RcloneNotFoundError("없음"); make(D, "원격14", nums=(3,))
repository.set_status("934", repository.STATUS_UNSUBSCRIBED)
assert run_rclone()["934"] == 1
remote_names["value"] = rclone_client.RcloneError("연결 끊김"); make(D, "원격14", nums=(3,))
prog = []; assert "934" not in run_rclone(prog)
assert any("원격14" in line and "확인하지 못해" in line for line in prog), prog
print("14) rclone 합산/조회 실패 OK")
print("ALL OK")
