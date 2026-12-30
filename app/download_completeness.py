"""사이트의 회차를 모두 받았는지 확인한다 — 뷰어를 설정하지 않은 정기 아카이빙이 구독해제한 완결작을 마지막 회차까지 옮길지 정할 때 쓴다.

다운로드 폴더의 파일은 아카이빙으로 옮겨지므로, "받았다"의 기준은 카카오는 받은 회차 번호 목록이다. 네이버는 마지막으로 받은 회차 번호만 기록해 중간
누락을 모르므로, 다운로드 폴더와 보관 폴더에 있는 회차 파일 수도 사이트 회차 수 이상이어야 한다.
돌려주는 값: True 모두 받음, False 못 받은 회차가 있거나 기록이 없음, None 사이트의 회차 목록을 확인하지 못함.
"""

import aiohttp

from app import kakao_page_download, naver_api, repository
from app.cookie_loader import get_adult_cookies

KAKAO_ID_PREFIX = "kakao_"


async def _naver_all_downloaded(session: aiohttp.ClientSession, title_id: str, held_count: int, settings) -> bool | None:
    webtoon = repository.get(title_id)
    if webtoon is None:
        return False
    cookies = (get_adult_cookies(settings.cookie_file_path) if webtoon.is_adult else None) or {}
    episodes = await naver_api.fetch_all_episodes(session, title_id, cookies, settings.request_timeout_seconds)
    if not episodes:  # 첫 페이지 요청이 실패했거나 접근할 수 없으면 빈 목록이 온다
        return None
    return webtoon.last_downloaded_no >= episodes[-1].episode_no and held_count >= len(episodes)


async def _kakao_all_downloaded(series_id: int, settings) -> bool | None:
    recorded = repository.get_kakao_downloaded_numbers(series_id)
    if not recorded:
        return False
    async with kakao_page_download.new_session() as session:
        listing = await kakao_page_download.client_or_anonymous(session, settings.request_timeout_seconds).list_episodes(series_id)
    if listing is None or not listing[1]:
        return None
    return {episode.number for episode in listing[1] if episode.number > 0} <= recorded


async def all_episodes_downloaded(session: aiohttp.ClientSession, title_id: str, held_count: int | None, settings) -> bool | None:
    """title_id는 아카이빙 대상의 id(네이버 title_id 또는 "kakao_<번호>"), held_count는 두 폴더의 회차 파일 수(네이버만)."""
    if title_id.startswith(KAKAO_ID_PREFIX):
        return await _kakao_all_downloaded(int(title_id[len(KAKAO_ID_PREFIX):]), settings)
    return await _naver_all_downloaded(session, title_id, held_count, settings)
