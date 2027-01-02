"""마지막으로 받은 회차 찾기(folder_scanner.py) 특성화 테스트 — zip 파일 이름 속 부제목을 사이트 회차 목록과 맞춰 실제 회차 번호를 찾는 현재 동작을 고정한다.

zip 맨 앞 숫자는 끊김 없는 일련번호일 뿐 네이버 회차 번호가 아니라서 쓰지 않고, 파일 이름에 남은 부제목으로 위치를 찾는다.
"""
import tempfile
from pathlib import Path

from app.download.naver import folder_scanner
from app.models import EpisodeInfo

EPISODES = [EpisodeInfo(1, "1화 시작", False), EpisodeInfo(2, "2화: 두 번째", False), EpisodeInfo(10, "[10화] 열 번째 이야기!", False), EpisodeInfo(11, "11화 마지막", False)]


def folder(*names, title="작품"):
    path = Path(tempfile.mkdtemp()) / title          # zip 이름 가운데의 작품 이름은 작품 폴더 이름이다(zipper가 그렇게 만든다)
    path.mkdir()
    for name in names: (path / name).write_bytes(b"x")
    return path


find = folder_scanner.find_last_downloaded_episode_no
# Scenario 1: 정규화 — 한글/영문/숫자만 남겨서 비교하고(공백과 특수문자 차이 무시), 앞의 일련번호 부분은 떼고 비교한다
assert folder_scanner._normalize_for_match("2화: 두 번째!") == "2화두번째" and folder_scanner._normalize_for_match(None) == ""
# Scenario 2: 폴더가 아니거나 회차 목록이 비었거나 zip이 없으면 0(호출자는 DB에 저장된 값을 그대로 쓴다)
assert find(Path(tempfile.mkdtemp()) / "없음", EPISODES) == 0 and find(folder("a.zip"), []) == 0 and find(folder("메모.txt"), EPISODES) == 0
# Scenario 3: 일련번호가 가장 큰 zip을 "마지막"으로 보고, 그 파일 이름 속 부제목과 맞는 회차 번호를 돌려준다(일련번호 109가 회차 번호가 아니다)
assert find(folder("001 작품 1화 시작.zip", "109 작품 2화 두 번째.zip"), EPISODES) == 2
# Scenario 4: 특수문자/공백이 달라도 맞는다
assert find(folder("050 작품 10화 열 번째 이야기.zip"), EPISODES) == 10
# Scenario 5: 부제목이 파일 이름에 "포함"되기만 해서는 맞지 않는다 — 일련번호와 작품 이름을 뗀 나머지가 부제목과 정확히 같아야 한다
assert find(folder("003 작품 11화 마지막 1화 시작.zip"), EPISODES) == 0
SHORT = [EpisodeInfo(1, "1화", False), EpisodeInfo(11, "11화", False)]
assert find(folder("011 작품 11화.zip"), SHORT) == 11 and find(folder("001 작품 1화.zip"), SHORT) == 1          # "1화"가 "11화" 파일에 맞지 않는다
assert find(folder("005 1화 시작.zip"), EPISODES) == 1                                                          # 작품 이름이 없는 이름도 부제목만으로 맞춘다
assert find(folder("005 작품 작품 1화 시작.zip"), [EpisodeInfo(4, "작품 1화 시작", False)]) == 4               # 부제목이 작품 이름으로 시작해도 맞는다
# Scenario 5-2: 같은 부제목인 회차가 여럿이면 DB에 기록된 마지막 회차(near_no)에 가장 가까운 회차를 고르고, 기록이 없으면 고르지 않는다(0)
SEASONS = [EpisodeInfo(1, "프롤로그", False), EpisodeInfo(2, "1화", False), EpisodeInfo(40, "프롤로그", False), EpisodeInfo(41, "1화", False)]
assert find(folder("002 작품 프롤로그.zip"), SEASONS) == 0
assert find(folder("002 작품 프롤로그.zip"), SEASONS, near_no=3) == 1 and find(folder("042 작품 프롤로그.zip"), SEASONS, near_no=39) == 40
assert find(folder("002 작품 프롤로그.zip"), SEASONS, near_no=0) == 1                                           # 기록이 0이면 앞 회차(뒤로 뛰어 중간을 놓치지 않게)
assert find(folder("002 작품 프롤로그.zip"), SEASONS, near_no=20) == 1                                          # 거리가 같으면 앞 회차
# Scenario 6: 맞는 회차가 없거나 이름이 비교할 글자로 비면 0
assert find(folder("010 작품 전혀 다른 제목.zip"), EPISODES) == 0 and find(folder("010.zip"), EPISODES) == 0 and find(folder("010 !!!.zip"), EPISODES) == 0
# Scenario 7: 일련번호가 없는 zip은 가장 앞으로 밀리고(번호 있는 zip이 마지막), 확장자 대소문자는 구분하지 않는다
assert find(folder("메모 11화 마지막.zip", "002 작품 1화 시작.ZIP"), EPISODES) == 1
assert folder_scanner._latest_zip_filename(Path(tempfile.mkdtemp())) is None
print("ALL OK")
