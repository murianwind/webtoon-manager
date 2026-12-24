"""정기 아카이빙: 구독해제한 웹툰이 뷰어에서 모두 읽음이면 마지막 회차까지 전부 옮기고 완결 처리한다(아카이빙 대상 설정이 있는 웹툰만).

- 조건: 아카이빙 대상(켜짐) + 구독해제(unsubscribed) + 다운로드 폴더에 회차가 있음 + 폴더의 모든 회차가 뷰어에서 읽음.
- 처리: 완결 처리와 같다 — 마지막 회차까지 전부 이동, 빈 폴더 정리, 문제없이 끝나면 대상 설정 삭제. 이력 구분은 "unsubscribed_all_read".
- 일부만 읽음이면 이 규칙은 건너뛰고 기존 정기 아카이빙(읽은 회차만, 마지막 회차 보존)이 그대로 돈다.
- 읽음 상태를 알 수 없으면(뷰어 미설정 / 조회 실패) 옮기지 않는 기존 동작 그대로. 구독 중·제외됨은 해당 없음. 수동 "지금 이동"은 바뀌지 않는다.
"""
import shutil
import tempfile
from pathlib import Path

from app import archiver, db, kakao_cover, repository
from app import kakao_page_download as kp
from app.config import get_settings

db.get_connection()
kakao_cover.fetch_official_cover_bytes = lambda sid, **k: b"\xff\xd8\xffcover"   # 카카오 완결 처리는 표지를 새로 받는다 — 외부 요청 없이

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


def naver(title_id, title, status=repository.STATUS_UNSUBSCRIBED, target=True, enabled=True):
    repository.upsert_new(title_id, title)
    repository.set_status(title_id, status)
    if target: repository.upsert_archive_target(title_id, f"보관{title_id}", enabled=enabled)


def kakao(series_id, title, status=repository.STATUS_UNSUBSCRIBED):
    repository.upsert_new_kakao_webtoon(series_id, title, status=status, author_summary="작가")
    repository.upsert_archive_target(f"kakao_{series_id}", f"보관kakao{series_id}", enabled=True)


def names(path): return sorted(p.name for p in Path(path).glob("*.zip"))
def run(read_by_title, failures=None, prog=None):
    """read_by_title: {제목: 읽은 회차 집합 또는 None(조회 실패), 없는 제목은 아무것도 안 읽음} — 조회 함수를 주입해 정기 아카이빙을 한 번 돌린다."""
    asked = []
    def provider(title, is_kakao):
        asked.append(title)
        return read_by_title.get(title, frozenset())                                              # 이 장면과 상관없는 앞 장면의 남은 대상은 "아무것도 안 읽음"으로 — 옮기지도 실패하지도 않는다
    moved = archiver.run_periodic_archive(
        st.archive_root, st.download_root, "", (prog.append if prog is not None else None), None, failures, str(K), provider,
    )
    return moved, asked


ALL = frozenset({1, 2, 3})

# Scenario 1: Given 구독해제 + 대상 설정 + 1~3화 모두 읽음 / When 정기 아카이빙 / Then 마지막 3화까지 전부 이동, 폴더 정리, 대상 설정 삭제, 이력은 "unsubscribed_all_read"
src = make(D, "다읽음1"); naver("801", "다읽음1")
prog = []; moved, asked = run({"다읽음1": ALL}, prog=prog)
assert moved == 3 and not src.exists(), (moved, list(src.iterdir()) if src.exists() else None)
assert names(A / "보관801") == ["0001 1화.zip", "0002 2화.zip", "0003 3화.zip"] and (A / "보관801" / "info.xml").exists() and (A / "보관801" / "cover.jpg").exists()
assert repository.get_archive_target("801") is None, "완결 처리처럼 대상 설정이 삭제돼야 함"
assert asked == ["다읽음1"], asked                                                              # 뷰어 조회는 작품당 한 번
history, _total = repository.list_archive_history(page=1, page_size=50)
assert {h["trigger_type"] for h in history if h["title_id"] == "801"} == {"unsubscribed_all_read"}, history
assert any("다읽음1" in line and "아카이빙 대상에서 삭제" in line for line in prog), prog
print("1) 구독해제 + 모두 읽음 → 전체 이동, 정리, 설정 삭제, 이력 구분 OK")

