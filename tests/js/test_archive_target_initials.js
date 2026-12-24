// 아카이빙 대상 목록의 초성 버튼 — 전체 / ㄱ~ㅎ / 기타. 대상이 있는 초성만 보이고, 누르면 그 초성의 대상만 이름순으로, 전체는 서버 순서(최근 등록순) 그대로.
// 쌍자음은 짝 자음에 들어가고(ㄲ→ㄱ), 한글이 아닌 이름은 기타. 폴더 대상도 웹툰과 같이 이름으로 분류한다(한글 이름이면 그 초성, 영문·숫자면 기타). 선택(체크)은 필터를 바꿔도 유지, 고른 초성이 비면 전체로 돌아간다.
const { makeApp, idle, ok, done } = require("./harness");
(async () => {
  const t = (id, name, extra = {}) => ({ title_id: id, title_name: name, enabled: true, platform: "naver", source_type: "webtoon", dest_base_path: "보관", dest_type: "local", filename_template_preset_id: null, display_name: null, ...extra });
  let targets = [t("1", "다람쥐"), t("2", "가오리"), t("3", "까치", { platform: "kakao" }), t("4", "나비"), t("5", "Zoo"), t("6", "12폴더", { source_type: "folder", source_path: "/원본", source_dest_type: "local" }), t("9", "나루토", { source_type: "folder", source_path: "/원본2", source_dest_type: "local" }), t("7", "ㅋㅋ만화"), t("8", "쌍둥이")];
  const routes = {
    "/api/settings/kakao-webtoons-enabled": { enabled: true }, "/api/settings/webtoon-server": { webtoon_server_url: "" },
    "/api/archive/targets": () => targets, "/api/archive/presets": [], "/api/archive/settings": { local_available: true, rclone_available: false, conflict_policy: "skip" },
    "/api/webtoons": [], "/api/kakao-webtoons": [], "/api/jobs/status": () => ({}),
  };
  const { w, run } = makeApp(routes); await idle();
  const $ = (id) => w.document.getElementById(id);
  const load = async () => { run("window.__p = loadArchiveTargetList();"); await w.__p; await idle(); };
  const buttons = () => [...$("archive-target-initial-bar").querySelectorAll("button")];
  const labels = () => buttons().map((b) => b.textContent);
  const press = async (label) => { buttons().find((b) => b.textContent === label).click(); await idle(); };
  const names = () => [...$("archive-target-list").querySelectorAll(".job-history-name")].map((n) => n.textContent);
  const active = () => buttons().filter((b) => b.classList.contains("active")).map((b) => b.textContent);
  await load();

  // Scenario 1: 분류 규칙 — 초성(쌍자음은 짝 자음), 낱자 자음 시작, 한글이 아니면 기타
  const g = (s) => w.nameInitialGroup(s);
  ok(g("가오리") === "ㄱ" && g("까치") === "ㄱ" && g("딸기") === "ㄷ" && g("쌍둥이") === "ㅅ" && g("짱구") === "ㅈ" && g("빵") === "ㅂ" && g("힘") === "ㅎ" && g("흙") === "ㅎ", "음절의 초성");
  ok(g("ㅋㅋ만화") === "ㅋ" && g("ㄲ") === "ㄱ", "낱자 자음으로 시작");
  ok(g("나루토".normalize("NFD")) === "ㄴ" && g("까치".normalize("NFD")) === "ㄱ" && g(" 나비") === "ㄴ", "분해형(NFD) 한글·앞 공백도 같은 초성");
  ok(g("Zoo") === "기타" && g("12폴더") === "기타" && g("[19세] 작품") === "기타" && g("") === "기타" && g(null) === "기타", "한글이 아니면 기타");

  // Scenario 2: 대상이 있는 초성만 보인다 — 순서는 전체, ㄱ~ㅎ, 기타. 처음에는 전체가 눌려 있고 목록은 서버 순서 그대로
  ok(JSON.stringify(labels()) === JSON.stringify(["전체", "ㄱ", "ㄴ", "ㄷ", "ㅅ", "ㅋ", "기타"]), "버튼: " + JSON.stringify(labels()));
  ok(JSON.stringify(active()) === JSON.stringify(["전체"]) && buttons()[0].getAttribute("aria-pressed") === "true" && buttons()[1].getAttribute("aria-pressed") === "false", "전체가 눌린 상태");
  ok(JSON.stringify(names()) === JSON.stringify(["다람쥐", "가오리", "[카카오] 까치", "나비", "Zoo", "12폴더", "나루토", "ㅋㅋ만화", "쌍둥이"]), "전체는 서버 순서: " + JSON.stringify(names()));

  // Scenario 3: ㄱ — 가오리와 까치(카카오 표시와 상관없이 작품 이름 기준)만, 이름순
  await press("ㄱ");
  ok(JSON.stringify(names()) === JSON.stringify(["가오리", "[카카오] 까치"]) && JSON.stringify(active()) === JSON.stringify(["ㄱ"]), "ㄱ: " + JSON.stringify(names()));

  // Scenario 3-1: 한글 이름의 폴더 대상(나루토)은 웹툰과 같이 ㄴ — 이름이 같은 초성이면 이름순(나루토, 나비)
  await press("ㄴ");
  ok(JSON.stringify(names()) === JSON.stringify(["나루토", "나비"]), "ㄴ: " + JSON.stringify(names()));

  // Scenario 4: 기타 — 영문·숫자 시작과 폴더 대상, 이름순(숫자는 크기순이라 12폴더가 Zoo보다 앞)
  await press("기타");
  ok(JSON.stringify(names()) === JSON.stringify(["12폴더", "Zoo"]), "기타: " + JSON.stringify(names()));

  // Scenario 5: 체크는 필터를 바꿔도 유지된다
  await press("ㄱ");
  $("archive-target-list").querySelector("input[type=checkbox]").click(); await idle();
  ok($("archive-target-bulk-count").textContent === "1개 선택됨", "선택 1개");
  await press("전체");
  ok($("archive-target-bulk-count").textContent === "1개 선택됨" && [...$("archive-target-list").querySelectorAll("input:checked")].length === 1, "전체로 돌아가도 선택 유지");
  ok(JSON.stringify(names()) === JSON.stringify(["다람쥐", "가오리", "[카카오] 까치", "나비", "Zoo", "12폴더", "나루토", "ㅋㅋ만화", "쌍둥이"]), "전체는 다시 서버 순서");

  // Scenario 6: 고른 초성의 대상이 모두 사라지면(삭제 등) 버튼이 없어지고 전체로 돌아간다
  await press("ㅋ");
  ok(JSON.stringify(names()) === JSON.stringify(["ㅋㅋ만화"]), "ㅋ");
  targets = targets.filter((x) => x.title_id !== "7");
  await load();
  ok(!labels().includes("ㅋ") && JSON.stringify(active()) === JSON.stringify(["전체"]) && names().length === 8, "ㅋ가 비면 전체로: " + JSON.stringify(labels()) + JSON.stringify(active()));

  // Scenario 7: 대상이 하나도 없으면 버튼 줄이 비어 있다(숨김)
  targets = [];
  await load();
  ok(buttons().length === 0 && $("archive-target-initial-bar").classList.contains("hidden"), "대상 없음 → 버튼 없음");
  done();
})();
