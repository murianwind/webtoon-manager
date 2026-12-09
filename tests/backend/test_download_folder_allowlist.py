"""다운로드 폴더 설정은 DOWNLOAD_ROOT 아래나 ALLOWED_DOWNLOAD_ROOTS(허용 목록) 아래만 받는다 — 인증 없는 앱에서 설정 하나로
서버의 아무 폴더(/, /etc, 앱 데이터)나 "다운로드 폴더"로 삼지 못하게 하는 방어. 설정 저장과 백업 복원 두 입구 모두 같은 검사를 쓴다.

- 저장(POST /api/settings/download-roots): 허용 밖이면 400.
- 복원(/api/restore): 백업 안의 폴더 설정이 허용 밖이면 기본 폴더로 되돌리고 경고한다(복원 자체는 계속).
- 환경변수를 안 쓰면 DOWNLOAD_ROOT 아래만 허용한다. 이름만 비슷한 형제 폴더, ../ 우회, 밖을 가리키는 심볼릭 링크는 막는다.
"""
import asyncio
import os
import tempfile
from pathlib import Path

import httpx

from app import backup_restore, db, download_roots, kakao_page_download as kp, repository
from app.config import Settings, get_settings
db.get_connection()
import app.main as m

BASE = Path(os.environ["DOWNLOAD_ROOT"]).resolve()
OUTSIDE = Path(tempfile.mkdtemp()).resolve()                        # 다운로드 폴더 밖의 쓸 수 있는 폴더(예: 별도 마운트)
EVIL = BASE.parent / (BASE.name + "_evil"); EVIL.mkdir()            # 이름이 DOWNLOAD_ROOT로 "시작"하는 형제 폴더 — startswith로 검사하면 뚫린다
INSIDE = BASE / "Naver"; INSIDE.mkdir()
LINK = BASE / "link_out"; os.symlink(OUTSIDE, LINK)                 # DOWNLOAD_ROOT 안에 있지만 바깥을 가리키는 링크


def use_allowed(value: str) -> None:
    if value: os.environ["ALLOWED_DOWNLOAD_ROOTS"] = value
    else: os.environ.pop("ALLOWED_DOWNLOAD_ROOTS", None)
    get_settings.cache_clear()


async def post(c, naver="", kakao=""):
    return await c.post("/api/settings/download-roots", json={"naver": naver, "kakao": kakao})


async def main():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        # Scenario 1: 환경변수가 없으면 DOWNLOAD_ROOT 아래만 허용 — 안(자신 포함)은 통과, 밖은 400
        use_allowed("")
        assert (await post(c, naver=str(BASE))).status_code == 200 and (await post(c, naver=str(INSIDE), kakao=str(INSIDE))).status_code == 200
        for bad in (OUTSIDE, EVIL, BASE.parent, Path("/"), Path("/etc"), BASE / ".." / OUTSIDE.name, LINK):
            r = await post(c, naver=str(bad)); assert r.status_code == 400 and "ALLOWED_DOWNLOAD_ROOTS" in r.json()["detail"], (bad, r.status_code, r.text)
            r = await post(c, kakao=str(bad)); assert r.status_code == 400, bad                                                     # 카카오 폴더도 같다
        assert repository.get_setting(download_roots.NAVER_ROOT_SETTING_KEY) == str(INSIDE)                                           # 거부된 요청은 아무것도 바꾸지 않는다
        assert (await post(c)).status_code == 200                                                                                     # 비우면 기본 폴더로 되돌림(검사 대상 아님)
        print("1) 환경변수 없음: DOWNLOAD_ROOT 아래만 OK")

        # Scenario 2: 허용 목록에 적은 폴더(와 그 아래)는 통과, 같은 이름으로 시작하는 형제와 목록에 없는 곳은 400
        use_allowed(f"{OUTSIDE}, ,relative/dir")                                                                                      # 공백/빈 항목/상대경로는 무시
        sub = OUTSIDE / "kakao"; sub.mkdir()
        assert (await post(c, naver=str(OUTSIDE), kakao=str(sub))).status_code == 200
        assert (await post(c, naver=str(INSIDE))).status_code == 200                                                                  # DOWNLOAD_ROOT는 목록과 상관없이 늘 허용
        lookalike = OUTSIDE.parent / (OUTSIDE.name + "_evil"); lookalike.mkdir()
        assert (await post(c, kakao=str(lookalike))).status_code == 400
        assert (await post(c, kakao=str(EVIL))).status_code == 400
        assert (await post(c, kakao=str(OUTSIDE / ".." / lookalike.name))).status_code == 400
        assert (await post(c, kakao=str(LINK))).status_code == 200                                                                    # 링크가 가리키는 곳(OUTSIDE)이 허용이면 통과
        assert Settings().allowed_download_roots == f"{OUTSIDE}, ,relative/dir"
        print("2) 허용 목록: 목록 아래만 OK")

        # Scenario 3: 허용 목록이 있어도 링크가 가리키는 곳이 허용 밖이면 막는다(링크 이름이 아니라 실제 위치로 검사)
        use_allowed(str(INSIDE))
        assert (await post(c, naver=str(LINK))).status_code == 400
        assert (await post(c, naver=str(INSIDE))).status_code == 200
        print("3) 심볼릭 링크는 실제 위치로 검사 OK")

        # Scenario 4: 복원 — 허용 밖 폴더 설정은 기본으로 되돌리고 경고, 허용 안은 그대로(복원 자체는 계속된다)
        use_allowed("")
        repository.set_setting(download_roots.NAVER_ROOT_SETTING_KEY, str(INSIDE)); repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, str(OUTSIDE))
        backup = repository.export_all()
        repository.set_setting(download_roots.NAVER_ROOT_SETTING_KEY, None); repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, None)
        r = await c.post("/api/restore", json=backup); j = r.json()
        assert r.status_code == 200 and j["status"] == "restored", r.text
        assert repository.get_setting(download_roots.NAVER_ROOT_SETTING_KEY) == str(INSIDE)
        assert repository.get_setting(kp.DOWNLOAD_ROOT_SETTING_KEY) is None
        warning = next(w for w in j["warnings"] if str(OUTSIDE) in w)
        assert "카카오페이지" in warning and "ALLOWED_DOWNLOAD_ROOTS" in warning and not any(str(INSIDE) in w and "되돌렸" in w for w in j["warnings"]), j["warnings"]
        # 허용 목록에 넣어 둔 환경이면 같은 백업이 그대로 복원된다
        use_allowed(str(OUTSIDE))
        j = (await c.post("/api/restore", json=backup)).json()
        assert repository.get_setting(kp.DOWNLOAD_ROOT_SETTING_KEY) == str(OUTSIDE) and not any("되돌렸" in w for w in j["warnings"]), j["warnings"]
        # 없는 폴더는 예전처럼 되돌린다(허용 여부와 별개)
        repository.set_setting(kp.DOWNLOAD_ROOT_SETTING_KEY, str(OUTSIDE / "없는폴더"))
        assert any("이 환경에 없어서" in w for w in backup_restore.check_environment(get_settings(), fix=True)["warnings"])
        assert repository.get_setting(kp.DOWNLOAD_ROOT_SETTING_KEY) is None
        print("4) 복원: 허용 밖은 기본으로 되돌리고 경고 OK")


asyncio.run(main())
print("ALL OK")
