// 수동 실행 > 카카오 카드 — "카카오 선물 받기"/"카카오 이벤트 알림" 버튼과 각자의 진행 상황.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  let statuses = {};
  const { w, run, calls } = makeApp({
    "/api/jobs/status": () => statuses,
    "/api/jobs/kakao-gift/run": { status: "started" },
    "/api/jobs/kakao-event/run": { status: "started" },
  });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const card = $("btn-run-kakao-gift").closest(".settings-card");
  ok(card.contains($("btn-run-kakao-event")) && !card.contains($("btn-run-download")), "두 버튼은 별도의 카드에 있다");
  ok(card.querySelector(".manual-run-buttons").lastElementChild.classList.contains("help"), "버튼 줄 맨 끝에 ?");
  for (const [button, url] of [["btn-run-kakao-gift", "/api/jobs/kakao-gift/run"], ["btn-run-kakao-event", "/api/jobs/kakao-event/run"]]) {
    $(button).click(); await idle();
    ok(calls.some((c) => c.url === url && c.method === "POST"), "요청: " + url);
  }
  statuses = { kakao_gift: { status: "running", log: ["2026-12-26T01:00:00+00:00 — 선물 받는 중"] }, kakao_event: { status: "success", log: ["2026-12-26T01:00:00+00:00 — 알릴 새 이벤트가 없습니다"] } };
  run("refreshJobStatus();"); await idle();
  ok($("kakao_gift-status-badge").textContent === "실행 중" && $("kakao_gift-log").textContent.includes("선물 받는 중"), "선물 진행 상황");
  ok($("kakao_event-status-badge").textContent === "성공" && $("kakao_event-log").textContent.includes("새 이벤트"), "이벤트 진행 상황");

  // 거절(409)되면 사유를 알려 준다
  const realFetch = w.fetch;
  w.fetch = async (url, opts = {}) => String(url) === "/api/jobs/kakao-gift/run" ? { ok: false, status: 409, json: async () => ({ detail: "이미 카카오 다운로드 실행이 진행 중입니다." }) } : realFetch(url, opts);
  $("btn-run-kakao-gift").click(); await idle(); await idle();
  ok(w.__alerts.some((m) => m.includes("카카오 다운로드")), "거절 사유 안내: " + w.__alerts);
  run("window.__labels = [JOB_NAME_LABEL.kakao_gift, JOB_NAME_LABEL.kakao_event].join();");
  ok(w.__labels === "카카오 선물 받기,카카오 이벤트 알림", "실행 이력 이름: " + w.__labels);
  done();
})();
