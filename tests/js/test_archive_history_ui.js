// 아카이빙 이력 화면(92-archive-targets.js) — 성공/실패 배지, 실패 줄의 사유 표시(HTML 이스케이프), 성공/실패 필터가 서버 요청에 실리는지.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const item = (id, name, extra = {}) => ({ id, title_id: "t", title_name: "작품", file_name: name, archived_at: "2026-12-02T01:02:03+00:00", trigger_type: "periodic", status: "success", error_msg: "", ...extra });
  let data = { items: [item(1, "0001.zip"), item(2, "0002.zip", { status: "failed", error_msg: "올라간 파일의 크기가 원본과 다릅니다(원격 1, 원본 2바이트)" }), item(3, "<b>3</b>.zip", { status: "failed", error_msg: "<i>x</i>" })], total: 3, page: 1, page_size: 30 };
  const routes = {
    "/api/archive/history": () => data,
    "/api/archive/history/retention-days": () => ({ retention_days: 0 }),
  };
  const { w, run, calls } = makeApp(routes, { timeScale: 5 });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const list = () => [...$("archive-history-list").querySelectorAll(".job-history-entry")];
  const historyCalls = () => calls.filter((c) => c.url.startsWith("/api/archive/history?")).map((c) => new URL(c.url, "http://x").searchParams);
  const load = async (page = 1) => { run(`window.__p = loadArchiveHistory(${page});`); await w.__p; await idle(); };

  // Scenario 1: 줄마다 성공/실패 배지(다운로드 이력과 같은 클래스), 실패 줄에는 사유가 보인다. 파일 이름과 사유의 HTML은 글자로만 보인다
  await load();
  const badges = list().map((e) => [...e.querySelectorAll(".badge")].map((b) => b.textContent));
  ok(JSON.stringify(badges[0]) === JSON.stringify(["성공", "주기적"]) && JSON.stringify(badges[1]) === JSON.stringify(["실패", "주기적"]), "배지: " + JSON.stringify(badges));
  ok(list()[0].querySelector(".badge").classList.contains("job-success") && list()[1].querySelector(".badge").classList.contains("job-failed"), "성공/실패 배지 모양");
  ok(!list()[0].querySelector(".archive-history-error"), "성공 줄에는 사유 없음");
  ok(list()[1].querySelector(".archive-history-error").textContent.includes("원격 1, 원본 2바이트"), "실패 줄에는 사유가 보인다");
  ok(list()[2].querySelector(".job-history-time").textContent.includes("<b>3</b>.zip") && !list()[2].querySelector(".job-history-time b") && list()[2].querySelector(".archive-history-error").textContent === "<i>x</i>" && !list()[2].querySelector(".archive-history-error i"), "HTML은 글자로만");

  // Scenario 2: 성공/실패 필터 — 고르면 1쪽부터 status를 실어 요청하고, 전체면 실리지 않는다. 쪽 넘기기에서도 필터가 유지된다
  ok($("archive-history-status") && [...$("archive-history-status").options].map((o) => o.textContent).join() === "전체,성공,실패", "필터 선택지");
  calls.length = 0; $("archive-history-status").value = "failed"; $("archive-history-status").dispatchEvent(new w.Event("change")); await idle();
  ok(historyCalls().length === 1 && historyCalls()[0].get("status") === "failed" && historyCalls()[0].get("page") === "1", "실패만 요청");
  data = { ...data, total: 45 };
  calls.length = 0; await load(2); ok(historyCalls()[0].get("status") === "failed" && historyCalls()[0].get("page") === "2", "쪽을 넘겨도 필터 유지");
  $("archive-history-status").value = ""; calls.length = 0; await load(1); ok(!historyCalls()[0].has("status"), "전체면 status 없음");

  // Scenario 3: 구독해제한 웹툰을 모두 읽어서 옮긴 줄은 "구독해제 완독"으로 보이고(완결자동과 구분), 모르는 구분은 값 그대로 보인다
  data = { items: [item(4, "0004.zip", { trigger_type: "unsubscribed_all_read" }), item(5, "0005.zip", { trigger_type: "finish_unsubscribe" }), item(6, "0006.zip", { trigger_type: "새구분" }), item(7, "0007.zip", { trigger_type: "unsubscribed_finished" })], total: 4, page: 1, page_size: 30 };
  await load(1);
  const triggers = list().map((e) => e.querySelectorAll(".badge")[1].textContent);
  ok(JSON.stringify(triggers) === JSON.stringify(["구독해제 완독", "완결자동", "새구분", "구독해제 완결"]), "구분 배지: " + JSON.stringify(triggers));
  done();
})();
