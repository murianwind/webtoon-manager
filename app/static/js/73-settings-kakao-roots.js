// 설정: 카카오페이지 로그인 쿠키, 다운로드 폴더(네이버/카카오 따로), 기타 설정
// (index.html에서 파일 이름 순서대로 로드된다 — 클래식 스크립트라 최상위 선언은 전역으로 공유된다)
// ── 카카오페이지 로그인 쿠키 (설정) ─────────────────────────────

function renderKakaoPageCookieStatus(st) {
  const el = document.getElementById("kp-cookie-status");
  if (!st.saved) {
    el.textContent = "저장된 쿠키가 없습니다.";
    return;
  }
  const parts = ["쿠키 저장됨"];
  if (st.missing && st.missing.length) parts.push(`필수 쿠키 누락: ${st.missing.join(", ")}`);
  if (st.days_left !== null && st.days_left !== undefined) {
    parts.push(st.days_left < 0 ? "만료됨(다시 export해서 붙여넣어 주세요)" : `만료까지 약 ${st.days_left}일`);
  }
  el.textContent = parts.join(" · ");
}

async function loadKakaoPageCookieStatus() {
  try {
    renderKakaoPageCookieStatus(await apiCall("/api/settings/kakao-page-login"));
  } catch (e) {
    document.getElementById("kp-cookie-status").textContent = e.message;
  }
}

// ── 대여권 자동 사용 설정(기본 꺼짐) ────────────────────────────

async function loadKakaoGiftClaimSetting() {
  try {
    const data = await apiCall("/api/settings/kakao-gift-claim");
    document.getElementById("kakao-gift-claim-toggle").checked = data.enabled;
  } catch (e) {
    document.getElementById("kakao-gift-claim-save-result").textContent = e.message;
  }
}

document.getElementById("kakao-gift-claim-toggle").addEventListener("change", async (e) => {
  try {
    await apiCall("/api/settings/kakao-gift-claim", { method: "POST", body: JSON.stringify({ enabled: e.target.checked }) });
  } catch (err) {
    alert(err.message);
    e.target.checked = !e.target.checked; // 저장 실패하면 화면도 원래대로
  }
});

async function loadKakaoEventAlertSetting() {
  try {
    const data = await apiCall("/api/settings/kakao-event-alert");
    document.getElementById("kakao-event-alert-toggle").checked = data.enabled;
  } catch (e) {
    document.getElementById("kakao-event-alert-save-result").textContent = e.message;
  }
}

document.getElementById("kakao-event-alert-toggle").addEventListener("change", (e) =>
  saveToggle(e.target, "/api/settings/kakao-event-alert", "kakao-event-alert-save-result"));

async function loadKakaoRentalAutoSetting() {
  try {
    const data = await apiCall("/api/settings/kakao-rental-ticket-auto-use");
    document.getElementById("kakao-rental-auto-toggle").checked = data.enabled;
  } catch (e) {
    // 조용히 무시
  }
}

document.getElementById("kakao-rental-auto-toggle").addEventListener("change", async (e) => {
  // 대여권 사용은 되돌릴 수 없어서 켤 때만 확인한다
  if (e.target.checked && !confirm("자동 다운로드가 보유한 대여권을 사용합니다. 사용한 대여권은 되돌릴 수 없습니다. 켤까요?")) {
    e.target.checked = false;
    return;
  }
  await saveToggle(e.target, "/api/settings/kakao-rental-ticket-auto-use", "kakao-rental-auto-save-result");
});

// ── 기다무 충전 시각에 맞춰 자동 다운로드(옵션, 기본 꺼짐) + 다운로드 예정 목록 ───────────

