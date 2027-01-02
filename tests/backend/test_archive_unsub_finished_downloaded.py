"""정기 아카이빙(뷰어 미설정): 구독해제한 완결작의 모든 회차를 받았으면 마지막 회차까지 전부 옮기고 완결 처리한다.

- 조건: 뷰어 미설정 + 아카이빙 대상(켜짐) + 구독해제 + 완결 + 다운로드 폴더에 옮길 것이 있음 + 사이트 회차를 모두 받음.
- 처리: 마지막 회차까지 이동, 폴더 정리, 문제없이 끝나면 대상 설정 삭제. 이력 구분은 "unsubscribed_finished".
- 네이버는 사이트 회차마다 부제목이 맞는 zip이 다운로드 폴더나 보관 폴더에 있어야 한다(파일 앞 번호는 받은 순번이라 보지 않는다, 0KB 제외).
  확인할 수 없으면(파일 이름 틀에 부제목이 없음, 같은 부제목의 회차가 여럿, 폴더 목록 실패) 마지막 회차를 남긴다.
- 조건이 아니거나 사이트/폴더 조회에 실패하면 지금처럼 마지막 회차를 남긴다. 뷰어를 설정했으면 읽음 규칙만 쓴다. 수동 "지금 이동"은 바뀌지 않는다.
"""
import asyncio
import shutil
import tempfile
from pathlib import Path

from app import archiver, db, repository
from app.catalog import kakao_completion
from app.download.kakao import kakao_cover
from app.sites.naver import naver_api
from app.archiver import rclone_client, rclone_updater
from app.download.kakao import engine as kp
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
    for n in nums: (d / zname(title, n)).write_bytes(f"zip{n}".encode())
    (d / "info.xml").write_text("<ComicInfo/>", encoding="utf-8"); (d / "cover.jpg").write_bytes(b"C")
    return d


def zname(title, n, seq=None, subtitle=None): return f"{seq or n:04d} {title} {subtitle or f'{n}화'}.zip"
def all3(title): return [zname(title, n) for n in (1, 2, 3)]


def naver(title_id, title, status=repository.STATUS_UNSUBSCRIBED, finished=True, base=None):
    repository.upsert_new(title_id, title)
    repository.set_status(title_id, status)
    repository.update_is_finished(title_id, finished)
    repository.upsert_archive_target(title_id, base or f"보관{title_id}", enabled=True)


def names(path): return sorted(p.name for p in Path(path).glob("*.zip"))
def kept(title_id): return repository.get_archive_target(title_id) is not None


def run(answers, prog=None, read=None):
    """answers: {title_id: True/False/None} — 조회 함수를 주입해 정기 아카이빙을 한 번 돌리고, 물어본 id 목록을 돌려준다."""
    asked = []
    def check(title_id, has_all):
        asked.append(title_id)
        return answers.get(title_id, False)
    archiver.run_periodic_archive(st.archive_root, st.download_root, "", (prog.append if prog is not None else None), None, None, str(K), read, check)
    return asked


def off(*title_ids):
    for title_id in title_ids: repository.delete_archive_target(title_id)


# Scenario 1: Given 구독해제 완결작의 모든 회차를 받음 / When 정기 아카이빙 / Then 마지막 회차까지 이동, 폴더 정리, 대상 삭제, 이력 구분
src = make(D, "완결다받음1"); naver("901", "완결다받음1")
prog = []; asked = run({"901": True}, prog)
assert asked == ["901"] and not src.exists() and names(A / "보관901") == all3("완결다받음1"), (asked, names(A / "보관901"))
assert (A / "보관901" / "info.xml").exists() and not kept("901")
history, _ = repository.list_archive_history(page=1, page_size=50)
assert {h["trigger_type"] for h in history if h["title_id"] == "901"} == {"unsubscribed_finished"}, history
assert any("완결작" in line and "모두 받" in line for line in prog), prog
print("1) 구독해제 완결작 + 모두 받음 → 전체 이동 OK")

# Scenario 2~3: 다 받지 않음 / 확인 실패 → 마지막 회차는 남고 대상 유지, 실패는 로그에 남긴다
src = make(D, "덜받음2"); naver("902", "덜받음2"); src3 = make(D, "조회실패3"); naver("903", "조회실패3")
prog = []; run({"902": False, "903": None}, prog)
assert names(src) == [zname("덜받음2", 3)] and kept("902") and names(src3) == [zname("조회실패3", 3)] and kept("903")
assert any("조회실패3" in line and "확인하지 못해" in line for line in prog), prog
print("2,3) 다 받지 않음/확인 실패 → 마지막 회차 남김 OK")

