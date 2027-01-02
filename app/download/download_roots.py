"""
다운로드 폴더 해석 — 네이버와 카카오페이지를 서로 다른 폴더에 받을 수 있게, "지금 실제로 쓰는 폴더"를 한 곳에서 정한다.

- 네이버 폴더: 설정(naver_download_root)이 있으면 그것, 없으면 환경변수 DOWNLOAD_ROOT.
- 카카오페이지 폴더: 설정(kakao_download_root)이 있으면 그것, 없으면 네이버 폴더(같은 폴더에 받던 예전 동작).
- 아카이빙의 폴더/일괄 이동은 폴더를 이름표("archive" | "download" | "kakao_download")로 가리킨다. "download"는 네이버 폴더다.
  "download_base"는 컨테이너에 마운트된 다운로드 폴더 자체(DOWNLOAD_ROOT)로, 다운로드 폴더를 고르는 화면이 그 아래를 찾아볼 때 쓴다 —
  선택한 폴더를 따라 움직이지 않는 고정된 출발점이다.
  웹툰 유형 아카이빙 대상은 실행할 때마다 폴더를 새로 받아 쓰므로 폴더를 바꿔도 자동으로 따라간다(옮기는 건 사용자 몫).
"""

from pathlib import Path

from app import repository
from app.download.kakao import engine as kakao_page_download
from app.core.path_guard import is_within_root

NAVER_ROOT_SETTING_KEY = "naver_download_root"
LOCAL_ROOT_NAMES = ("archive", "download", "kakao_download", "download_base")


def naver_root(settings) -> str:
    return repository.get_setting(NAVER_ROOT_SETTING_KEY) or settings.download_root


def kakao_root(settings) -> str:
    return kakao_page_download.effective_download_root(naver_root(settings))


def local_root_path(name: str, settings) -> str:
    """로컬 폴더 이름표 → 실제 경로."""
    if name == "archive":
        return settings.archive_root
    if name == "download_base":
        return settings.download_root
    return kakao_root(settings) if name == "kakao_download" else naver_root(settings)


def host_path_of(container_path: str, settings) -> str:
    """컨테이너 안 경로를 호스트 경로로 바꿔 보여준다(마운트된 다운로드 폴더 아래일 때만, 호스트 경로를 알 때만). 모르면 ""."""
    host = settings.webtoon_download_host_path.strip()
    base = settings.download_root.rstrip("/")
    if not host or not (container_path == base or container_path.startswith(base + "/")):
        return ""
    rest = container_path[len(base):].strip("/")
    if not rest:
        return host
    sep = "\\" if "\\" in host else "/"  # 윈도우 경로면 역슬래시로 이어 붙인다
    return host.rstrip("\\/") + sep + rest.replace("/", sep)


def allowed_roots(settings) -> list[str]:
    """설정 화면/복원이 "다운로드 폴더"로 받아 주는 폴더들: DOWNLOAD_ROOT와 환경변수 ALLOWED_DOWNLOAD_ROOTS(쉼표로 구분, 절대 경로만)."""
    return [settings.download_root, *(item for item in _allowed_entries(settings) if Path(item).is_absolute())]


def _allowed_entries(settings) -> list[str]:
    return [item for item in (part.strip() for part in settings.allowed_download_roots.split(",")) if item]


def ignored_allowed_entries(settings) -> list[str]:
    """ALLOWED_DOWNLOAD_ROOTS에 적었지만 절대 경로가 아니라서 무시되는 항목(시작할 때 경고하려고)."""
    return [item for item in _allowed_entries(settings) if not Path(item).is_absolute()]


def warn_ignored_allowed_entries(logger, settings) -> None:
    ignored = ignored_allowed_entries(settings)
    if ignored:
        logger.warning("환경변수 ALLOWED_DOWNLOAD_ROOTS의 항목이 절대 경로가 아니라서 무시합니다: %s", ", ".join(ignored))


def is_allowed_root(path: str, settings) -> bool:
    return any(is_within_root(root, path) for root in allowed_roots(settings))


NOT_ALLOWED_HINT = "다운로드 폴더는 DOWNLOAD_ROOT 아래이거나 환경변수 ALLOWED_DOWNLOAD_ROOTS에 적어 둔 폴더 아래여야 합니다."