// 남은 시간 표기: 곧 시작 / 1분 안에 / N분 후 / N시간 M분 후 / N일 M시간 후
function waitfreeRemainingText(seconds) {
  if (seconds <= 0) return "곧 시작";
  if (seconds < 60) return "1분 안에";
  const minutes = Math.floor(seconds / 60); // 내림 — 90초는 "1분 후"(남은 시간을 부풀려 보여 주지 않는다)
  if (minutes < 60) return `${minutes}분 후`;
  const hours = Math.floor(minutes / 60);
  const restMinutes = minutes % 60;
  if (hours < 24) return restMinutes ? `${hours}시간 ${restMinutes}분 후` : `${hours}시간 후`;
  const days = Math.floor(hours / 24);
  const restHours = hours % 24;
  return restHours ? `${days}일 ${restHours}시간 후` : `${days}일 후`;
}

// "10월 13일 21:01" — 한국시간
function formatKstShort(iso) {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hour12: false })
      .formatToParts(new Date(iso)).map((p) => [p.type, p.value])
  );
  const hour = parts.hour === "24" ? "00" : parts.hour;
  return `${parts.month}월 ${parts.day}일 ${hour}:${parts.minute}`;
}

// "2026년 12월 5일 21:01" — 한국시간, 연도 포함
function formatKstFull(iso) {
  return `${new Date(new Date(iso).getTime() + 9 * 3600 * 1000).getUTCFullYear()}년 ${formatKstShort(iso)}`;
}

// 다운로드 예정 한 줄 뒤에 붙이는 남은 회차 설명 — 0이거나 모르는 항목은 뺀다
function waitfreeExtraText(item) {
  const parts = [];
  if (item.waitfree_left > 0) parts.push(`남은 기다무 회차 ${item.waitfree_left}회`);
  if (item.rental_left > 0) parts.push(`대여권 회차 ${item.rental_left}회`);
  if (item.last_at) parts.push(`마지막 회차 다운로드 ${formatKstFull(item.last_at)}`);
  return parts.join(" · ");
}

// 정렬 상태 — key: "" (서버 순서 = 남은 시간이 짧은 순) | "due" | "last" | "period", direction: 1 오름차순 | -1 내림차순
const WAITFREE_SORT_LABELS = { due: "남은 시간 순", last: "마지막 회차 다운로드 순", period: "기다무 주기 순" };
let waitfreeSortKey = "";
let waitfreeSortDirection = 1;
let waitfreeItems = [];

function waitfreeTime(iso) {
  return iso ? new Date(iso).getTime() : null;
}

// 고른 기준으로 정렬한 새 배열. 그 기준의 값을 모르는 작품은 방향과 관계없이 맨 아래(그들끼리는 남은 시간 순). 값이 같으면 남은 시간 순.
function sortedWaitfreeItems(items, key, direction) {
  const byDue = (a, b) => waitfreeTime(a.due_at) - waitfreeTime(b.due_at);
  if (!key) return [...items];
  if (key === "due") return [...items].sort((a, b) => direction * byDue(a, b));
  const valueOf = key === "last" ? (x) => waitfreeTime(x.last_at) : (x) => x.period_minutes || null;
  const known = items.filter((x) => valueOf(x) !== null).sort((a, b) => direction * (valueOf(a) - valueOf(b)) || byDue(a, b));
  const unknown = items.filter((x) => valueOf(x) === null).sort(byDue);
  return [...known, ...unknown];
}

function renderWaitfreeSortBar() {
  for (const btn of document.querySelectorAll("#waitfree-sort-bar button")) {
    const active = btn.dataset.sort === waitfreeSortKey;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-pressed", active ? "true" : "false");
    btn.textContent = WAITFREE_SORT_LABELS[btn.dataset.sort] + (active ? (waitfreeSortDirection === 1 ? " ▲" : " ▼") : "");
  }
}

