"""이동에 실패한 회차를 아카이빙 이력에 남긴다 — 성공한 줄은 각 이동 코드가 파일을 옮긴 직후 직접 남기고, 실패는 세 곳(웹툰 대상, 폴더 대상, 폴더 일괄 이동)이 같은 방식으로 남기도록 여기 한 곳에 둔다.
이력을 못 남겨도(DB 오류) 나머지 파일 이동을 멈추지 않는다 — 이 줄은 기록일 뿐이다."""
import logging

from app import repository

log = logging.getLogger(__name__)


def record_failed_move(title_id: str, title_name: str, file_name: str, trigger_type: str, error: object) -> None:
    try:
        repository.add_archive_history(title_id, title_name, file_name, trigger_type, status=repository.ARCHIVE_STATUS_FAILED, error_msg=str(error))
    except Exception as history_error:  # 기록 실패가 이동 루프를 끊으면 안 된다 — 흔적만 남긴다
        log.warning("이동 실패 이력 저장 실패 (%s/%s): %s", title_name, file_name, history_error)