# Scenario 2: Given 구독해제인데 1·2화만 읽음 / Then 기존 규칙 — 읽은 회차 중 다음 회차가 있는 1·2화만 이동, 3화(안 읽음)는 남고 대상 설정도 그대로
src = make(D, "일부읽음2"); naver("802", "일부읽음2")
moved, _ = run({"일부읽음2": frozenset({1, 2})})
assert moved == 2 and names(src) == ["0003 3화.zip"] and repository.get_archive_target("802") is not None, (moved, names(src))
print("2) 일부만 읽음 → 기존 아카이빙 그대로 OK")

# Scenario 3: Given 구독해제 + 모두 읽음인데 읽음 조회 실패 / Then 옮기지 않고 실패 목록에 남긴다(기존 동작)
src = make(D, "조회실패3"); naver("803", "조회실패3")
failures = []; moved, _ = run({"조회실패3": None}, failures)
assert moved == 0 and names(src) == ["0001 1화.zip", "0002 2화.zip", "0003 3화.zip"] and repository.get_archive_target("803") is not None
assert [(t, f) for t, f, _r in failures] == [("조회실패3", "(읽음 상태 확인 실패)")], failures
print("3) 읽음 조회 실패 → 옮기지 않음 OK")

# Scenario 4: Given 구독해제 + 모두 읽음인데 뷰어 미설정(조회 함수 없음) / Then 읽음 상태를 모르니 이 규칙은 적용하지 않고 기존 동작(마지막 회차만 남기고 이동)
src = make(D, "뷰어없음4"); naver("804", "뷰어없음4")
archiver.run_periodic_archive(st.archive_root, st.download_root, "", None, None, None, str(K), None)         # 앞 장면에서 남은 다른 대상도 같이 처리되므로 이 작품만 확인한다
assert names(src) == ["0003 3화.zip"] and repository.get_archive_target("804") is not None, names(src)
print("4) 뷰어 미설정 → 기존 동작 OK")

# Scenario 5: Given 구독 중(active)·제외됨(excluded) 웹툰이 모두 읽음 / Then 이 규칙의 대상이 아니다 — 마지막 회차는 남는다
src_a = make(D, "구독중5"); naver("805", "구독중5", status=repository.STATUS_ACTIVE)
src_e = make(D, "제외됨5"); naver("806", "제외됨5", status=repository.STATUS_EXCLUDED)
moved, _ = run({"구독중5": ALL, "제외됨5": ALL})
assert names(src_a) == ["0003 3화.zip"] and names(src_e) == ["0003 3화.zip"], (names(src_a), names(src_e))
assert repository.get_archive_target("805") is not None and repository.get_archive_target("806") is not None
print("5) 구독 중/제외됨은 해당 없음 OK")

# Scenario 6: Given 구독해제 + 모두 읽음인데 아카이빙 대상 설정이 없거나 꺼져 있음 / Then 건드리지 않는다(아카이빙에 설정된 웹툰만 대상)
src_n = make(D, "설정없음6"); naver("807", "설정없음6", target=False)
src_o = make(D, "꺼짐6"); naver("808", "꺼짐6", enabled=False)
moved, asked = run({"설정없음6": ALL, "꺼짐6": ALL})
assert moved == 0 and len(names(src_n)) == 3 and len(names(src_o)) == 3 and "설정없음6" not in asked and "꺼짐6" not in asked, (moved, asked)
print("6) 대상 설정이 없거나 꺼진 웹툰은 해당 없음 OK")

# Scenario 7: Given 구독해제 + 다운로드 폴더가 없음/비어 있음 + 읽음 조회는 전부 읽음 / Then 아무것도 하지 않고 대상 설정도 그대로(옮길 게 없다고 설정을 지우지 않는다)
naver("809", "폴더없음7"); empty = D / "빈폴더7"; empty.mkdir(exist_ok=True); naver("810", "빈폴더7")
moved, _ = run({"폴더없음7": ALL, "빈폴더7": ALL})
assert moved == 0 and repository.get_archive_target("809") is not None and repository.get_archive_target("810") is not None
print("7) 폴더 없음/비어 있음 → 변화 없음 OK")

