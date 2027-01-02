// 작가/태그 관리(네이버) + 카카오 관심 작가
// (index.html에서 파일 이름 순서대로 로드된다 — 클래식 스크립트라 최상위 선언은 전역으로 공유된다)
// ── 작가/태그 관리 (별도 페이지) ───────────────────────────

async function loadRegistryPage() {
  await loadAuthorList();
  await loadTagList();
  await loadKakaoAuthorList();
}

// 작업 상태를 한 줄 문구로 — 실행 중에는 runningText, showProgress를 켜면 최신 로그 줄의 내용(앞의 "시각 — "은 뗀다)을 덧붙여 오래 걸리는 작업의 진행 상황을 보여 준다.
function applyJobStatusToLabel(st, elementId, runningText, showProgress = false) {
  const el = document.getElementById(elementId);
  if (!st || !el) return;
  if (st.status === "running") {
    const lastLine = showProgress && st.log && st.log.length ? st.log[st.log.length - 1] : "";
    el.textContent = lastLine ? `${runningText} ${lastLine.split(" — ").slice(1).join(" — ") || lastLine}` : runningText;
  }
  else if (st.status === "success") el.textContent = "완료됨";
  else if (st.status === "error") el.textContent = "실패 (통합 이력 탭 참고)";
  else el.textContent = "";
}

// 칩 하나를 만든다. selected=true면 파란 "선택됨" 칩(× 아이콘, 클릭 시 onAction),
// false면 회색 "사용 가능" 칩(+ 아이콘, 클릭 시 onAction).
function buildChip(label, selected, onAction) {
  const chip = document.createElement("button");
  chip.type = "button";
  chip.className = `chip ${selected ? "chip-selected" : "chip-available"}`;
  chip.innerHTML = `<span>${escapeHtml(label)}</span><span class="chip-icon">${selected ? "×" : "+"}</span>`;
  chip.addEventListener("click", onAction);
  return chip;
}

async function searchAndRegisterAuthor(name) {
  try {
    const results = await apiCall(`/api/authors/search?name=${encodeURIComponent(name)}`);
    if (results.length === 0) {
      alert(`"${name}"과 일치하는 작가를 찾지 못했습니다.`);
      return;
    }
    // 이름으로 정확히 검색했을 때 후보가 여러 명이면(동명이인 등) 첫 번째로 등록한다 —
    // 후보가 여러 개 나오는 경우는 드물고, 필요하면 언제든 "제외"로 되돌릴 수 있다.
    const r = results[0];
    await apiCall("/api/watched-authors", {
      method: "POST",
      body: JSON.stringify({ author_id: r.author_id, author_name: r.author_name }),
    });
    loadAuthorList();
  } catch (e) {
    alert(e.message);
  }
}

// ── 작가 화면 (네이버·카카오 공통) ─────────────────────────
// 선택됨(enabled=true) / 사용 가능(꺼 둔 작가 + 아직 등록 안 한 이름 후보) — 칩을 클릭하면 서로 반대쪽으로 이동한다.
// 플랫폼마다 다른 것(주소, 식별자, 표시 이름, 후보 등록 방법)만 NAVER_AUTHORS / KAKAO_AUTHORS에 둔다.

const NAVER_AUTHORS = {
  registeredId: "author-registered-chips",
  allId: "author-all-chips",
  filterId: "author-candidate-filter",
  emptyMessage: '선택된 작가가 없습니다. 아래 "사용 가능"에서 눌러 선택하세요. "사용 가능"이 비어 있으면 "수동 실행" 탭의 "작가/태그 동기화"를 눌러보세요.',
  watched: [],
  candidates: [], // 네이버 연재중 목록에서 뽑은 이름 후보
  fetchWatched: () => apiCall("/api/authors/interested"),
  candidatesUrl: "/api/authors/candidates",
  nameOf: (a) => a.author_name || a.author_id,
  labelOf: (a) => `${a.author_name || a.author_id}${a.is_origin ? " (원작)" : ""}`,
  candidateLabel: (name) => name,
  enable: (a) => apiCall(`/api/watched-authors/${a.author_id}/enable`, { method: "POST", body: JSON.stringify({ author_name: a.author_name }) }),
  disable: (a) => apiCall(`/api/watched-authors/${a.author_id}/disable`, { method: "POST", body: JSON.stringify({ author_name: a.author_name }) }),
  register: (name) => searchAndRegisterAuthor(name),
};