function renderWaitfreeSchedule() {
  const list = document.getElementById("waitfree-schedule-list");
  list.innerHTML = "";
  for (const item of sortedWaitfreeItems(waitfreeItems, waitfreeSortKey, waitfreeSortDirection)) {
    const li = document.createElement("li");
    const seconds = Math.round((new Date(item.due_at).getTime() - Date.now()) / 1000);
    const period = item.period_minutes ? `${formatWaitfreePeriod(item.period_minutes)} 기다무` : ""; // 주기를 모르면 표시하지 않는다
    li.innerHTML = `<span class="waitfree-time">${escapeHtml(formatKstShort(item.due_at))}</span><span class="waitfree-title"><a href="${escapeHtml(kakaoContentUrl(item.title_id))}" target="_blank" rel="noopener">${escapeHtml(item.title)}</a>${period ? ` <span class="waitfree-period">${escapeHtml(period)}</span>` : ""}${item.is_finished ? ' <span class="badge finished">완결</span>' : ""}</span><span class="waitfree-left">${escapeHtml(waitfreeRemainingText(seconds))}</span>${waitfreeExtraText(item) ? `<span class="waitfree-extra">${escapeHtml(waitfreeExtraText(item))}</span>` : ""}`;
    list.appendChild(li);
  }
  document.getElementById("waitfree-schedule-empty").classList.toggle("hidden", waitfreeItems.length > 0);
  renderWaitfreeSortBar();
}

// 같은 버튼을 다시 누르면 방향이 바뀌고, 다른 버튼을 누르면 그 기준의 오름차순으로 시작한다
for (const btn of document.querySelectorAll("#waitfree-sort-bar button")) {
  btn.addEventListener("click", () => {
    waitfreeSortDirection = btn.dataset.sort === waitfreeSortKey ? -waitfreeSortDirection : 1;
    waitfreeSortKey = btn.dataset.sort;
    renderWaitfreeSchedule();
  });
}

async function refreshWaitfreeSchedule() {
  if (!document.getElementById("waitfree-sync-toggle").checked) return; // 꺼져 있으면 서버에 요청하지 않는다
  try {
    const data = await apiCall("/api/waitfree/schedule");
    waitfreeItems = data.items;
    renderWaitfreeSchedule();
  } catch (e) {
    // 조용히 무시 — 다음 갱신 때 다시 읽는다
  }
}

async function loadWaitfreeSyncSetting() {
  try {
    const data = await apiCall("/api/settings/waitfree-sync");
    document.getElementById("waitfree-sync-toggle").checked = data.enabled;
    document.getElementById("waitfree-schedule-box").classList.toggle("hidden", !data.enabled);
    await refreshWaitfreeSchedule();
  } catch (e) {
    // 조용히 무시
  }
}

document.getElementById("waitfree-sync-toggle").addEventListener("change", async (ev) => {
  const toggle = ev.target;
  const resultEl = document.getElementById("waitfree-sync-save-result");
  resultEl.textContent = "";
  try {
    await apiCall("/api/settings/waitfree-sync", { method: "POST", body: JSON.stringify({ enabled: toggle.checked }) });
    resultEl.textContent = "저장했습니다.";
    document.getElementById("waitfree-schedule-box").classList.toggle("hidden", !toggle.checked);
    await refreshWaitfreeSchedule();
  } catch (e) {
    toggle.checked = !toggle.checked; // 저장하지 못했으니 원래 상태로 되돌린다
    resultEl.textContent = e.message;
  }
});

// 설정 화면을 보고 있는 동안 남은 시간을 30초마다 새로 읽는다(옵션이 꺼져 있으면 아무것도 하지 않는다)
setInterval(() => {
  const page = document.getElementById("page-settings");
  if (page && !page.classList.contains("hidden")) refreshWaitfreeSchedule();
}, 30000);

document.getElementById("btn-kp-cookie-save").addEventListener("click", async () => {
  const box = document.getElementById("kp-cookie-json");
  const statusEl = document.getElementById("kp-cookie-status");
  try {
    const st = await apiCall("/api/settings/kakao-page-login", { method: "POST", body: JSON.stringify({ cookies_json: box.value }) });
    box.value = ""; // 저장했으면 화면에 쿠키가 남아 있지 않게 비운다
    renderKakaoPageCookieStatus(st);
  } catch (e) {
    statusEl.textContent = e.message;
  }
});

