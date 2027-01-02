// 실행 이력의 "처리 내용" 드롭다운 — 고르면 서버에 싣고, "있음"이면 무엇을 처리했는지 누르지 않아도 보인다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const T = "2026-12-10T01:00:00+00:00";
  const highlights = [`${T} — ▸ [구독중] <b>작품A</b> · 3다무`, `${T} — 이벤트 알림 발송 완료 (1건)`];
  const jobs = [{ id: 1, job_name: "kakao_event", trigger_type: "scheduled", status: "success", started_at: T, finished_at: T, log: highlights, result: "yes", highlights }];
  const { w, run, calls } = makeApp({ "/api/jobs/history": () => jobs, "/api/settings/kakao-webtoons-enabled": { enabled: false }, "/api/settings/webtoon-server": { webtoon_server_url: "" } });
  await idle();
  const $ = (id) => w.document.getElementById(id);
  const last = () => new URL(calls.filter((c) => c.url.startsWith("/api/jobs/history")).pop().url, "http://x").searchParams;
  const pick = async (value) => { $("job-history-result-filter").value = value; $("job-history-result-filter").dispatchEvent(new w.Event("change")); await idle(); };
  const preview = () => [...$("job-history-list").querySelectorAll(".job-history-matches .log-line")].map((el) => el.textContent.trim());
  run("loadJobHistory();"); await idle();
  ok($("job-history-result-filter") && [...$("job-history-result-filter").options].map((o) => o.textContent).join() === "전체,있음,없음", "선택지");
  ok(!last().has("result") && preview().length === 0, "전체: 지금과 같다");
  await pick("yes");
  ok(last().get("result") === "yes", "있음 전달");
  ok(preview().length === 2 && preview()[0].includes("<b>작품A</b>") && !$("job-history-list").querySelector(".job-history-matches b"), "처리 내용이 바로 보인다(글자로만): " + JSON.stringify(preview()));
  await pick("none");
  ok(last().get("result") === "none" && preview().length === 0, "없음: 미리보기 없음");
  done();
})();
