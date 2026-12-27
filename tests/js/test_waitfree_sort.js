// 다운로드 예정 목록의 정렬 버튼 — "남은 시간 순", "마지막 회차 다운로드 순". 누를 때마다 오름차순 ↔ 내림차순이 바뀌고, 다른 버튼을 누르면 그 기준의 오름차순으로 시작한다.
// 처음에는 서버가 준 순서(남은 시간이 짧은 순) 그대로이고 어느 버튼도 눌려 있지 않다. 마지막 회차 시각을 모르는 작품은 방향과 관계없이 맨 아래. 새로 읽어 와도 정렬 상태는 유지된다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const it = (id, title, due, last, period = 0) => ({ title_id: id, title, next_at: due, due_at: due, waitfree_left: 1, rental_left: 0, last_at: last, period_minutes: period });
  let items = [
    it(1, "가", "2026-10-13T12:01:00+00:00", "2026-12-03T00:00:00+00:00"),
    it(2, "나", "2026-10-13T13:01:00+00:00", null),
    it(3, "다", "2026-10-13T14:01:00+00:00", "2026-12-01T00:00:00+00:00"),
    it(4, "라", "2026-10-13T15:01:00+00:00", "2026-12-05T00:00:00+00:00"),
    it(5, "마", "2026-10-13T16:01:00+00:00", null),
  ];
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/settings/waitfree-sync": { enabled: true },
    "/api/waitfree/schedule": () => ({ enabled: true, items }),
  };
  const { w, run } = makeApp(routes); await idle();
  const $ = (id) => w.document.getElementById(id);
  run("window.__p = loadWaitfreeSyncSetting();"); await w.__p; await idle();
  const titles = () => [...w.document.querySelectorAll("#waitfree-schedule-list .waitfree-title a")].map((a) => a.textContent).join("");
  const btns = () => [...$("waitfree-sort-bar").querySelectorAll("button")];
  const btn = (key) => btns().find((b) => b.dataset.sort === key);
  const press = async (key) => { btn(key).click(); await idle(); };
  const refresh = async () => { run("window.__p = refreshWaitfreeSchedule();"); await w.__p; await idle(); };

  // Scenario 1: 처음 — 버튼 두 개(남은 시간 순, 마지막 회차 다운로드 순), 눌려 있는 것 없음, 서버 순서 그대로
  ok(btns().length === 3 && btn("period").textContent.startsWith("기다무 주기 순") && btn("due").textContent.startsWith("남은 시간 순") && btn("last").textContent.startsWith("마지막 회차 다운로드 순"), "버튼 세 개: " + btns().map((b) => b.textContent));
  ok(btns().every((b) => b.getAttribute("aria-pressed") === "false" && !b.classList.contains("active")) && titles() === "가나다라마", "처음엔 서버 순서: " + titles());
  ok($("waitfree-schedule-box").contains($("waitfree-sort-bar")), "다운로드 예정 상자 안에 있다");

  // Scenario 2: 남은 시간 순 — 첫 클릭은 오름차순(짧은 것부터), 다시 누르면 내림차순, 또 누르면 오름차순. 화살표로 방향을 보여 준다
  await press("due");
  ok(titles() === "가나다라마" && btn("due").getAttribute("aria-pressed") === "true" && btn("due").textContent.includes("▲") && !btn("last").textContent.match(/[▲▼]/), "남은 시간 오름차순: " + titles() + btn("due").textContent);
  await press("due");
  ok(titles() === "마라다나가" && btn("due").textContent.includes("▼"), "남은 시간 내림차순: " + titles());
  await press("due");
  ok(titles() === "가나다라마" && btn("due").textContent.includes("▲"), "다시 오름차순");

  // Scenario 3: 마지막 회차 다운로드 순 — 다른 버튼을 누르면 그 기준의 오름차순으로 시작(이른 것부터). 시각을 모르는 작품(나, 마)은 방향과 관계없이 맨 아래, 그들끼리는 남은 시간 순
  await press("last");
  ok(titles() === "다가라나마" && btn("last").getAttribute("aria-pressed") === "true" && btn("due").getAttribute("aria-pressed") === "false" && !btn("due").textContent.match(/[▲▼]/), "마지막 회차 오름차순: " + titles());
  await press("last");
  ok(titles() === "라가다나마" && btn("last").textContent.includes("▼"), "마지막 회차 내림차순(모르는 작품은 그대로 아래): " + titles());

  // Scenario 4: 목록을 새로 읽어 와도(30초마다) 정렬 상태 유지, 새 항목도 그 기준으로 자리를 잡는다
  items = [...items, it(6, "바", "2026-10-13T17:01:00+00:00", "2026-12-04T00:00:00+00:00")];
  await refresh();
  ok(titles() === "라바가다나마" && btn("last").textContent.includes("▼"), "새로 읽어도 유지: " + titles());

  // Scenario 5: 옵션을 껐다 켜도 정렬 상태(마지막 회차 내림차순)가 그대로이고 버튼 줄은 한 벌이다
  const toggle = $("waitfree-sync-toggle");
  toggle.checked = false; toggle.dispatchEvent(new w.Event("change")); await idle();
  ok($("waitfree-schedule-box").classList.contains("hidden"), "끄면 숨김");
  toggle.checked = true; toggle.dispatchEvent(new w.Event("change")); await idle();
  ok(titles() === "라바가다나마" && btn("last").textContent.includes("▼") && $("waitfree-schedule-box").querySelectorAll("#waitfree-sort-bar").length === 1, "다시 켜도 유지: " + titles());

  // Scenario 6: 마지막 회차 시각이 같은 작품끼리는 방향과 관계없이 남은 시간이 짧은 순
  items = [it(1, "가", "2026-10-13T12:01:00+00:00", "2026-12-03T00:00:00+00:00"), it(2, "나", "2026-10-13T13:01:00+00:00", "2026-12-03T00:00:00+00:00"), it(3, "다", "2026-10-13T14:01:00+00:00", "2026-12-01T00:00:00+00:00")];
  await refresh();
  ok(titles() === "가나다", "내림차순에서 같은 시각은 남은 시간순: " + titles());
  await press("last");
  ok(titles() === "다가나", "오름차순: " + titles());

  // Scenario 6-1: 제목 옆에 기다무 주기 표시(모르면 없음), 기다무 주기 순 — 짧은 주기부터, 다시 누르면 긴 주기부터, 같은 주기는 남은 시간순, 모르면 맨 아래
  items = [
    it(1, "가", "2026-10-13T12:01:00+00:00", null, 2880), it(2, "나", "2026-10-13T13:01:00+00:00", null, 0),
    it(3, "다", "2026-10-13T14:01:00+00:00", null, 180), it(4, "라", "2026-10-13T15:01:00+00:00", null, 1440),
    it(5, "마", "2026-10-13T16:01:00+00:00", null, 180), it(6, "바", "2026-10-13T17:01:00+00:00", null, 90),
  ];
  await refresh();
  const periods = () => [...w.document.querySelectorAll("#waitfree-schedule-list li")].map((li) => li.querySelector(".waitfree-title a").textContent + ":" + ((li.querySelector(".waitfree-title .waitfree-period") || {}).textContent || "")).sort().join(",");
  const finished = () => [...w.document.querySelectorAll("#waitfree-schedule-list li")].filter((li) => li.querySelector(".waitfree-title .badge.finished")).length;
  ok(finished() === 0, "완결이 아니면 완결 표시 없음");
  ok(periods() === "가:2일 기다무,나:,다:3시간 기다무,라:1일 기다무,마:3시간 기다무,바:90분 기다무", "주기 표시: " + periods());
  items = items.map((x) => (x.title_id === 1 || x.title_id === 2 ? { ...x, is_finished: true } : x));
  await refresh();
  ok(finished() === 2, "완결 작품은 주기 옆(주기를 몰라도)에 완결 표시: " + finished());
  await press("period");
  ok(titles() === "바다마라가나" && btn("period").textContent.includes("▲") && btn("period").getAttribute("aria-pressed") === "true", "짧은 주기부터: " + titles());
  await press("period");
  ok(titles() === "가라다마바나" && btn("period").textContent.includes("▼"), "긴 주기부터: " + titles());

  // Scenario 7: CSS — 정렬 줄의 여백 규칙이 초성 줄 규칙보다 뒤에 가려지지 않는다(선택자 우선순위가 더 높거나 뒤에 있다)
  const css = require("fs").readFileSync(require("path").join(__dirname, "../../app/static/style.css"), "utf8");
  ok(/\.initial-filter-bar\.waitfree-sort-bar\s*\{[^}]*margin:\s*0 0 8px/.test(css), "정렬 줄 여백 선택자");
  ok(!/waitfree-sort-btn/.test(w.document.documentElement.outerHTML), "쓰지 않는 클래스 없음");
  done();
})();
