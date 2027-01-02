"""파일 이름으로 "사이트의 각 회차를 갖고 있는가"를 확인한다(네이버) — 파일 앞 번호는 회차 번호가 아니라 받은 순번이라(zipper) 부제목으로 맞춘다.

이름이 받은 그대로("{번호} {작품} {부제목}" 또는 "{번호} {부제목}")이거나 파일 이름 틀로 만든 것과 낱말 단위로 정확히 같아야 그 회차로 본다.
확인할 수 없는 경우(틀에 부제목이 없음, 같은 부제목의 회차가 여럿)는 "없음"이다.
"""

import re

from app.core.file_utils import remove_forbidden_str

_WORD_RE = re.compile(r"[0-9a-zA-Z가-힣]+")
_NUMBER_MARK = "0NUMBER0"  # 틀의 {episode_no}/{page_count} 자리 — 파일에서는 아무 숫자나 온다
_DOWNLOAD_NAME_PATTERNS = ("{episode_no} {title} {subtitle}", "{episode_no} {subtitle}")


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(remove_forbidden_str(text).replace("[", "").replace("]", ""))  # 압축 파일 이름은 대괄호를 뗀다(zipper)


def _name_pattern(template: str, title: str, writer_names: list[str], subtitle: str) -> re.Pattern:
    text = template.replace("{episode_no}", _NUMBER_MARK).replace("{page_count}", _NUMBER_MARK)
    text = text.replace("{title}", title).replace("{author}", ", ".join(writer_names)).replace("{subtitle}", subtitle)
    return re.compile(" ".join(_words(text)).replace(_NUMBER_MARK, r"\d+"))


def has_every_episode(subtitles: list[str], stems: list[str], title: str, writer_names: list[str], template: str) -> bool:
    """subtitles(사이트의 모든 회차 부제목)마다 맞는 파일이 stems(확장자를 뗀 파일 이름)에 있으면 True."""
    keys = [" ".join(_words(subtitle)) for subtitle in subtitles]
    if not keys or "" in keys or len(set(keys)) != len(keys):
        return False
    names = [" ".join(_words(stem)) for stem in stems]
    templates = [*_DOWNLOAD_NAME_PATTERNS, *([template] if "{subtitle}" in template else [])]
    for subtitle in subtitles:
        patterns = [_name_pattern(each, title, writer_names, subtitle) for each in templates]
        if not any(pattern.fullmatch(name) for pattern in patterns for name in names):
            return False
    return True


def names_title(stem: str, title: str) -> bool:
    """파일 이름에 작품 제목이 낱말 단위로 들어 있는가 — 여러 작품이 함께 쓸 수 있는 폴더에서 이 작품의 파일만 고른다."""
    return f" {' '.join(_words(title))} " in f" {' '.join(_words(stem))} "
