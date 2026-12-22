// 메타 동기화 버튼(수동 실행 화면) — 이미 돌고 있어서 서버가 409로 거절하면, 다른 실행 버튼처럼 사유를 알림으로 보여 주고 상태를 다시 불러온다(#68 리뷰).
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const BUSY = "이미 메타 동기화가 진행 중입니다";
  const { w, calls } = makeApp({ "/api/jobs/status": () => ({ metadata_sync: { status: "running", log: [] } }) });
  await idle();
  const inner = w.fetch;
  w.fetch = async (url, opts = {}) => {
    if (String(url) === "/api/metadata/sync") {
      calls.push({ url: String(url), method: opts.method || "GET" });
      return { ok: false, status: 409, json: async () => ({ detail: BUSY }), text: async () => JSON.stringify({ detail: BUSY }) };
    }
    return inner(url, opts);
  };

  // Scenario 1: Given 메타 동기화가 실행 중 When 버튼을 다시 누르면 Then "이미 메타 동기화가 진행 중입니다" 알림이 뜨고 상태를 다시 불러온다
  const before = calls.filter((c) => c.url.startsWith("/api/jobs/status")).length;
  w.document.getElementById("btn-run-metadata-sync").click(); await idle();
  ok(calls.some((c) => c.url === "/api/metadata/sync" && c.method === "POST"), "동기화 요청을 보냄");
  ok(w.__alerts.includes(BUSY), "거절 사유를 알림으로 보여 줌: " + JSON.stringify(w.__alerts));
  ok(calls.filter((c) => c.url.startsWith("/api/jobs/status")).length > before, "거절돼도 실행 상태를 다시 불러옴");
  done();
})();
