"""아카이빙 읽음 규칙 — 앞 회차부터 차례로 보다가 처음 안 읽은 회차나 다음 회차가 빠진 곳에서 멈춘다(읽은 N화는 N+1화를 받았어야 옮긴다).
"받았다"는 다운로드 폴더에 있거나 이미 보관 폴더로 옮긴 것이다(카카오: 받은 회차 기록, 네이버: zip 번호가 이어 붙는 일련번호라 폴더 안의 빈 번호는 옮긴 흔적).
중간에 아직 못 받은 회차가 있으면 그 앞 회차를 남겨 두어, 빠진 회차가 나중에 받아져도 폴더에서 이어 읽을 수 있게 한다.
뷰어가 설정되지 않았으면(읽음 정보 없음) 예전처럼 마지막 회차만 남기고 옮긴다."""
from pathlib import Path

from app import db, archiver, repository
from app.archiver.params import ProgressReport, TitleArchiveJob
from app.archiver.read_filter import ReadStop, select_contiguous_read
from app.config import get_settings

db.get_connection()
st = get_settings()
A = Path(st.archive_root); D = Path(st.download_root); A.mkdir(parents=True, exist_ok=True); D.mkdir(parents=True, exist_ok=True)


def files_of(*nums):
    return [(n, Path(f"{n:04d}.zip")) for n in nums]


def nums(selected):
    return [n for n, _p in selected]


# Scenario 1: Given 19·20화 읽음, 22·23화 안 읽음(21화 없음) When 고르면 Then 19화만 — 20화는 21화가 없어서 남는다
selected, stop = select_contiguous_read(files_of(19, 20, 22, 23), frozenset({19, 20}))
assert nums(selected) == [19] and stop == ReadStop(20, "next_missing"), (selected, stop)
# Scenario 2: Given 21화가 받아짐 When 다시 고르면 Then 20화도 옮긴다(21화는 안 읽어서 멈춤)
selected, stop = select_contiguous_read(files_of(20, 21, 22, 23), frozenset({19, 20}))
assert nums(selected) == [20] and stop == ReadStop(21, "unread"), (selected, stop)
print("1·2) 빠진 회차가 받아지면 그 앞 회차를 옮김 OK")

# Scenario 3: Given 19·20화 읽음, 24·25화 안 읽음 When 22화가 생겨도 Then 20화는 남는다(21화가 있어야 옮김)
assert nums(select_contiguous_read(files_of(19, 20, 24, 25), frozenset({19, 20}))[0]) == [19]
assert nums(select_contiguous_read(files_of(19, 20, 22, 24, 25), frozenset({19, 20}))[0]) == [19]
print("3) 다른 회차가 생겨도 바로 다음 회차가 없으면 남김 OK")

# Scenario 4: Given 20화 안 읽음, 21화 읽음, 22화 있음 When 고르면 Then 20화에서 멈춰 아무것도 옮기지 않는다(21화가 20화보다 먼저 옮겨지지 않게)
selected, stop = select_contiguous_read(files_of(20, 21, 22), frozenset({21}))
assert selected == [] and stop == ReadStop(20, "unread"), (selected, stop)
print("4) 앞 회차를 안 읽었으면 뒤 회차도 안 옮김 OK")

# Scenario 5: 전부 읽어도 마지막 회차는 다음 회차가 없어서 남는다. 하나도 안 읽었으면 아무것도 안 옮긴다. 파일이 없으면 멈춘 곳도 없다
selected, stop = select_contiguous_read(files_of(1, 2, 3, 4), frozenset({1, 2, 3, 4}))
assert nums(selected) == [1, 2, 3] and stop == ReadStop(4, "next_missing")
assert select_contiguous_read(files_of(1, 2), frozenset()) == ([], ReadStop(1, "unread"))
assert select_contiguous_read([], frozenset({1})) == ([], None)
print("5) 마지막 회차·안 읽음·빈 폴더 OK")


def make(title, ns):
    d = D / title
    d.mkdir(parents=True, exist_ok=True)
    for p in d.glob("*.zip"):
        p.unlink()
    for n in ns:
        (d / f"{n:04d} {n}화.zip").write_bytes(f"zip{n}".encode())
    return d


def left(d):
    return sorted(p.name for p in Path(d).glob("*.zip"))


def job(title, base, read_numbers, title_id="77", kakao=False):
    return TitleArchiveJob(archive_root=st.archive_root, download_root=st.download_root, title_id=title_id, title_name=title, base_path=base, policy="skip",
                           trigger_type="periodic", keep_last=True, read_numbers=read_numbers, kakao=kakao)


def kakao_title(series_id, title, record):
    repository.upsert_new_kakao_webtoon(series_id, title, status=repository.STATUS_ACTIVE)
    repository.set_kakao_downloaded_numbers(series_id, record)
    return {"title_id": f"kakao_{series_id}", "kakao": True}