let kakaoOriginNames = new Set(); // 원작 작가로 나온 적 있는 이름(카카오 목록은 역할을 안 알려줘서 작품 정보에서 모은 것)

function kakaoAuthorLabel(name) {
  return kakaoOriginNames.has(name) ? `${name} (원작)` : name;
}

// 카카오는 이름 자체가 식별자다.
const KAKAO_AUTHORS = {
  registeredId: "kakao-author-registered-chips",
  allId: "kakao-author-all-chips",
  filterId: "kakao-author-candidate-filter",
  emptyMessage: "등록된 카카오웹툰 작가가 없습니다. 오른쪽 후보에서 골라 등록하세요.",
  watched: [],
  candidates: [],
  fetchWatched: async () => {
    const [watched, origins] = await Promise.all([
      apiCall("/api/kakao/watched-authors"),
      apiCall("/api/kakao/origin-authors").then((names) => new Set(names)).catch(() => new Set()),
    ]);
    kakaoOriginNames = origins;
    return watched;
  },
  candidatesUrl: "/api/kakao/authors/candidates",
  nameOf: (a) => a.author_name,
  labelOf: (a) => kakaoAuthorLabel(a.author_name),
  candidateLabel: (name) => kakaoAuthorLabel(name),
  enable: (a) => apiCall(`/api/kakao/watched-authors/${encodeURIComponent(a.author_id)}/enable`, { method: "POST" }),
  disable: (a) => apiCall(`/api/kakao/watched-authors/${encodeURIComponent(a.author_id)}/disable`, { method: "POST" }),
  register: async (name) => {
    try {
      await apiCall("/api/kakao/watched-authors", { method: "POST", body: JSON.stringify({ author_name: name }) });
      loadKakaoAuthorList();
    } catch (e) {
      alert(e.message);
    }
  },
};

async function loadAuthorBoard(board) {
  const registeredEl = document.getElementById(board.registeredId);
  try {
    board.watched = await board.fetchWatched();
  } catch (e) {
    registeredEl.innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
    return;
  }
  renderSelectedAuthors(board);

  if (board.candidates.length === 0) {
    try {
      board.candidates = await apiCall(board.candidatesUrl);
    } catch (e) {
      document.getElementById(board.allId).innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
      return;
    }
  }
  renderAvailableAuthors(board);
}

function renderSelectedAuthors(board) {
  const container = document.getElementById(board.registeredId);
  const registered = board.watched.filter((a) => a.enabled);
  container.innerHTML = "";
  if (registered.length === 0) {
    container.innerHTML = `<p class="chip-empty-message">${board.emptyMessage}</p>`;
    return;
  }
  for (const a of registered) {
    container.appendChild(
      buildChip(board.labelOf(a), true, async () => {
        await board.disable(a);
        loadAuthorBoard(board);
      })
    );
  }
}

function renderAvailableAuthors(board) {
  const container = document.getElementById(board.allId);
  const query = document.getElementById(board.filterId).value.trim().toLowerCase();
  const matches = (name) => !query || name.toLowerCase().includes(query);

  // "사용 가능" = 선택된(enabled) 작가를 뺀 전부. 두 종류를 합친다:
  //  1) 이미 등록돼 있지만 꺼 둔 작가 — 클릭하면 바로 선택(검색 불필요). 이 경로가 없으면 한 번 제외한 작가는
  //     후보에 다시 안 걸리는 한 다시 선택할 방법이 없다.
  //  2) 아직 등록 자체가 안 된 이름 후보 — 클릭하면 확인 후 신규 등록.
  const knownNames = new Set(board.watched.map((a) => a.author_name).filter(Boolean));

  const items = [];
  for (const a of board.watched.filter((w) => !w.enabled)) {
    if (!matches(board.nameOf(a))) continue;
    items.push({
      label: board.labelOf(a),
      onClick: async () => {
        await board.enable(a);
        loadAuthorBoard(board);
      },
    });
  }
  for (const name of board.candidates) {
    if (knownNames.has(name) || !matches(name)) continue; // 이미 선택됐거나 위에서 다룬 이름은 중복 표시 안 함
    items.push({ label: board.candidateLabel(name), onClick: () => board.register(name) });
  }

  container.innerHTML = "";
  if (items.length === 0) {
    container.innerHTML = '<p class="chip-empty-message">표시할 후보가 없습니다.</p>';
    return;
  }
  for (const item of items) {
    container.appendChild(buildChip(item.label, false, item.onClick));
  }
}

