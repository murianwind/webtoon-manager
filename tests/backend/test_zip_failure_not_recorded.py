"""회차 압축이 실패하거나 다운로드가 도중에 멈춰도, 잘린 zip이나 반쪽 회차가 "받은 회차"로 남지 않는다(#51, #61).
- zip은 임시 파일에 다 쓴 뒤에만 최종 이름으로 바꾼다(실패하면 임시 파일을 지우고 회차 폴더는 그대로 둔다).
- 받는 중 표식이 남은 회차 폴더(받다가 멈춘 것)는 압축하지 않는다.
- 자동/수동 다운로드는 압축하지 못한 회차를 성공으로 기록하지 않는다(마지막 회차 번호를 올리지 않고 실패 이력을 남긴다).
"""
import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

from app import db, repository, scheduler
from app.download.naver import downloader, manual_download as md, zipper
from app.core import job_status
from app.sites.naver import naver_api
from app.core.file_utils import EPISODE_INCOMPLETE_MARKER
db.get_connection()


def make_episode(title_dir: Path, name: str, files=("0001.jpg", "0002.jpg")) -> Path:
    folder = title_dir / name
    folder.mkdir(parents=True)
    for f in files:
        (folder / f).write_bytes(b"img-" + f.encode())
    return folder


def zips(title_dir: Path):
    return sorted(p.name for p in title_dir.iterdir() if p.is_file())


# Scenario 1: Given 회차 폴더 둘 When 첫 회차를 쓰다가 도중에 오류가 나면
#             Then 그 회차는 최종 이름의 zip도 임시 파일도 남지 않고 폴더는 그대로이며, 다른 회차는 압축되고, 끝에 ZipEpisodeError로 알린다
title_dir = Path(tempfile.mkdtemp()) / "작품"; title_dir.mkdir()
bad = make_episode(title_dir, "[0001] 첫 화")
good = make_episode(title_dir, "[0002] 둘째 화")
real_write = zipper.zipfile.ZipFile.write
def flaky_write(self, filename, arcname=None, *a, **k):
    if "첫 화" in str(filename) and str(filename).endswith("0002.jpg"):
        raise OSError("디스크 가득 참")
    return real_write(self, filename, arcname, *a, **k)
zipper.zipfile.ZipFile.write = flaky_write
try:
    zipper.zip_episode_folders(title_dir)
    raise AssertionError("ZipEpisodeError가 나야 한다")
except zipper.ZipEpisodeError as error:
    e = error
    assert e.failed_for(bad) == "디스크 가득 참" and e.failed_for(good) is None and len(e.created) == 1, (e.failed, e.created)
finally:
    zipper.zipfile.ZipFile.write = real_write
assert zips(title_dir) == [e.created[0]] and e.created[0].endswith("둘째 화.zip"), zips(title_dir)     # 잘린 zip·임시 파일 없음
assert (bad / "0001.jpg").exists() and (bad / "0002.jpg").exists() and not good.exists()
print("1) 실패한 회차는 잘린 zip을 남기지 않음 OK")

# Scenario 2: Given 받는 중 표식이 남은 회차 폴더(받다가 멈춤) When 압축하면 Then 그 폴더는 압축하지 않고 그대로 두며 오류도 아니다
title_dir = Path(tempfile.mkdtemp()) / "작품"; title_dir.mkdir()
half = make_episode(title_dir, "[0003] 반쪽", files=("0001.jpg", EPISODE_INCOMPLETE_MARKER))
done = make_episode(title_dir, "[0004] 완성")
created = zipper.zip_episode_folders(title_dir)
assert len(created) == 1 and created[0].endswith("완성.zip") and half.exists() and not done.exists(), created
print("2) 받다가 멈춘 폴더는 압축하지 않음 OK")


# Scenario 3: 다운로드는 받는 동안 표식을 두고, 다 받으면 지운다(실패하면 폴더째 지우는 기존 동작은 그대로)
async def scenario_downloader():
    root = tempfile.mkdtemp()
    seen_marker = []
    async def fake_urls(*a, **k): return ["https://img/1.jpg", "https://img/2.jpg"]
    async def fake_image(session, url, path, cookies, timeout):
        seen_marker.append((path.parent / EPISODE_INCOMPLETE_MARKER).exists())
        path.write_bytes(b"x"); return not url.endswith("fail.jpg")
    downloader._fetch_episode_image_urls = fake_urls; downloader._download_single_image = fake_image
    kw = dict(session=None, title_id="1", title_name="작품", webtoon_type="webtoon", cookies={}, download_root=root,
              folder_zero_fill=4, image_zero_fill=3, max_concurrent_downloads=2, timeout_seconds=5)
    ok, episode_dir = await downloader.download_single_episode(episode=NS(episode_no=1, subtitle="첫 화"), **kw)
    assert ok and seen_marker == [True, True] and not (episode_dir / EPISODE_INCOMPLETE_MARKER).exists() and sorted(p.name for p in episode_dir.iterdir()) == ["001.jpg", "002.jpg"]
    async def fail_urls(*a, **k): return ["https://img/fail.jpg"]
    downloader._fetch_episode_image_urls = fail_urls
    ok, episode_dir = await downloader.download_single_episode(episode=NS(episode_no=2, subtitle="둘째"), **kw)
    assert not ok and episode_dir is None and not (Path(root) / "작품" / "[0002] 둘째").exists()
    print("3) 다운로드 중 표식 OK")


