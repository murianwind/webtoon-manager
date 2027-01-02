"""구독해제·목록으로·완전 삭제(네이버·카카오)의 응답, 거절 조건, 문구를 고정한다."""
import asyncio

import httpx

from app import db, repository
db.get_connection()
import app.main as m

AC, UN, EX, UR = repository.STATUS_ACTIVE, repository.STATUS_UNSUBSCRIBED, repository.STATUS_EXCLUDED, repository.STATUS_UNREGISTERED


async def main():
    def naver(tid, status, ever=True):
        repository.upsert_new(tid, f"네{tid}", mark_ever_subscribed=ever)
        with db.write_transaction() as cx:
            cx.execute("UPDATE webtoons SET status = ?, ever_subscribed = ? WHERE title_id = ?", (status, int(ever), tid))

    def kakao(sid, status, ever=True):
        repository.upsert_new_kakao_webtoon(sid, f"카{sid}", status=status)
        with db.write_transaction() as cx:
            cx.execute("UPDATE kakao_webtoons SET ever_subscribed = ? WHERE title_id = ?", (int(ever), sid))

    cases = (
        ("/api/webtoons", naver, lambda i: repository.get(str(i)), lambda r: r.status, "해당 titleId를 목록에서 찾을 수 없습니다.", "구독한 적 없는 작품은 완전 삭제를 사용하세요."),
        ("/api/kakao-webtoons", kakao, lambda i: repository.get_kakao_webtoon(int(i)), lambda r: r["status"], "등록되지 않은 카카오웹툰입니다.", "구독 이력이 없는 작품은 완전 삭제를 사용하세요."),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=m.app), base_url="http://t") as c:
        for base, add, get, status_of, missing, never in cases:
            ident = (lambda n: str(n)) if add is naver else (lambda n: n)
            for url, method in ((f"{base}/999/unsubscribe", "post"), (f"{base}/999/unregister", "post"), (f"{base}/999", "delete")):
                r = await getattr(c, method)(url)
                assert r.status_code == 404 and r.json()["detail"] == missing, (url, r.text)
            add(ident(1), AC); add(ident(2), UN, ever=False); add(ident(3), AC)
            r = await c.post(f"{base}/1/unsubscribe"); assert r.status_code == 200 and r.json()["status"] == UN, r.text
            r = await c.post(f"{base}/1/unregister"); assert r.status_code == 200 and r.json()["status"] == UR and status_of(get(1)) == UR, r.text
            r = await c.post(f"{base}/2/unregister"); assert r.status_code == 400 and r.json()["detail"] == never, r.text
            assert status_of(get(2)) == UN
            r = await c.delete(f"{base}/3"); assert r.status_code == 400 and r.json()["detail"] == "구독 중인 웹툰은 완전 삭제할 수 없습니다.", r.text
            assert get(3) is not None
            r = await c.delete(f"{base}/2"); assert r.status_code == 200 and r.json() == {"status": "deleted"} and get(2) is None, r.text
            add(ident(4), EX); r = await c.delete(f"{base}/4"); assert r.status_code == 200 and r.json() == {"status": "deleted"} and get(4) is None, r.text
            print(f"{base} OK")


asyncio.run(main())
