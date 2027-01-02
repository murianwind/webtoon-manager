"""관심 작가로 등록할 대상을 고르는 규칙 — 네이버(작품 정보)와 카카오(작품 "정보")가 같이 쓴다."""


def prefer_original(originals: list, writers: list) -> list:
    """원작자가 있으면 원작자 전원, 없으면 글 작가 전원(그림 작가는 제외)."""
    return list(originals) or list(writers)


def role_label(originals: list) -> str:
    """prefer_original이 고른 쪽의 이름 — 이력 문구에 쓴다."""
    return "원작자" if originals else "작가"