# Scenario 4: 자동 다운로드 — When 2화 압축이 실패하면 Then 1화까지만 받은 것으로 기록하고, 2화는 실패 이력/실패 목록에 남고, 3화는 받지 않는다
DL = tempfile.mkdtemp()
S = NS(request_timeout_seconds=5, cookie_file_path=DL + "/cookies.json", folder_zero_fill=4, image_zero_fill=3, max_concurrent_downloads=2, delay_seconds=0,
       max_new_episodes_per_title=0, batch_rest_minutes=0, download_root=DL)
EPS = [NS(episode_no=n, subtitle=f"{n}화", is_locked=False) for n in (1, 2, 3)]
attempts = []
async def fake_info(session, title_id, timeout): return NS(title_name="작품", is_adult=False, webtoon_type="WEBTOON", title_id=title_id)
async def fake_all(session, title_id, cookies, timeout): return EPS
async def fake_single(**kw):
    attempts.append(kw["episode"].episode_no)
    return True, Path(DL) / "작품" / f"[{kw['episode'].episode_no:04d}] {kw['episode'].subtitle}"
def fake_zip(webtoon_dir):
    n = attempts[-1]
    if n == 2:
        raise zipper.ZipEpisodeError([(webtoon_dir / "[0002] 2화", "디스크 가득 참")], [])
    if n == 1:   # 예전 회차 폴더만 실패한 경우 — 방금 받은 회차는 성공으로 본다
        raise zipper.ZipEpisodeError([(webtoon_dir / "[0000] 예전", "권한 없음")], ["001 작품 1화.zip"])
    return []
naver_api.fetch_title_info = fake_info; naver_api.fetch_all_episodes = fake_all; naver_api.free_episodes_only = lambda eps: list(eps)
async def no_cover(*a, **k): return None
for mod in (scheduler.naver_download, md):
    mod.download_single_episode = fake_single; mod.zip_episode_folders = fake_zip
    mod.find_last_downloaded_episode_no = lambda d, eps, **kw: 0
scheduler.naver_download.comicinfo.write_comicinfo_file = lambda d, info: None
scheduler.naver_download.comicinfo.needs_comicinfo = lambda d: False
md.write_comicinfo_file = lambda d, info: None; md.needs_comicinfo = lambda d: False


def history(tid):
    return sorted((r["episode_no"], r["status"], r.get("error_msg") or r.get("reason") or "") for r in repository.list_episode_history_since("2000-01-01") if r["title_id"] == tid)


async def scenario_auto():
    repository.upsert_new(title_id="1", title="작품")
    job_status.start("download")
    failures = []
    await scheduler._download_new_episodes_for_one(None, S, "1", scheduler.naver_download.cookie_health.AdultFetchTracker(), failures)
    assert attempts == [1, 2], attempts
    assert repository.get("1").last_downloaded_no == 1
    statuses = [(n, st) for n, st, _ in history("1")]
    assert statuses == [(1, "success"), (2, "failed")], history("1")
    assert any("압축 실패" in reason and "디스크 가득 참" in reason for n, st, reason in history("1") if n == 2), history("1")
    assert failures == [{"title_name": "작품", "episode_no": 2, "subtitle": "2화"}]
    log = "\n".join(job_status.snapshot()["download"]["log"])
    assert "2화 압축 실패" in log and "다른 회차 폴더 압축 실패" in log and "2화 완료" not in log, log
    print("4) 자동 다운로드: 압축 실패 회차는 기록하지 않음 OK")


# Scenario 5: 수동 다운로드 — When 2화 압축이 실패하면 Then 2화는 실패 이력, 나머지는 계속 받고, 실행 결과는 실패
async def scenario_manual():
    attempts.clear()
    s = (await md.download_selected("7", [1, 2, 3], S), job_status.snapshot()["manual"])[1]
    assert attempts == [1, 2, 3] and s["status"] == "error", (attempts, s["status"])
    assert [(n, st) for n, st, _ in history("7")] == [(1, "success"), (2, "failed"), (3, "success")], history("7")
    assert "2화 \"2화\" 압축 실패" in "\n".join(s["log"])
    print("5) 수동 다운로드: 압축 실패 회차는 실패로 기록 OK")


async def main():
    await scenario_downloader()
    await scenario_auto()
    await scenario_manual()

asyncio.run(main())
print("ALL OK")