# Scenario 4: Given 구독 중이거나 완결이 아님 / Then 묻지도 않고 마지막 회차를 남긴다
a = make(D, "구독중4"); naver("904", "구독중4", status=repository.STATUS_ACTIVE)
b = make(D, "연재중4"); naver("905", "연재중4", finished=False)
asked = run({"904": True, "905": True})
assert "904" not in asked and "905" not in asked and names(a) == [zname("구독중4", 3)] and names(b) == [zname("연재중4", 3)], asked
print("4) 구독 중/연재 중은 해당 없음 OK")

# Scenario 5: Given 뷰어 설정(읽음 조회 함수 있음) / Then 읽음 규칙만 쓴다
src = make(D, "뷰어있음5"); naver("906", "뷰어있음5")
asked = run({"906": True}, read=lambda title, k: frozenset())
assert asked == [] and names(src) == all3("뷰어있음5"), (asked, names(src))
print("5) 뷰어가 있으면 읽음 규칙만 OK")

# Scenario 6: Given 다운로드 폴더가 없음 / Then 묻지 않고 대상 유지. Given 정보 파일만 남음 / Then 마무리한다
off("906"); naver("907", "폴더없음6"); meta = make(D, "정보만6", nums=()); naver("908", "정보만6")
asked = run({"907": True, "908": True})
assert "907" not in asked and kept("907")
assert not meta.exists() and (A / "보관908" / "info.xml").exists() and not kept("908")
print("6) 폴더 없음은 그대로, 정보 파일만 남으면 마무리 OK")

# Scenario 7: Given 카카오 구독해제 작품이 완결(소식 공지로 확인) / Then 전체 이동
src = make(K, "카카오완결7"); repository.upsert_new_kakao_webtoon(9907, "카카오완결7", status=repository.STATUS_UNSUBSCRIBED, author_summary="작가")
repository.upsert_archive_target("kakao_9907", "보관k7", enabled=True)
kakao_completion.record_series_finished(9907, True)
run({"kakao_9907": True})
assert not src.exists() and names(A / "보관k7") == all3("카카오완결7") and not kept("kakao_9907")
print("7) 카카오 완결작 전체 이동 OK")

# Scenario 8: 수동 "지금 이동"은 그대로 마지막 회차를 남긴다
src = make(D, "수동8"); naver("909", "수동8")
archiver.manual_archive_now(st.archive_root, st.download_root, ["909"])
assert names(src) == [zname("수동8", 3)] and kept("909")
print("8) 수동 실행은 그대로 OK")
off("902", "903", "904", "905", "907", "909")

# ── 여기부터 정기 아카이빙 작업(실제 조회 함수) ──
sites: dict = {}
def site(title_id, *subtitles): sites[title_id] = [EpisodeInfo(episode_no=n, subtitle=sub, is_locked=(n == 3)) for n, sub in enumerate(subtitles, 1)]
async def fake_fetch(session, title_id, cookies, timeout):
    value = sites[title_id]
    if isinstance(value, Exception): raise value
    return value
naver_api.fetch_all_episodes = fake_fetch
kakao_listing = [1, 2, 3]
class Ep:
    def __init__(self, n): self.number = n
class FakeClient:
    async def list_episodes(self, series_id): return ({}, [Ep(n) for n in kakao_listing])
kp.client_or_anonymous = lambda session, timeout: FakeClient()
def job(): asyncio.run(archive_job.run_archive_job())
def put(folder, *file_names, content=b"z"):
    folder.mkdir(parents=True, exist_ok=True)
    for name in file_names: (folder / name).write_bytes(content)
    return folder
def scene(title_id, title, subtitles=("1화", "2화", "3화"), local=(3,), archived=(), **kw):
    src = make(D, title, nums=())
    put(src, *[zname(title, n, subtitle=subtitles[n - 1]) for n in local])
    naver(title_id, title, **kw); site(title_id, *subtitles)
    if archived: put(A / f"보관{title_id}", *[zname(title, n, subtitle=subtitles[n - 1]) for n in archived])
    return src