# Scenario 8: Given 구독해제 + 카카오 웹툰 + 모두 읽음 / Then 카카오 폴더에서 전부 옮기고 대상 설정 삭제
src = make(K, "카카오다읽음"); kakao(9001, "카카오다읽음")
moved, _ = run({"카카오다읽음": ALL})
assert moved == 3 and not src.exists() and names(A / "보관kakao9001") == ["0001 1화.zip", "0002 2화.zip", "0003 3화.zip"]
assert repository.get_archive_target("kakao_9001") is None
print("8) 카카오 구독해제 + 모두 읽음 → 전체 이동 OK")

# Scenario 9: Given 이동 중 파일 하나가 실패 / Then 설정을 남겨 다음 정기 실행에서 다시 시도하고, 실패는 호출부 실패 목록에 전달된다
src = make(D, "실패9"); naver("811", "실패9")
real = archiver.title_archive._move_episode_file
def flaky(dest_type, s, name, policy, *a):
    if s.name.startswith("0002"): raise OSError("디스크 오류")
    return real(dest_type, s, name, policy, *a)
archiver.title_archive._move_episode_file = flaky
failures = []; prog = []
try: run({"실패9": ALL}, failures, prog)
finally: archiver.title_archive._move_episode_file = real
assert (src / "0002 2화.zip").exists() and repository.get_archive_target("811") is not None
assert [(t, f, r) for t, f, r in failures] == [("실패9", "0002 2화.zip", "디스크 오류")], failures
assert not any("아카이빙 대상에서 삭제" in line for line in prog)
moved, _ = run({"실패9": ALL})                                                                  # 다음 실행에서 이어서 끝낸다
assert not src.exists() and repository.get_archive_target("811") is None, "다음 실행에서 마무리돼야 함"
print("9) 일부 실패 → 설정 유지, 다음 실행에서 마무리 OK")

# Scenario 10: 수동 "지금 이동"은 바뀌지 않는다 — 구독해제 + 모두 읽음이어도 일반 수동 이동은 읽은 회차 중 다음 회차가 있는 것만(마지막 회차 보존)
src = make(D, "수동10"); naver("812", "수동10")
archiver.manual_archive_now(st.archive_root, st.download_root, ["812"], read_numbers_provider=lambda t, k: ALL)
assert names(src) == ["0003 3화.zip"] and repository.get_archive_target("812") is not None, names(src)
print("10) 수동 실행은 그대로 OK")

# Scenario 11: Given 완결 자동이동 켜짐 + 완결작이 대기열에 있고 모두 읽음, 기본 보관 위치는 없음 / When 정기 아카이빙 뒤 대기열 처리 / Then 새 규칙이 전부 옮기고 대상 설정과 대기열 항목이 모두 사라진다(대기열이 영영 남지 않는다)
repository.set_setting(archiver.settings._ON_FINISH_UNSUBSCRIBE_SETTING_KEY, "1")
src = make(D, "대기열11"); naver("813", "대기열11"); repository.add_pending_finish_archive("813")
run({"대기열11": ALL})
fail = []; archiver.process_pending_finish_archives(st.archive_root, st.download_root, "", None, None, fail)
assert not src.exists() and repository.get_archive_target("813") is None, "새 규칙이 전부 옮겨야 함"
assert "813" not in repository.list_pending_finish_archive(), "새 규칙이 끝낸 작품이 완결 대기열에 남음"
print("11) 완결 대기열과 겹쳐도 대기열 항목이 남지 않음 OK")

# Scenario 12: Given 대기열에 있는데 이동이 일부 실패 / Then 설정과 대기열 항목을 둘 다 남겨 다시 시도한다
src = make(D, "대기열12"); naver("814", "대기열12"); repository.add_pending_finish_archive("814")
archiver.title_archive._move_episode_file = flaky
try: run({"대기열12": ALL})
finally: archiver.title_archive._move_episode_file = real
assert (src / "0002 2화.zip").exists() and repository.get_archive_target("814") is not None and "814" in repository.list_pending_finish_archive()
print("12) 실패하면 설정·대기열 모두 유지 OK")