document.getElementById("btn-kp-cookie-check").addEventListener("click", async () => {
  const btn = document.getElementById("btn-kp-cookie-check");
  const statusEl = document.getElementById("kp-cookie-status");
  btn.disabled = true;
  statusEl.textContent = "확인 중...";
  try {
    const r = await apiCall("/api/settings/kakao-page-login/check", { method: "POST" });
    renderKakaoPageCookieStatus(r);
    statusEl.textContent = `${r.message} (${statusEl.textContent})`;
  } catch (e) {
    statusEl.textContent = e.message;
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("btn-kp-cookie-delete").addEventListener("click", async () => {
  if (!confirm("저장된 카카오페이지 로그인 쿠키를 삭제할까요? 삭제하면 카카오페이지 다운로드를 할 수 없습니다.")) return;
  try {
    renderKakaoPageCookieStatus(await apiCall("/api/settings/kakao-page-login", { method: "DELETE" }));
  } catch (e) {
    document.getElementById("kp-cookie-status").textContent = e.message;
  }
});

// ── 설정: 다운로드 폴더(네이버/카카오페이지 따로) ─────────────────

function syncDownloadRootsVisibility() {
  document.getElementById("kakao-download-root-group").classList.toggle("hidden", !kakaoWebtoonsEnabled);
}

// 다운로드 폴더는 직접 입력하지 않고, 컨테이너에 마운트된 다운로드 폴더(base) 안에서 고르거나 새로 만든다.
// 폴더 목록/새 폴더 만들기는 아카이빙의 폴더 찾아보기와 같은 API(local_root=download_base)를 쓴다.
let downloadRootsInfo = null;
const downloadRootDraft = { naver: "", kakao: "" }; // 저장 전에 고른 절대 경로("" = 기본)
const downloadRootBrowse = { naver: { open: false, path: "" }, kakao: { open: false, path: "" } };

function downloadHostPath(absPath) {
  const info = downloadRootsInfo;
  if (!info || !info.host_path || !absPath) return "";
  const base = info.base.replace(/\/+$/, "");
  if (absPath !== base && !absPath.startsWith(base + "/")) return "";
  const rest = absPath.slice(base.length).replace(/^\/+/, "");
  if (!rest) return info.host_path;
  const sep = info.host_path.includes("\\") ? "\\" : "/";
  return info.host_path.replace(/[\\/]+$/, "") + sep + rest.split("/").join(sep);
}

function downloadRootLabel(kind) {
  const info = downloadRootsInfo;
  const draft = downloadRootDraft[kind];
  if (draft) return draft;
  return kind === "kakao" ? "네이버와 같은 폴더" : `기본 폴더 (${info.base})`;
}

async function renderDownloadRootPicker(kind) {
  const box = document.getElementById(`${kind}-download-root-picker`);
  const info = downloadRootsInfo;
  const browse = downloadRootBrowse[kind];
  box.innerHTML = "";

  const current = document.createElement("div");
  current.className = "drp-current";
  const shownAbs = downloadRootDraft[kind] || (kind === "kakao" ? downloadRootDraft.naver || info.base : info.base);
  const host = downloadHostPath(shownAbs);
  const pathEl = document.createElement("span");
  pathEl.className = "drp-path";
  // 호스트 경로를 알면 그것을 앞에(사용자가 아는 실제 폴더), 컨테이너 안 경로는 괄호로 덧붙인다
  pathEl.textContent = host ? host : downloadRootLabel(kind);
  current.appendChild(pathEl);
  if (host) {
    const containerEl = document.createElement("span");
    containerEl.className = "drp-host";
    containerEl.textContent = downloadRootDraft[kind] ? `(컨테이너: ${downloadRootDraft[kind]})` : `(컨테이너: ${shownAbs}${kind === "kakao" ? ", 네이버와 같은 폴더" : ", 기본 폴더"})`;
    current.appendChild(containerEl);
  }
  current.appendChild(makeButton(browse.open ? "닫기" : "폴더 선택", () => {
    browse.open = !browse.open;
    renderDownloadRootPicker(kind);
  }));
  if (downloadRootDraft[kind]) {
    current.appendChild(makeButton(kind === "kakao" ? "네이버와 같게" : "기본으로", () => {
      downloadRootDraft[kind] = "";
      renderDownloadRootPicker(kind);
    }));
  }
  box.appendChild(current);
  if (!browse.open) return;

  const panel = document.createElement("div");
  panel.className = "drp-browser";
  const crumbs = document.createElement("div");
  crumbs.className = "drp-crumbs";
  const segments = browse.path ? browse.path.split("/") : [];
  crumbs.appendChild(makeButton(info.host_path || info.base, () => { browse.path = ""; renderDownloadRootPicker(kind); }));
  segments.forEach((name, index) => {
    crumbs.appendChild(document.createTextNode(" / "));
    const target = segments.slice(0, index + 1).join("/");
    crumbs.appendChild(makeButton(name, () => { browse.path = target; renderDownloadRootPicker(kind); }));
  });
  panel.appendChild(crumbs);

  const list = document.createElement("div");
  list.className = "drp-list";
  list.innerHTML = '<span class="hint-inline">불러오는 중...</span>';
  panel.appendChild(list);

  const actions = document.createElement("div");
  actions.className = "drp-actions";
  const absHere = browse.path ? `${info.base}/${browse.path}` : info.base;
  actions.appendChild(makeButton("이 폴더 선택", () => {
    downloadRootDraft[kind] = absHere;
    browse.open = false;
    renderDownloadRootPicker(kind);
  }));
  actions.appendChild(makeButton("새 폴더 만들기", async () => {
    const name = (prompt("새 폴더 이름") || "").trim();
    if (!name) return;
    if (/[\\/]/.test(name)) { alert("폴더 이름에는 / 나 \\ 를 쓸 수 없습니다."); return; }
    try {
      await apiCall("/api/archive/folders", { method: "POST", body: JSON.stringify({ path: browse.path ? `${browse.path}/${name}` : name, root: "download_base" }) });
      renderDownloadRootPicker(kind);
    } catch (e) {
      alert(e.message);
    }
  }));
  panel.appendChild(actions);
  box.appendChild(panel);

  try {
    const data = await apiCall(`/api/archive/folders?path=${encodeURIComponent(browse.path)}&local_root=download_base`);
    list.innerHTML = "";
    if (data.folders.length === 0) list.innerHTML = '<span class="hint-inline">하위 폴더가 없습니다.</span>';
    for (const folder of data.folders) {
      list.appendChild(makeButton(`📁 ${folder.name}`, () => { browse.path = folder.path; renderDownloadRootPicker(kind); }));
    }
  } catch (e) {
    list.innerHTML = `<span class="error">${escapeHtml(e.message)}</span>`;
  }
}

// 서버가 알려 준 폴더 설정을 화면(선택기 두 개)에 반영한다 — 불러온 뒤와 저장한 뒤에 똑같이 쓴다(저장 때 서버가 값을 바꿔 돌려줘도 그대로 보인다)
function applyDownloadRoots(data) {
  downloadRootsInfo = data;
  downloadRootDraft.naver = data.naver.path || "";
  downloadRootDraft.kakao = data.kakao.path || "";
  renderDownloadRootPicker("naver");
  renderDownloadRootPicker("kakao");
}

async function loadDownloadRoots() {
  const statusEl = document.getElementById("download-roots-status");
  syncDownloadRootsVisibility();
  try {
    applyDownloadRoots(await apiCall("/api/settings/download-roots"));
    statusEl.classList.remove("error");
    statusEl.textContent = "";
  } catch (e) {
    statusEl.classList.add("error");
    statusEl.textContent = e.message;
  }
}

document.getElementById("btn-download-roots-save").addEventListener("click", async () => {
  const statusEl = document.getElementById("download-roots-status");
  statusEl.classList.remove("error");
  statusEl.textContent = "";
  try {
    const body = { naver: downloadRootDraft.naver, kakao: downloadRootDraft.kakao };
    const data = await apiCall("/api/settings/download-roots", { method: "POST", body: JSON.stringify(body) });
    applyDownloadRoots(data);
    statusEl.textContent = "저장했습니다.";
  } catch (e) {
    statusEl.classList.add("error");
    statusEl.textContent = e.message;
  }
});

// 뷰어 스캔 설정은 뷰어 서버 주소가 저장돼 있을 때만 보인다(주소가 없으면 스캔을 시킬 곳이 없다). 입력만 하고 저장하기 전에는 바뀌지 않는다.
function showViewerScanBox(savedUrl) {
  document.getElementById("viewer-scan-toggle").closest(".viewer-scan-box").classList.toggle("hidden", !savedUrl);
}

async function loadWebtoonServerUrl() {
  try {
    const data = await apiCall("/api/settings/webtoon-server");
    document.getElementById("webtoon-server-url").value = data.webtoon_server_url;
    showViewerScanBox(data.webtoon_server_url);
  } catch (e) {
    // 조용히 무시 — 이 필드 하나 때문에 설정 탭 전체 로드가 막히면 안 됨
  }
}

document.getElementById("btn-save-webtoon-server-url").addEventListener("click", async () => {
  const resultEl = document.getElementById("webtoon-server-save-result");
  resultEl.textContent = "";
  try {
    const url = document.getElementById("webtoon-server-url").value.trim();
    await apiCall("/api/settings/webtoon-server", {
      method: "POST",
      body: JSON.stringify({ webtoon_server_url: url }),
    });
    showViewerScanBox(url);
    resultEl.style.color = "";
    resultEl.textContent = "저장했습니다.";
  } catch (e) {
    resultEl.textContent = e.message;
  }
});

async function loadAppPublicBaseUrl() {
  try {
    const data = await apiCall("/api/settings/app-public-base-url");
    document.getElementById("app-public-base-url").value = data.app_public_base_url;
  } catch (e) {
    // 조용히 무시 — 이 필드 하나 때문에 설정 탭 전체 로드가 막히면 안 됨
  }
}

document.getElementById("btn-save-app-public-base-url").addEventListener("click", async () => {
  const resultEl = document.getElementById("app-public-base-url-save-result");
  resultEl.textContent = "";
  try {
    const url = document.getElementById("app-public-base-url").value.trim();
    await apiCall("/api/settings/app-public-base-url", {
      method: "POST",
      body: JSON.stringify({ app_public_base_url: url }),
    });
    resultEl.style.color = "";
    resultEl.textContent = "저장했습니다.";
  } catch (e) {
    resultEl.textContent = e.message;
  }
});

async function loadUnregisteredNewEpisodesToggle() {
  try {
    const data = await apiCall("/api/settings/report-unregistered-new-episodes");
    document.getElementById("report-unregistered-toggle").checked = data.enabled;
  } catch (e) {
    // 조용히 무시 — 이 필드 하나 때문에 설정 탭 전체 로드가 막히면 안 됨
  }
}

document.getElementById("report-unregistered-toggle").addEventListener("change", async (e) => {
  try {
    await apiCall("/api/settings/report-unregistered-new-episodes", {
      method: "POST",
      body: JSON.stringify({ enabled: e.target.checked }),
    });
  } catch (err) {
    alert(err.message);
    e.target.checked = !e.target.checked; // 저장 실패하면 화면도 원래대로 되돌림
  }
});

async function loadKakaoWebtoonsEnabledToggle() {
  try {
    const data = await apiCall("/api/settings/kakao-webtoons-enabled");
    setKakaoWebtoonsEnabled(data.enabled);
    document.getElementById("kakao-webtoons-enabled-toggle").checked = data.enabled;
  } catch (e) {
    // 조용히 무시 — 이 필드 하나 때문에 설정 탭 전체 로드가 막히면 안 됨
  }
}

document.getElementById("kakao-webtoons-enabled-toggle").addEventListener("change", async (e) => {
  try {
    await apiCall("/api/settings/kakao-webtoons-enabled", {
      method: "POST",
      body: JSON.stringify({ enabled: e.target.checked }),
    });
    setKakaoWebtoonsEnabled(e.target.checked);
    syncDownloadRootsVisibility();
  } catch (err) {
    alert(err.message);
    e.target.checked = !e.target.checked;
  }
});

// 진행 상황 로그(수동 실행/아카이빙/폴더 일괄 이동/수동 다운로드 공통)의 스크롤 규칙:
// 맨 아래를 보고 있으면 새 줄을 따라 내려가고, 위로 올려 읽는 중이면 그 위치를 그대로 두고, 다시 맨 아래(근처)로 내리면
// 따라가기를 다시 시작한다. 2초마다 상태를 받아 오지만 새 줄이 없으면 다시 그리지 않는다(텍스트 선택/스크롤이 풀리지 않게).
const LOG_FOLLOW_THRESHOLD_PX = 24; // 맨 아래에서 이만큼 안쪽이면 "맨 아래를 보고 있다"로 본다
const renderedJobLogs = new Map(); // jobName → 마지막으로 그린 로그(같으면 다시 그리지 않음)

function renderJobLog(jobName, lines) {
  const container = document.getElementById(`${jobName}-log`);
  const signature = lines.join("\n");
  if (renderedJobLogs.get(jobName) === signature) return;
  const firstRender = !renderedJobLogs.has(jobName);
  const following = firstRender || container.scrollHeight - container.scrollTop - container.clientHeight <= LOG_FOLLOW_THRESHOLD_PX;
  const previousTop = container.scrollTop;
  container.innerHTML = lines
    .map((line) => {
      const separatorIndex = line.indexOf(" — ");
      const timestamp = separatorIndex >= 0 ? line.slice(0, separatorIndex) : "";
      const message = separatorIndex >= 0 ? line.slice(separatorIndex + 3) : line;
      const timeLabel = timestamp ? formatKoreanTimeOnly(timestamp) : "";
      const isError = /오류|실패/.test(message);
      return `<div class="log-line${isError ? " log-error" : ""}"><span class="log-time">${escapeHtml(timeLabel)}</span>${escapeHtml(message)}</div>`;
    })
    .join("");
  renderedJobLogs.set(jobName, signature);
  container.scrollTop = following ? container.scrollHeight : previousTop;
}

async function refreshJobStatus() {
  let statuses;
  try {
    statuses = await apiCall("/api/jobs/status");
  } catch (e) {
    return;
  }

  for (const jobName of ["discovery", "quick_scan", "download", "metadata_sync", "report", "kakao_gift", "kakao_event"]) {
    const st = statuses[manualStatusSlot(jobName)];
    if (!st) continue;
    const badge = document.getElementById(`${jobName}-status-badge`);
    applyJobBadge(badge, st.status);
    renderJobLog(jobName, st.log);
  }
  // 작가/태그 동기화 — 로그 칸 없이 배지와 한 줄 진행 문구만(몇 분 걸릴 수 있어 최신 진행 상황을 덧붙인다)
  if (statuses.registry) {
    applyJobBadge(document.getElementById("registry-status-badge"), statuses.registry.status);
    applyJobStatusToLabel(statuses.registry, "registry-resync-status", "동기화 중...", true);
  }
}

function startJobPolling() {
  stopJobPolling();
  jobPollTimer = setInterval(refreshJobStatus, 2000);
}

function stopJobPolling() {
  if (jobPollTimer) {
    clearInterval(jobPollTimer);
    jobPollTimer = null;
  }
}