def moved(src, title_id): return not src.exists() and not kept(title_id)
def stayed(src, title_id, count=1): return len(names(src)) == count and kept(title_id)

# Scenario 9: 받은 회차가 다운로드/보관 폴더에 모두 있으면 옮기고, 중간이 비었으면 남긴다. 카카오는 받은 번호 기록이 모두 덮어야 옮긴다
ok = scene("910", "작업9", local=(1, 2, 3))
split = scene("911", "나뉨9", local=(3,), archived=(1, 2))
gap = scene("912", "누락9", local=(1, 3))
k_ok = make(K, "카작업9"); repository.upsert_new_kakao_webtoon(9909, "카작업9", status=repository.STATUS_UNSUBSCRIBED, author_summary="작가")
repository.set_kakao_finished(9909, True); repository.set_kakao_downloaded_numbers(9909, {1, 2, 3}); repository.upsert_archive_target("kakao_9909", "보관k9", enabled=True)
k_short = make(K, "카작업9덜", nums=(2, 3)); repository.upsert_new_kakao_webtoon(9910, "카작업9덜", status=repository.STATUS_UNSUBSCRIBED, author_summary="작가")
repository.set_kakao_finished(9910, True); repository.set_kakao_downloaded_numbers(9910, {2, 3}); repository.upsert_archive_target("kakao_9910", "보관k10", enabled=True)
job()
assert moved(ok, "910") and moved(split, "911") and names(A / "보관911") == all3("나뉨9"), names(A / "보관911")
assert stayed(gap, "912") and moved(k_ok, "kakao_9909") and stayed(k_short, "kakao_9910")
print("9) 다 있음/나뉘어 있음/중간 누락/카카오 OK")
off("912", "kakao_9910")

# Scenario 10: 같은 회차를 다른 순번으로 다시 받아도, "11화" 파일이 있어도 빠진 회차는 가려지지 않는다
again = scene("913", "재받기10", local=(3,), archived=(1,)); put(again, zname("재받기10", 1, seq=4))
eleven = scene("914", "열한화10", subtitles=("1화", "2화", "11화"), local=(1, 3))
job()
assert stayed(again, "913") and stayed(eleven, "914")
print("10) 재다운로드/부분 일치 → 남김 OK")
off("913", "914")

# Scenario 11: "(2)"가 부제목인 회차는 따로 확인하고, 같은 부제목의 회차가 여럿이면 확인할 수 없어 남긴다
paren = scene("915", "괄호11", subtitles=("외전", "외전 (2)", "끝"), local=(2, 3))
twin = scene("916", "후기11", subtitles=("후기", "후기", "끝"), local=(1, 2, 3))
job()
assert stayed(paren, "915") and kept("916")
print("11) 괄호 부제목/중복 부제목 OK")
off("915", "916")

# Scenario 12: 파일 이름 틀 — 틀로 바뀐 보관 파일도 알아보고, 틀에 부제목이 없으면 남긴다. 조회 결과가 비었거나 오류여도 남긴다
with_sub = repository.create_filename_template_preset("부제", "{title} {episode_no}화 - {subtitle} ({author})")
no_sub = repository.create_filename_template_preset("번호만", "{title} {episode_no}")
t_ok = scene("917", "틀12"); repository.update_writer_ids_and_names("917", ["1"], ["작가"]); repository.set_archive_target_filename_preset("917", with_sub)
put(A / "보관917", "틀12 0001화 - 1화 (작가).zip", "틀12 0002화 - 2화 (작가).zip")
t_no = scene("918", "틀없음12"); repository.set_archive_target_filename_preset("918", no_sub); put(A / "보관918", "틀없음12 0001.zip", "틀없음12 0002.zip")
empty = scene("919", "빈목록12", local=(1, 2, 3)); sites["919"] = []
broken = scene("920", "오류12", local=(1, 2, 3)); sites["920"] = naver_api.NaverApiError("끊김")
job()
assert moved(t_ok, "917") and stayed(t_no, "918") and stayed(empty, "919") and stayed(broken, "920")
print("12) 파일 이름 틀/빈 목록/오류 OK")
off("918", "919", "920")