# Scenario 5-2: 이미 옮긴 회차(moved_numbers)는 받은 회차로 본다 — 폴더 20·22·23화, 21화는 옮김, 20·22화 읽음 → 20·22화
selected, stop = select_contiguous_read(files_of(20, 22, 23), frozenset({20, 22}), moved_numbers=frozenset({21}))
assert nums(selected) == [20, 22] and stop == ReadStop(23, "unread"), (selected, stop)
print("5-2) 이미 옮긴 회차는 받은 회차로 봄 OK")


# Scenario 6: Given 카카오 작품, 다운로드 폴더 19·20·22·23화(21화는 아직 못 받음 — 받은 회차 기록에도 없음), 19·20화 읽음 When 아카이빙 Then 19화만 옮기고, 21화가 없어 20화부터 남겼다고 로그에 남긴다
KA = kakao_title(7701, "연속A", {19, 20, 22, 23})
src = make("연속A", [19, 20, 22, 23])
lines = []
moved = archiver._archive_title(job("연속A", "보관연속A", frozenset({19, 20}), **KA), ProgressReport(lines.append))
assert moved == 1 and left(src) == ["0020 20화.zip", "0022 22화.zip", "0023 23화.zip"], left(src)
assert any("21화가 없어서 20화부터 남겨 둠" in line for line in lines), lines
# Scenario 7: Given 21화가 받아짐 When 다시 아카이빙 Then 20화를 옮기고, 21화를 안 읽어서 남겼다고 로그에 남긴다
(src / "0021 21화.zip").write_bytes(b"zip21")
lines = []
moved = archiver._archive_title(job("연속A", "보관연속A", frozenset({19, 20}), **KA), ProgressReport(lines.append))
assert moved == 1 and left(src) == ["0021 21화.zip", "0022 22화.zip", "0023 23화.zip"], left(src)
assert any("21화를 아직 안 읽어서 21화부터 남겨 둠" in line for line in lines), lines
print("6·7) 아카이빙 연결과 로그 OK")

# Scenario 8: Given 뷰어 미설정(읽음 정보 없음) When 아카이빙 Then 예전처럼 마지막 회차만 남긴다(빠진 회차와 무관)
src = make("연속B", [19, 20, 22, 23])
moved = archiver._archive_title(job("연속B", "보관연속B", None), ProgressReport())
assert moved == 3 and left(src) == ["0023 23화.zip"], left(src)
print("8) 읽음 정보 없으면 기존 동작 OK")

# Scenario 9: Given 카카오 작품, 폴더 20·22·23화, 21화는 이미 옮김(받은 회차 기록에 있음, 예전 규칙이 남긴 폴더) / 20·22화 읽음 When 아카이빙 Then 20·22화를 옮긴다
KC = kakao_title(7703, "연속C", {19, 20, 21, 22, 23})
src = make("연속C", [20, 22, 23])
moved = archiver._archive_title(job("연속C", "보관연속C", frozenset({20, 21, 22}), **KC), ProgressReport())
assert moved == 2 and left(src) == ["0023 23화.zip"], left(src)
print("9) 이미 옮긴 카카오 회차는 받은 회차로 봄 OK")

# Scenario 9-2: Given 받은 회차 기록이 아직 없는 카카오 작품, 아카이빙 이력에 21화가 있고 폴더 20·22·23화 / 20·22화 읽음 When 아카이빙 Then 기록을 이력으로 만들어 20·22화를 옮긴다
repository.upsert_new_kakao_webtoon(7704, "연속E", status=repository.STATUS_ACTIVE)
assert repository.get_kakao_downloaded_numbers(7704) is None
repository.add_archive_history("kakao_7704", "연속E", "0021_21화.zip", "periodic")
src = make("연속E", [20, 22, 23])
moved = archiver._archive_title(job("연속E", "보관연속E", frozenset({20, 22}), title_id="kakao_7704", kakao=True), ProgressReport())
assert moved == 2 and left(src) == ["0023 23화.zip"], left(src)
print("9-2) 기록 없는 카카오 작품은 아카이빙 이력으로 기록을 만들어 판정 OK")

# Scenario 10: Given 네이버 작품, 1~8화를 모두 읽었고 지난 실행에서 5화만 옮기지 못해 폴더에 5·8화가 남음(6·7화는 옮김) When 다시 아카이빙 Then 5화를 다시 옮긴다
src = make("연속D", [5, 8])
moved = archiver._archive_title(job("연속D", "보관연속D", frozenset(range(1, 9))), ProgressReport())
assert moved == 1 and left(src) == ["0008 8화.zip"], left(src)
print("10) 네이버 폴더의 빈 번호는 옮긴 회차로 봄(실패한 회차 다시 시도) OK")
print("\n전부 통과")
