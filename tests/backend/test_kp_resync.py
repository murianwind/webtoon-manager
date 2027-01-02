"""작가/태그 동기화 — 카카오: 작품 정보(글/그림/원작)의 작가를 "사용 가능"에만 채우고("선택됨"은 건드리지 않는다) 글 작가 저장, 실패 격리, 네이버와 함께 실행.
그리고 카카오 구독해제/제외됨 작품의 완결·서비스 종료 확인(40개씩 묶음으로 끝까지, 카카오 관리를 켰을 때만)."""
import asyncio
import httpx
from app import db, repository
from app.subscription import tracker
from app.core import job_status
from app.download.kakao import engine as kp
db.get_connection()
import app.main as m
from app.config import get_settings

ABOUT = {
    1: {"author_list": [{"name": "글1", "role": "writer"}, {"name": "그림1", "role": "illustrator"}, {"name": "원작1", "role": "original_author"}]},   # 원작자 있음
    2: {"author_list": [{"name": "글2", "role": "writer"}, {"name": "그림2", "role": "illustrator"}]},                                                 # 원작자 없음
    3: {"author_list": [{"name": "제외작가", "role": "writer"}]},                                                                                        # 제외됨
    4: {"author_list": [{"name": "글4", "role": "writer"}]},                                                                                            # 목록(미등록)
    6: {"author_list": [{"name": "꺼둔작가", "role": "writer"}]},
}
calls = []
async def fake_about(self, series_id):
    calls.append(series_id)
    if series_id == 5: raise RuntimeError("network")                                                                                                  # 예외도 이 작품만 건너뛴다
    return ABOUT.get(series_id)                                                                                                                       # 6은 정보 있음, 7은 None(못 받음)
kp.KakaoPageClient.fetch_about = fake_about
status_calls = []
async def fake_status(self, series_id): status_calls.append(series_id); return (200, {"on_issue": "N" if series_id == 3 else "Y"})   # 3(제외됨)은 완결
kp.KakaoPageClient.fetch_series_status = fake_status
_o = asyncio.sleep
async def _ns(x): await _o(0)
tracker.asyncio.sleep = _ns

def setup_rows():
    for sid, title, status in ((1, "원작있는작품", "active"), (2, "글만있는작품", "unsubscribed"), (3, "제외된작품", "excluded"), (4, "목록작품", "unregistered"),
                               (5, "예외작품", "active"), (6, "꺼둔작가작품", "active"), (7, "정보없는작품", "active")):
        repository.upsert_new_kakao_webtoon(sid, title, status=repository.STATUS_ACTIVE)
        with db.write_transaction() as cx: cx.execute("UPDATE kakao_webtoons SET status = ? WHERE title_id = ?", (status, sid))
def watched(): return {a.author_id: a.enabled for a in repository.list_watched_authors("kakao")}
def log_text(): return "\n".join(job_status.snapshot()["registry"]["log"])