# Scenario 13: 보관 폴더를 함께 쓰던 작품 — 둘 다 옮겨지고, 상위 폴더의 다른 작품 파일은 세지 않는다
s1 = scene("921", "공유13가", base="공유13"); s2 = scene("922", "공유13나", base="공유13")
for t in ("공유13가", "공유13나"): put(A / "공유13" / t, zname(t, 1), zname(t, 2))
job()
assert moved(s1, "921") and moved(s2, "922"), (names(s1) if s1.exists() else [], names(s2) if s2.exists() else [])
other = scene("923", "혼자13", base="혼자13"); put(A / "혼자13", "0001 남의작품 1화.zip", "0002 남의작품 2화.zip")
job()
assert stayed(other, "923")
print("13) 공유 보관 폴더 OK")
off("923")

# Scenario 14: 0KB 찌꺼기는 세지 않는다(로컬/rclone). rclone 목록을 못 읽으면 남기고 로그를 남긴다
zero = scene("924", "영바이트14", archived=()); put(A / "보관924", zname("영바이트14", 1), zname("영바이트14", 2), content=b"")
job()
assert stayed(zero, "924")
off("924")
conf = K / "rclone.conf"; conf.write_text("[od]\n", encoding="utf-8")
remote_files = {"value": {}}
def fake_sizes(config, remote, path):
    if isinstance(remote_files["value"], Exception): raise remote_files["value"]
    return remote_files["value"].get(path, {})
rclone_client.list_top_level_file_sizes = fake_sizes
seen = []
def check_held(title_id, has_all):
    seen.append(has_all(["1화", "2화", "3화"])); return False
rc = scene("925", "원격14"); repository.upsert_archive_target("925", "od:보관", enabled=True, dest_type="rclone")
rclone_client.create_folder = lambda *a, **k: None
rclone_client.file_exists = lambda *a, **k: False
rclone_client.move_file_to_remote = lambda *a, **k: None
rclone_client.purge_empty_zip_files = lambda *a, **k: []
def run_rclone(value, prog=None):
    remote_files["value"] = value; seen.clear(); make(D, "원격14", nums=(3,))
    archiver.run_periodic_archive(st.archive_root, st.download_root, str(conf), (prog.append if prog is not None else None), None, None, str(K), None, check_held)
    return seen
assert run_rclone({"보관": {zname("원격14", 1): 5, zname("원격14", 2): 5}}) == [True]
assert run_rclone({"보관": {zname("원격14", 1): 5, zname("원격14", 2): 0}}) == [False]
assert run_rclone(rclone_client.RcloneNotFoundError("없음")) == [False]
prog = []; assert run_rclone(rclone_client.RcloneError("연결 끊김"), prog) == []
assert any("원격14" in line and "확인하지 못해" in line for line in prog), prog
print("14) 0KB/rclone OK")
# Scenario 15: 작품 이름과 같은 전용 보관 폴더는 제목 없는 틀의 파일도 인정하고, 그 밖의 폴더에서 확인하지 못하면 남기며 이유를 로그에 남긴다
plain = repository.create_filename_template_preset("제목없음", "{episode_no}화 - {subtitle}")
own = scene("926", "전용15", base="보관/전용15"); repository.set_archive_target_filename_preset("926", plain)
put(A / "보관" / "전용15", "0001화 - 1화.zip", "0002화 - 2화.zip")
job()
assert moved(own, "926")
other = scene("927", "일반15"); repository.set_archive_target_filename_preset("927", plain)
put(A / "보관927", "0001화 - 1화.zip", "0002화 - 2화.zip")
job()
assert stayed(other, "927")
prog = []; make(D, "일반15", nums=(3,)); run({"927": False}, prog)
assert any("일반15" in line and "확인되지 않는 회차" in line for line in prog), prog
print("15) 전용 보관 폴더/이유 로그 OK")
off("925", "927")

# Scenario 16: rclone 전용 폴더(od:작품) — 제목 없는 틀로 옮긴 원격 파일도 인정한다
remote_files["value"] = {"원격16": {"0001화 - 1화.zip": 5, "0002화 - 2화.zip": 5}}
rc16 = scene("928", "원격16"); repository.upsert_archive_target("928", "od:원격16", enabled=True, dest_type="rclone"); repository.set_archive_target_filename_preset("928", plain)
seen.clear(); archiver.run_periodic_archive(st.archive_root, st.download_root, str(conf), None, None, None, str(K), None, check_held)
assert seen == [True], seen
print("16) rclone 전용 폴더 OK")
print("ALL OK")