# Scenario 13: Given 구독해제 + 모두 읽음인데 info.xml·표지 이동만 실패(오류 로그만 남음) / Then 첫 실행은 zip만 옮기고 폴더·설정을 남기고, 다음 정기 실행이 남은 정보 파일을 옮겨 마무리한다
src = make(D, "정보실패13"); naver("815", "정보실패13")
real_meta = archiver.title_archive._archive_metadata_files_local
archiver.title_archive._archive_metadata_files_local = lambda *a, **k: None                      # 이동 실패(로그만 남기고 파일은 그대로)를 흉내 낸다
try: run({"정보실패13": ALL})
finally: archiver.title_archive._archive_metadata_files_local = real_meta
assert names(src) == [] and (src / "info.xml").exists() and repository.get_archive_target("815") is not None, "zip만 옮겨지고 정보 파일은 남아야 함"
assert names(A / "보관815") == ["0001 1화.zip", "0002 2화.zip", "0003 3화.zip"]
moved, _ = run({"정보실패13": ALL})                                                              # 읽음 조회는 옮겨진 회차까지 포함한 읽은 회차를 준다
assert not src.exists() and (A / "보관815" / "info.xml").exists() and (A / "보관815" / "cover.jpg").exists() and repository.get_archive_target("815") is None
print("13) 정보 파일 이동 실패 → 다음 실행에서 마무리 OK")

# Scenario 14: Given 구독해제인데 처음부터 받은 회차가 없고(zip 없음) 정보 파일만 있고 뷰어에는 읽은 회차가 없음 / Then 건드리지 않는다(남은 찌꺼기가 아니라 아직 받은 적 없는 작품)
src = make(D, "받은적없음14", nums=()); naver("816", "받은적없음14")
moved, _ = run({"받은적없음14": frozenset()})
assert (src / "info.xml").exists() and (src / "cover.jpg").exists() and repository.get_archive_target("816") is not None   # 원본은 그대로(기존 정기 규칙은 정보 파일을 복사만 한다)
print("14) 받은 적 없는 작품은 그대로 OK")

# Scenario 15: Given 구독해제 + 안 읽은 회차(3화)가 있는 작품인데 첫 번째 폴더 목록 조회만 일시 실패(빈 목록처럼 보임) / Then 정보 파일이 있어도 "남은 찌꺼기"로 보지 않고 안 읽은 회차는 옮기지 않으며 대상 설정도 유지한다
src = make(D, "조회흔들림15"); naver("817", "조회흔들림15")
real_list = archiver.title_archive._list_episode_files_sorted
calls15 = []
def flaky_list(title_dir):
    calls15.append(1)
    return [] if len(calls15) == 1 else real_list(title_dir)
archiver.title_archive._list_episode_files_sorted = flaky_list
try: run({"조회흔들림15": frozenset({1, 2})})
finally: archiver.title_archive._list_episode_files_sorted = real_list
assert (src / "0003 3화.zip").exists() and repository.get_archive_target("817") is not None, names(src)
print("15) 폴더 목록 조회가 일시 실패해도 안 읽은 회차는 옮기지 않음 OK")

# Scenario 16: Given 구독해제 + 모두 읽음, 첫 회차를 옮긴 직후 사용자가 중단 / Then 남은 회차·폴더·대상 설정은 그대로 / When 다음 정기 실행 / Then 남은 회차를 옮기고 설정을 삭제한다
src = make(D, "중단16"); naver("818", "중단16")
real_move = archiver.title_archive._move_episode_file
def move_then_cancel(*a):
    saved = real_move(*a)
    archiver.cancel.request()                                                                    # 한 파일이 끝난 뒤 중단 요청
    return saved
archiver.title_archive._move_episode_file = move_then_cancel
try: run({"중단16": ALL})
finally: archiver.title_archive._move_episode_file = real_move; archiver.cancel.reset()
assert names(src) == ["0002 2화.zip", "0003 3화.zip"] and repository.get_archive_target("818") is not None, names(src)
assert names(A / "보관818") == ["0001 1화.zip"], names(A / "보관818")
moved, _ = run({"중단16": ALL})                                                                  # 다음 실행은 읽음 조회 결과가 같고(남은 회차 모두 읽음) 이어서 옮긴다
assert not src.exists() and names(A / "보관818") == ["0001 1화.zip", "0002 2화.zip", "0003 3화.zip"] and repository.get_archive_target("818") is None
print("16) 중단 후 다음 실행에서 이어서 마무리 OK")

print("ALL OK")