async def main():
    setup_rows(); settings = get_settings()
    repository.set_watched_author_enabled("꺼둔작가", False, "꺼둔작가", "kakao")                                  # 사용자가 직접 꺼 둔 작가
    repository.set_watched_author_enabled("글2", True, "글2", "kakao")                                                 # 이미 "선택됨"인 작가는 그대로 남는다
    repository.set_setting("auto_register_author_on_subscribe", "1")                                                # 자동 등록이 켜져 있어도 버튼은 "선택됨"에 올리지 않는다(자동 등록은 구독할 때의 일)
    job_status.start("registry")

    # ── 1. 카카오 재동기화 ──
    client = kp.KakaoPageClient(None, {}, 10)
    count = await tracker.resync_kakao_registry(client, settings)
    w = watched()
    assert w == {"원작1": False, "글2": True, "제외작가": False, "글4": False, "꺼둔작가": False}, w               # 원작자 우선, 없으면 글 / 상태와 무관하게 "사용 가능" / 그림 작가는 없음
    assert count == 5, count                                                                                          # 작가를 확인한 작품 수(1·2·3·4·6)
    g = repository.get_kakao_webtoon
    assert g(1)["writer_names"] == ["글1"] and g(2)["writer_names"] == ["글2"] and g(3)["writer_names"] == ["제외작가"] and g(7)["writer_names"] == []     # {author}용 글 작가 저장, 정보 없으면 그대로
    assert sorted(calls) == [1, 2, 3, 4, 5, 6, 7]                                                                     # 상태와 무관하게 모두 훑는다
    t = log_text()
    assert "[카카오] 원작있는작품 — 원작자 확인: 원작1" in t and "[카카오] 글만있는작품 — 작가 확인: 글2" in t and "[카카오] 제외된작품 — 작가 확인: 제외작가" in t
    assert "[카카오] 예외작품 — 작품 정보 조회 실패" in t and "[카카오] 정보없는작품 — 작품 정보 조회 실패" in t and "[카카오] 꺼둔작가작품 — 작가 확인: 꺼둔작가" in t
    print("1) 카카오 재동기화 OK (원작자 우선, 사용 가능에만 채움, 선택됨 유지, 글 작가 저장, 실패 격리, 로그)")

    # ── 2. 다시 눌러도 같은 결과(멱등) ──
    before = watched(); await tracker.resync_kakao_registry(client, settings); assert watched() == before
    print("2) 재실행 OK (멱등)")

    # ── 3. 작가/태그 동기화 API: 카카오 관리를 켰을 때만 카카오를 함께 ──
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://test") as c:
        async def run_resync():
            calls.clear(); status_calls.clear(); job_status.finish("registry", success=True)   # 앞에서 직접 연 칸을 닫는다 — API가 실행 중으로 다시 열고 로그를 비운다(열려 있으면 409)
            assert (await c.post("/api/registry/resync")).status_code == 200
            for _ in range(200):
                await _o(0.02)
                st = job_status.snapshot()["registry"]
                if st["status"] != "running": return st
            raise AssertionError("재동기화가 안 끝남")
        with db.write_transaction() as cx: cx.execute("DELETE FROM watched_authors WHERE platform = 'kakao'")
        repository.set_setting("kakao_webtoons_enabled", "0"); st = await run_resync()
        assert calls == [] and watched() == {} and st["status"] == "success"                                            # 꺼져 있으면 카카오는 건드리지 않는다
        repository.set_setting("kakao_webtoons_enabled", "1"); st = await run_resync()
        assert st["status"] == "success" and "원작1" in watched() and "글2" in watched() and sorted(calls) == [1, 2, 3, 4, 5, 6, 7]
        text = "\n".join(st["log"]); assert "카카오 작가 동기화 시작" in text and "완료" in text, text[-300:]
        print("3) 작가/태그 동기화 API OK (카카오 관리 켰을 때만 함께, 로그/상태)")

        # ── 3b. 같은 버튼이 카카오 구독해제/제외됨 작품의 완결·서비스 종료도 확인한다(구독 중은 안 묻는다) — 켰을 때만, 진행 로그와 함께 ──
        repository.set_setting("kakao_webtoons_enabled", "0"); st = await run_resync(); assert status_calls == [], "꺼져 있으면 확인하지 않는다"
        repository.set_setting("kakao_webtoons_enabled", "1"); repository.set_setting("kakao_status_lookup", None); st = await run_resync()
        assert sorted(status_calls) == [2, 3, 4], status_calls                                                           # 구독해제(2)/제외됨(3)/목록(4)만, 구독 중(1,5,6,7)은 안 묻는다
        text = "\n".join(st["log"]); assert "완결·서비스 종료 확인 시작" in text and "상태 확인 3/3개 진행" in text and st["status"] == "success", text[-400:]
        assert bool(repository.get_kakao_webtoon(3)["is_finished"]) is True and bool(repository.get_kakao_webtoon(2)["is_finished"]) is False, "완결은 저장"
        print("3b) 카카오 완결·서비스 종료 확인 OK")

        # ── 4. 카카오 쪽이 통째로 실패해도 네이버 재동기화 결과는 남고 상태는 오류로 ──
        async def boom(client_, settings_): raise RuntimeError("카카오 전체 실패")
        orig = tracker.resync_kakao_registry; tracker.resync_kakao_registry = boom
        st = await run_resync(); tracker.resync_kakao_registry = orig
        assert st["status"] == "error" and "카카오 전체 실패" in "\n".join(st["log"])
        print("4) 카카오 전체 실패 OK (오류로 표시, 다른 처리 중단 안 함)")

        # ── 5. 카카오 상태 확인만 통째로 실패해도 앞의 재동기화 결과는 남고 상태는 오류로 ──
        async def boom_status(settings_, **kwargs): raise RuntimeError("상태 확인 전체 실패")
        orig = tracker.refresh_inactive_kakao_status; tracker.refresh_inactive_kakao_status = boom_status
        st = await run_resync(); tracker.refresh_inactive_kakao_status = orig
        assert st["status"] == "error" and "상태 확인 전체 실패" in "\n".join(st["log"]) and "원작1" in watched(), "\n".join(st["log"])[-300:]
        print("5) 상태 확인 전체 실패 OK")
asyncio.run(main())
print("\n전부 통과")
