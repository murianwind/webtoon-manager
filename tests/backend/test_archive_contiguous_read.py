"""아카이빙 읽음 규칙 — 앞 회차부터 차례로 보다가 처음 안 읽은 회차나 다음 회차가 빠진 곳에서 멈춘다(읽은 N화는 N+1화가 다운로드 폴더에 있어야 옮긴다).
중간에 빠진 회차가 있으면 그 앞 회차를 남겨 두어, 빠진 회차가 나중에 받아져도 폴더에서 이어 읽을 수 있게 한다.
뷰어가 설정되지 않았으면(읽음 정보 없음) 예전처럼 마지막 회차만 남기고 옮긴다."""
from pathlib import Path

from app import db, archiver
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


def job(title, base, read_numbers):
    return TitleArchiveJob(archive_root=st.archive_root, download_root=st.download_root, title_id="77", title_name=title, base_path=base, policy="skip",
                           trigger_type="periodic", keep_last=True, read_numbers=read_numbers)


# Scenario 6: Given 다운로드 폴더 19·20·22·23화, 19·20화 읽음 When 아카이빙 Then 19화만 옮기고, 21화가 없어 20화부터 남겼다고 로그에 남긴다
src = make("연속A", [19, 20, 22, 23])
lines = []
moved = archiver._archive_title(job("연속A", "보관연속A", frozenset({19, 20})), ProgressReport(lines.append))
assert moved == 1 and left(src) == ["0020 20화.zip", "0022 22화.zip", "0023 23화.zip"], left(src)
assert any("21화가 없어서 20화부터 남겨 둠" in line for line in lines), lines
# Scenario 7: Given 21화가 받아짐 When 다시 아카이빙 Then 20화를 옮기고, 21화를 안 읽어서 남겼다고 로그에 남긴다
(src / "0021 21화.zip").write_bytes(b"zip21")
lines = []
moved = archiver._archive_title(job("연속A", "보관연속A", frozenset({19, 20})), ProgressReport(lines.append))
assert moved == 1 and left(src) == ["0021 21화.zip", "0022 22화.zip", "0023 23화.zip"], left(src)
assert any("21화를 아직 안 읽어서 21화부터 남겨 둠" in line for line in lines), lines
print("6·7) 아카이빙 연결과 로그 OK")

# Scenario 8: Given 뷰어 미설정(읽음 정보 없음) When 아카이빙 Then 예전처럼 마지막 회차만 남긴다(빠진 회차와 무관)
src = make("연속B", [19, 20, 22, 23])
moved = archiver._archive_title(job("연속B", "보관연속B", None), ProgressReport())
assert moved == 3 and left(src) == ["0023 23화.zip"], left(src)
print("8) 읽음 정보 없으면 기존 동작 OK")
print("\n전부 통과")