async function loadAuthorList() {
  await loadAuthorBoard(NAVER_AUTHORS);
}

function renderAllAuthors() {
  renderAvailableAuthors(NAVER_AUTHORS);
}

document.getElementById("author-candidate-filter").addEventListener("input", debounce(() => renderAllAuthors(), SEARCH_DEBOUNCE_MS)); // 글자마다 다시 그리지 않고 멈춘 뒤 한 번만

document.getElementById("btn-add-author").addEventListener("click", async () => {
  const authorId = document.getElementById("add-author-id").value.trim();
  const authorName = document.getElementById("add-author-name").value.trim();
  if (!authorId) return;
  try {
    await apiCall("/api/watched-authors", { method: "POST", body: JSON.stringify({ author_id: authorId, author_name: authorName }) });
    document.getElementById("add-author-id").value = "";
    document.getElementById("add-author-name").value = "";
    loadAuthorList();
  } catch (e) {
    alert(e.message);
  }
});

// 등록된 태그(enabled) / 사용 가능(네이버 전체 카탈로그 중 아직 등록 안 한 것)
let tagCatalogCache = [];
let watchedTagsCache = [];

async function ensureTagCatalog() {
  if (tagCatalogCache.length > 0) return tagCatalogCache;
  tagCatalogCache = await apiCall("/api/tags/catalog");
  return tagCatalogCache;
}

async function loadTagList() {
  try {
    watchedTagsCache = await apiCall("/api/watched-tags");
  } catch (e) {
    document.getElementById("tag-registered-chips").innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
    return;
  }
  renderRegisteredTags();
  renderAllTags();
}

function renderRegisteredTags() {
  const container = document.getElementById("tag-registered-chips");
  const registered = watchedTagsCache.filter((t) => t.enabled);
  container.innerHTML = "";
  if (registered.length === 0) {
    container.innerHTML = '<p class="chip-empty-message">등록된 태그가 없습니다.</p>';
    return;
  }
  for (const t of registered) {
    container.appendChild(
      buildChip(t.tag_name || t.tag_id, true, async () => {
        await apiCall(`/api/watched-tags/${t.tag_id}/disable`, { method: "POST" });
        loadTagList();
      })
    );
  }
}

async function renderAllTags() {
  const container = document.getElementById("tag-all-chips");
  const query = document.getElementById("tag-catalog-search").value.trim().toLowerCase();
  container.innerHTML = "<p>불러오는 중...</p>";
  try {
    const catalog = await ensureTagCatalog();
    const enabledIds = new Set(watchedTagsCache.filter((t) => t.enabled).map((t) => t.tag_id));
    let items = catalog.filter((t) => !enabledIds.has(t.tag_id));
    if (query) items = items.filter((t) => t.tag_name.toLowerCase().includes(query));

    container.innerHTML = "";
    if (items.length === 0) {
      container.innerHTML = '<p class="chip-empty-message">표시할 태그가 없습니다.</p>';
      return;
    }
    for (const t of items) {
      container.appendChild(
        buildChip(t.tag_name, false, async () => {
          await apiCall("/api/watched-tags", { method: "POST", body: JSON.stringify({ tag_id: t.tag_id, tag_name: t.tag_name }) });
          loadTagList();
        })
      );
    }
  } catch (e) {
    container.innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
  }
}

document.getElementById("tag-catalog-search").addEventListener("input", debounce(() => renderAllTags(), SEARCH_DEBOUNCE_MS));

// ── 카카오웹툰 작가 ──

async function loadKakaoAuthorList() {
  await loadAuthorBoard(KAKAO_AUTHORS);
}

function renderKakaoAllAuthors() {
  renderAvailableAuthors(KAKAO_AUTHORS);
}

document.getElementById("kakao-author-candidate-filter").addEventListener("input", debounce(() => renderKakaoAllAuthors(), SEARCH_DEBOUNCE_MS));
