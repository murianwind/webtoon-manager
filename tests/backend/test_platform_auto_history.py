"""작가/태그 동기화 · 구독/작가 등록 · 메타 동기화를 네이버/카카오가 같은 규칙으로 처리하고, 플랫폼과 정기/수동을 나눠 통합 이력에 남긴다."""
import asyncio
from types import SimpleNamespace as NS

from app import db, repository
from app.core import auto_history, job_status
from app.subscription import tracker

db.get_connection()
S = NS(request_timeout_seconds=5, delay_seconds=0, artist_scan_concurrency=2)
_sleep = asyncio.sleep


async def no_sleep(_): await _sleep(0)
asyncio.sleep = no_sleep


def rows(job, platform=None, trigger=None):
    return repository.list_job_history(job_name=job, platform=platform, trigger_type=trigger)


def text(entry): return "\n".join(line.split(" — ", 1)[-1] for line in entry["log"])


def info(title_id, writers, tags, finished=False):
    return NS(title_id=title_id, title_name="N작품", thumbnail_url="", is_adult=False, genres_ko=[], tags=tags, is_paused=False, is_new=False,
              weekdays=[], is_finished=finished, writer_id_name_pairs=writers, origin_id_name_pairs=[], writer_names=[n for _, n in writers])


class FakeKakao:
    def __init__(self, names): self.names = names
    async def fetch_about(self, series_id):
        return {"authors": [{"name": n, "role": "글"} for n in self.names.get(series_id, [])]}


