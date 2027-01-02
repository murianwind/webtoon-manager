// 구독해제/제외됨 탭의 "구독": 구독 API를 부르고 그 탭에서 카드를 지우며, 남은 카드가 없으면 빈 안내를 보인다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const { w, run, calls } = makeApp({});
  await idle();
  const list = w.document.getElementById("unsubscribed-list"), empty = w.document.getElementById("unsubscribed-empty");
  list.innerHTML = '<div class="webtoon-card" data-title-id="1"></div><div class="webtoon-card" data-title-id="2"></div>';
  run('subscriptionCache.unsubscribed = [{ title_id: "1" }, { title_id: "2" }];');
  const subscribe = async (id) => { calls.length = 0; run(`window.__p = subscriptionAction("${id}", "subscribe", "unsubscribed");`); await w.__p; await idle(); };
  await subscribe("1");
  ok(calls.some((c) => c.method === "POST" && c.url === "/api/webtoons/1/subscribe"), "구독 API 호출");
  ok(list.querySelectorAll(".webtoon-card").length === 1 && empty.classList.contains("hidden"), "카드 하나만 제거");
  run("window.__ids = subscriptionCache.unsubscribed.map((x) => x.title_id).join();"); ok(w.__ids === "2", "캐시에서도 제거: " + w.__ids);
  await subscribe("2");
  ok(list.children.length === 0 && !empty.classList.contains("hidden"), "마지막 카드를 지우면 빈 안내");
  done();
})();
