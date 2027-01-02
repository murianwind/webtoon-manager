"""카카오페이지 회차 제목에서 작품 제목을 뺀 부제목 — 작품 제목 뒤에 붙은 구분 기호('-')는 파일 이름에 남기지 않는다.
실제 사례: 작품 '이계 검왕 생존기', 회차 제목 '이계 검왕 생존기- 88화' → 0089_88화.zip (예전엔 0089_-88화.zip)."""
from app import db
db.get_connection()
from app.download.kakao.engine.models import derive_subtitle, episode_zip_name

S = "이계 검왕 생존기"

# 시나리오 1: 작품 제목 바로 뒤에 '-'가 붙은 제목 — 구분 기호와 공백을 뗀다
assert derive_subtitle("이계 검왕 생존기- 88화", S) == "88화", derive_subtitle("이계 검왕 생존기- 88화", S)
assert episode_zip_name(89, derive_subtitle("이계 검왕 생존기- 88화", S)) == "0089_88화.zip"

# 시나리오 2: 구분 기호가 여러 모양이어도 같다(' - ', '-', '–', ':' 앞뒤 공백)
for raw in ("이계 검왕 생존기 - 88화", "이계 검왕 생존기-88화", "이계 검왕 생존기 – 88화", "이계 검왕 생존기 88화"):
    assert derive_subtitle(raw, S) == "88화", (raw, derive_subtitle(raw, S))

# 시나리오 3: 기존 동작은 그대로 — 구분 기호가 없으면 그대로, 부제목 안의 '-'는 건드리지 않는다
assert derive_subtitle("탈조클럽 26화", "탈조클럽") == "26화"
assert derive_subtitle("이계 검왕 생존기 외전 - 1화", S) == "외전 - 1화"
assert derive_subtitle("다른 제목 3화", S) == "다른 제목 3화"            # 작품 제목으로 시작하지 않으면 그대로
assert derive_subtitle("이계 검왕 생존기", S) == "이계 검왕 생존기"       # 뺄 게 남지 않으면 원래 제목 그대로
assert derive_subtitle("이계 검왕 생존기 -", S) == "이계 검왕 생존기 -"   # 구분 기호만 남아도 빈 이름이 되지 않는다
print("전부 통과")