async def main():
    from app.sites.kakao import kakao_authors
    kakao_authors.split_authors = lambda about: ([a["name"] for a in (about or {}).get("authors", [])], [], [])
    kakao_authors.authors_to_register = lambda about: kakao_authors.split_authors(about)[0]
    tracker._store_origin_authors = lambda *a: None
    tracker.authors_to_register = lambda i: i.writer_id_name_pairs

    # ── 1. 이력은 플랫폼별로 나뉘고 플랫폼으로 거를 수 있다 ──
    with auto_history.collect(repository.JOB_TRIGGER_SCHEDULED):
        auto_history.note_metadata("네이버", "N작품")
        auto_history.note_metadata("카카오", "K작품")
    [naver] = rows("metadata_sync", "naver"); [kakao] = rows("metadata_sync", "kakao")
    assert naver["trigger_type"] == kakao["trigger_type"] == "scheduled" and naver["platform"] == "naver" and kakao["platform"] == "kakao"
    assert "[N작품] info.xml 갱신" in text(naver) and "K작품" not in text(naver) and naver["result"] == "yes"
    with auto_history.collect(repository.JOB_TRIGGER_MANUAL):
        pass
    assert len(rows("metadata_sync")) == 2, "갱신이 없으면 남기지 않는다"
    print("1) 플랫폼별 이력 OK")

    # ── 2. 버튼 실행도 플랫폼별 한 건씩, 구분은 수동 ──
    job_status.start("registry")
    job_status.mark_platform("registry", "naver"); job_status.log_line("registry", "1개 웹툰 처리 완료")
    job_status.mark_platform("registry", "kakao"); job_status.log_line("registry", "카카오 0개 처리 완료")
    job_status.finish("registry", success=True)
    [n] = rows("registry", "naver"); [k] = rows("registry", "kakao")
    assert n["trigger_type"] == k["trigger_type"] == "manual" and n["result"] == "yes" and k["result"] == "none", (n, k)
    repository.clear_job_history()
    print("2) 버튼 이력 분리 OK")

    # ── 3. 정기 스캔이 카카오 기존 작품의 작가도 갱신하고, 새로 켜진 작가만 남긴다 ──
    repository.upsert_new_kakao_webtoon(1, "K구독", status=repository.STATUS_ACTIVE)
    repository.upsert_new_kakao_webtoon(2, "K해제", status=repository.STATUS_UNSUBSCRIBED)
    client = FakeKakao({1: ["새작가"], 2: ["해제작가"]})
    with auto_history.collect(repository.JOB_TRIGGER_SCHEDULED):
        await tracker.refresh_kakao_authors(client, S)
    enabled = {a.author_name: a.enabled for a in repository.list_watched_authors(platform="kakao")}
    assert enabled == {"새작가": True, "해제작가": False}, enabled
    [k] = rows("registry", "kakao")
    assert "작가 새로 등록: 새작가 (K구독)" in text(k) and "해제작가" not in text(k) and k["trigger_type"] == "scheduled" and k["result"] == "yes"
    with auto_history.collect(repository.JOB_TRIGGER_SCHEDULED):
        await tracker.refresh_kakao_authors(client, S)
    assert len(rows("registry")) == 1, "바뀐 것이 없으면 남기지 않는다"
    print("3) 카카오 작가 갱신 OK")

    # ── 4. "작가 자동 등록"을 끄면 자동 갱신은 두 플랫폼 모두 켜지 않는다(동기화 버튼은 사용자가 직접 누른 것이라 예전처럼 등록한다) ──
    repository.set_setting("auto_register_author_on_subscribe", "0")
    repository.upsert_new_kakao_webtoon(3, "K구독2", status=repository.STATUS_ACTIVE)
    client.names[3] = ["꺼진설정작가"]
    await tracker.refresh_kakao_authors(client, S)
    repository.upsert_new(title_id="10", title="N작품")
    current = {"info": info("10", [("a1", "네이버작가")], ["판타지"])}
    async def fake_info(session, title_id, timeout): return current["info"]
    tracker.naver_api.fetch_title_info = fake_info
    repository.upsert_new(title_id="11", title="N작품2")
    async def others(session, semaphore, title_id, settings): return title_id, current["info"], []
    tracker._fetch_info_and_others = others
    await tracker.scan_subscriptions_for_updates(None, S)
    assert not any(a.enabled for a in repository.list_watched_authors(platform="kakao") if a.author_name == "꺼진설정작가")
    assert not any(a.enabled for a in repository.list_watched_authors() if a.author_name == "네이버작가")
    repository.set_setting("auto_register_author_on_subscribe", None)
    repository.clear_job_history()
    print("4) 자동 등록 설정 OK")

    # ── 5. 네이버 작가·태그 변화 ──
    current["info"] = info("10", [("a2", "다른작가")], ["판타지", "액션"])
    with auto_history.collect(repository.JOB_TRIGGER_SCHEDULED):
        await tracker.enrich_one(None, "10", S)
    [n] = rows("registry", "naver")
    assert "작가 새로 등록: 다른작가 (N작품)" in text(n) and "[N작품] 태그 추가: 액션" in text(n), text(n)
    print("5) 네이버 작가·태그 변화 OK")

    # ── 6. 신작 스캔의 네이버 자동 구독도 "구독/작가 등록"에 남는다 ──
    repository.clear_job_history()
    async def no_hidden(*a): return set()
    tracker.daily_plus.current_ids = no_hidden
    tracker._matches_enabled_writer = lambda other, ids: True
    async def not_finished(*a): return False
    tracker._is_other_finished = not_finished
    with auto_history.collect(repository.JOB_TRIGGER_SCHEDULED):
        added = await tracker._add_discovered_titles(None, S, [{"titleId": 20, "titleName": "N신작"}], {"a2"})
    assert added == [("20", "N신작")]
    [s] = rows("subscription", "naver")
    assert "[네이버] N신작 — 신작 스캔으로 자동 구독" in text(s) and s["trigger_type"] == "scheduled", (s["trigger_type"], text(s))
    print("6) 네이버 자동 구독 이력 OK")

    # ── 7. 플랫폼 칸이 없던 옛 기록은 로그의 [네이버]/[카카오] 표시로 알 수 있으면 분류한다 ──
    repository.clear_job_history()
    repository.add_job_history("subscription", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00", "success", ["t — [카카오] 옛작품 — 구독"], "manual")
    assert len(rows("subscription", "kakao")) == 1 and rows("subscription", "naver") == []
    print("7) 옛 기록 분류 OK")

    # ── 8. 앱을 다시 켜면 수동 실행 화면에는 네이버·카카오 로그가 함께, 한쪽이 실패했으면 실패로 돌아온다 ──
    repository.clear_job_history()
    job_status.start("metadata_sync")
    job_status.mark_platform("metadata_sync", "naver"); job_status.log_line("metadata_sync", "네이버 줄")
    job_status.mark_platform("metadata_sync", "kakao"); job_status.log_line("metadata_sync", "카카오 줄")
    job_status.finish("metadata_sync", success=False)
    job_status._statuses["metadata_sync"] = job_status._JobStatus()
    job_status.restore_last_runs()
    restored = job_status.snapshot()["metadata_sync"]
    assert restored["status"] == "error" and [l.split(" — ")[1] for l in restored["log"]] == ["네이버 줄", "카카오 줄"], restored
    print("8) 재시작 복원 OK")

    # ── 9. 두 플랫폼이 섞인 옛 버튼 기록은 분류하지 않는다 ──
    repository.clear_job_history()
    old = "2026-01-01T00:00:00+00:00"
    repository.add_job_history("registry", old, old, "success", ["t — 작가/태그 동기화 시작", "t — [N작품] 작가 등록: a", "t — [카카오] K작품 — 작가 등록: b"], "manual")
    assert rows("registry")[0]["platform"] == "" and rows("registry", "kakao") == []
    print("9) 섞인 옛 기록 OK")

    # ── 10. 자동 처리 기록은 버튼 실행 화면에 복원되지 않고, 버튼 기록을 밀어내지 않는다 ──
    repository.clear_job_history()
    job_status.start("metadata_sync"); job_status.mark_platform("metadata_sync", "naver"); job_status.log_line("metadata_sync", "버튼 실패"); job_status.finish("metadata_sync", success=False)
    for n in range(31):
        with auto_history.collect(repository.JOB_TRIGGER_MANUAL):
            auto_history.note_metadata("네이버", f"자동{n}")
    job_status._statuses["metadata_sync"] = job_status._JobStatus()
    job_status.restore_last_runs()
    restored = job_status.snapshot()["metadata_sync"]
    assert restored["status"] == "error" and "버튼 실패" in restored["log"][0], restored
    assert len(rows("metadata_sync")) == 31, "버튼 1건 + 자동 30건"
    print("10) 자동 기록 분리 OK")

    # ── 11. 카카오 로그가 길어도 네이버 로그는 잘리지 않는다 ──
    repository.clear_job_history()
    job_status.start("registry"); job_status.mark_platform("registry", "naver"); job_status.log_line("registry", "1개 웹툰 처리 완료")
    job_status.mark_platform("registry", "kakao")
    for n in range(350):
        job_status.log_line("registry", f"카카오 줄 {n}")
    job_status.finish("registry", success=True)
    assert "1개 웹툰 처리 완료" in text(rows("registry", "naver")[0]) and len(rows("registry", "kakao")[0]["log"]) == 300
    job_status._statuses["registry"] = job_status._JobStatus()
    job_status.restore_last_runs()
    assert "1개 웹툰 처리 완료" in job_status.snapshot()["registry"]["log"][0]
    print("11) 플랫폼별 로그 상한 OK")


asyncio.run(main())
print("\n전부 통과")
