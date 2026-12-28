// 아카이빙: 폴더 선택기, 설정, 수동 실행, 일괄 이동
// (index.html에서 파일 이름 순서대로 로드된다 — 클래식 스크립트라 최상위 선언은 전역으로 공유된다)
// ── 아카이빙 ─────────────────────────────────────────────

let archiveFolderPickerState = {}; // pickerId -> 현재 탐색 중인 경로

// 아카이빙 탭 안에 폴더 선택기가 여러 개(대상 지정용, 기본폴더용, 일괄이동
// 원본/목적지용) 있는데, 각자가 /api/archive/settings와 /api/archive/rclone/remotes를
// 따로 조회하면 화면 하나 열 때 같은 API가 8~10번씩 중복 호출되는 문제가 실제로
// 있었다 — 페이지 방문당 한 번만 조회해서 캐싱하고 재사용한다. loadArchivePage가
// 새로 호출될 때(탭 재방문)만 캐시를 지워서 최신값을 다시 받아온다.
let _archiveSettingsCache = null;
let _rcloneRemotesCache = null;

function invalidateArchiveCaches() {
  _archiveSettingsCache = null;
  _rcloneRemotesCache = null;
}

async function getArchiveSettingsCached() {
  if (!_archiveSettingsCache) {
    _archiveSettingsCache = await apiCall("/api/archive/settings");
  }
  return _archiveSettingsCache;
}

// 보관할 폴더 즐겨찾기 — 보관(목적지) 쪽 선택기에만 보인다(원본/미리보기 선택기는 "보관할 폴더"가 아니라서 제외).
const FAVORITE_PICKER_IDS = new Set(["archive-target-folder-picker", "archive-folder-target-dest-picker", "archive-default-folder-picker", "bulk-move-dest-picker"]);
const FAVORITE_LOCAL_ROOT_LABELS = { archive: "보관 폴더", download: "다운로드 폴더", kakao_download: "카카오 다운로드 폴더" };
let _archiveFavoritesCache = null;

async function getArchiveFavoritesCached() {
  if (!_archiveFavoritesCache) {
    _archiveFavoritesCache = apiCall("/api/archive/favorites").catch((e) => {
      _archiveFavoritesCache = null; // 실패는 기억하지 않는다(다음에 다시 시도)
      throw e;
    });
  }
  return _archiveFavoritesCache;
}

function invalidateArchiveFavorites() {
  _archiveFavoritesCache = null;
}

function favoriteFullPath(fav) {
  return fav.dest_type === "rclone" ? `${fav.root}:/${fav.path}` : `${FAVORITE_LOCAL_ROOT_LABELS[fav.root] || fav.root} /${fav.path}`;
}

// 선택기 위쪽의 즐겨찾기 버튼 줄. 누르면 원격/루트 고르기를 건너뛰고 그 폴더의 목록이 바로 열린다. 지금 환경에서 못 여는 것(로컬이 없거나 이 선택기가 쓰지 않는 루트)은 뺀다.
// 목록 화면의 "현재 폴더를 즐겨찾기에 추가" 버튼 — 이미 즐겨찾기한 폴더면 "즐겨찾기됨"(다시 누르면 삭제)
async function makeFolderFavoriteStar(containerId, state, isRclone, currentPath, onSelect) {
  const destType = isRclone ? "rclone" : "local";
  const root = isRclone ? state.remote : state.localRoot;
  let existing = null;
  try {
    existing = (await getArchiveFavoritesCached()).find((f) => f.dest_type === destType && f.root === root && f.path === currentPath) || null;
  } catch (e) {
    // 못 불러와도 추가는 시도할 수 있게 둔다
  }
  const star = makeButton(existing ? "★ 즐겨찾기됨" : "☆ 현재 폴더를 즐겨찾기에 추가", async () => {
    try {
      if (existing) {
        await apiCall(`/api/archive/favorites/${encodeURIComponent(existing.id)}`, { method: "DELETE" });
      } else {
        await apiCall("/api/archive/favorites", { method: "POST", body: JSON.stringify({ dest_type: destType, root, path: currentPath }) });
      }
      invalidateArchiveFavorites();
      renderFolderPickerContents(containerId, onSelect);
    } catch (e) {
      alert(e.message);
    }
  });
  star.className = "folder-favorite-star";
  return star;
}

async function renderFolderFavoritesRow(container, containerId, state, archiveSettings, onSelect) {
  let favorites = [];
  try {
    favorites = await getArchiveFavoritesCached();
  } catch (e) {
    return; // 즐겨찾기를 못 불러와도 선택기 자체는 그대로 쓸 수 있다
  }
  favorites = favorites.filter((f) => (f.dest_type === "rclone" ? archiveSettings.rclone_available : archiveSettings.local_available && state.localRoots.includes(f.root)));
  if (favorites.length === 0) return;
  const row = document.createElement("div");
  row.className = "folder-favorites-row";
  const title = document.createElement("p");
  title.className = "hint-inline folder-favorites-title";
  title.textContent = "★ 즐겨찾기 — 누르면 그 폴더의 목록이 바로 열립니다";
  row.appendChild(title);
  const chips = document.createElement("div");
  chips.className = "folder-favorites-chips";
  for (const fav of favorites) {
    const chip = document.createElement("span");
    chip.className = "folder-favorite-chip";
    chip.title = favoriteFullPath(fav);
    const here = state.modeConfirmed && state.mode === fav.dest_type && (fav.dest_type === "rclone" ? state.remote === fav.root : state.localRoot === fav.root) && (state.path || "") === fav.path;
    if (here) chip.classList.add("folder-favorite-chip-active");
    const nameBtn = makeButton(fav.label, () => {
      archiveFolderPickerState[containerId] = {
        ...state, mode: fav.dest_type, remote: fav.dest_type === "rclone" ? fav.root : "", localRoot: fav.dest_type === "local" ? fav.root : state.localRoot,
        path: fav.path, expanded: true, modeConfirmed: true, rootConfirmed: true,
      };
      renderFolderPickerContents(containerId, onSelect);
    });
    nameBtn.className = "folder-favorite-name";
    const removeBtn = makeButton("✕", async () => {
      try {
        await apiCall(`/api/archive/favorites/${encodeURIComponent(fav.id)}`, { method: "DELETE" });
        invalidateArchiveFavorites();
        renderFolderPickerContents(containerId, onSelect);
      } catch (e) {
        alert(e.message);
      }
    });
    removeBtn.className = "folder-favorite-remove";
    removeBtn.title = "즐겨찾기에서 삭제";
    removeBtn.setAttribute("aria-label", "즐겨찾기에서 삭제");
    chip.appendChild(nameBtn);
    chip.appendChild(removeBtn);
    chips.appendChild(chip);
  }
  row.appendChild(chips);
  container.appendChild(row);
}

// 같은 이름 파일 처리(라디오) 값 읽고 쓰기
function getArchiveConflictPolicy() {
  const checked = document.querySelector('input[name="archive-conflict-policy"]:checked');
  return checked ? checked.value : "skip";
}

function setArchiveConflictPolicy(value) {
  document.querySelectorAll('input[name="archive-conflict-policy"]').forEach((r) => (r.checked = r.value === value));
}

// 공통 설정 저장 — 서버에 저장된 현재 값 위에 이번에 바꾼 항목(overrides)만 덮어써서 보낸다.
// 카드마다 저장 버튼이 있어도 다른 카드에서 바꾸고 아직 저장하지 않은 값이 같이 저장되지 않게 하려는 것이다.
async function saveArchiveSettings(overrides) {
  const current = await apiCall("/api/archive/settings");
  await apiCall("/api/archive/settings", {
    method: "POST",
    body: JSON.stringify({
      default_base_path: current.default_base_path || "",
      default_dest_type: current.default_dest_type || "local",
      conflict_policy: current.conflict_policy || "skip",
      on_finish_unsubscribe: !!current.on_finish_unsubscribe,
      filename_template: current.filename_template || "",
      ...overrides,
    }),
  });
  invalidateArchiveCaches();
}

async function getRcloneRemotesCached() {
  if (!_rcloneRemotesCache) {
    _rcloneRemotesCache = await apiCall("/api/archive/rclone/remotes");
  }
  return _rcloneRemotesCache;
}


function _folderPickerStorageKey(containerId) {
  return `folderPickerState:${containerId}`;
}

function saveFolderPickerState(containerId) {
  try {
    sessionStorage.setItem(_folderPickerStorageKey(containerId), JSON.stringify(archiveFolderPickerState[containerId]));
  } catch (e) {
    // 조용히 무시 — sessionStorage를 못 쓰는 환경이어도 기능 자체는 그대로 동작해야 함
  }
}

function loadSavedFolderPickerState(containerId) {
  try {
    const raw = sessionStorage.getItem(_folderPickerStorageKey(containerId));
    return raw ? JSON.parse(raw) : null;
  } catch (e) {
    return null;
  }
}

async function renderFolderPicker(containerId, onSelect, initialPath, options) {
  // options.skipExistingCheck: true면 폴더에 이미 파일이 있어도 확인 절차 없이
  // 바로 선택된다 — 일괄 이동(bulk-move) 원본/목적지처럼, 애초에 "이미 파일이
  // 있는 폴더"를 다루는 게 목적인 선택기용. 아카이빙 대상 지정용 선택기는
  // 이 옵션을 안 주면 기존처럼 확인 절차를 그대로 거친다.
  const skipExistingCheck = !!(options && options.skipExistingCheck);
  // options.localRoots: ["archive","download"]처럼 주면, 로컬 모드일 때 이 중
  // 어느 루트(ARCHIVE_ROOT/DOWNLOAD_ROOT) 기준으로 찾아볼지 전환 버튼이 뜬다.
  // 안 주면(기존 모든 선택기) 항상 ARCHIVE_ROOT 하나만 쓰는 예전 동작 그대로다.
  const localRoots = (options && options.localRoots) || ["archive"];
  // options.favorites: 즐겨찾기 버튼 줄과 별 버튼을 쓸지. 안 주면 보관(목적지) 선택기만 켠다(FAVORITE_PICKER_IDS).
  const favorites = options && options.favorites !== undefined ? !!options.favorites : FAVORITE_PICKER_IDS.has(containerId);

  // sessionStorage는 이 브라우저 탭 안에서만 살아있고, 탭을 닫으면(다른 브라우저
  // 탭으로 이동하는 것과는 다름) 자동으로 사라진다 — 그래서 같은 탭 안에서 다른
  // 화면 갔다 오거나 새로고침해도 위치는 유지되면서, 탭/브라우저를 닫으면 다음에
  // 열었을 때는 자연히 초기화된다.
  const saved = loadSavedFolderPickerState(containerId);
  if (saved) {
    // skipExistingCheck/localRoots는 화면 탐색 상태가 아니라 "이 선택기가 애초에
    // 어떻게 동작해야 하는지"를 정하는 호출자 쪽 설정이므로, 저장된 탐색 상태를
    // 복원하더라도 매번 호출 시점 값으로 다시 맞춘다(상태 저장/복원 대상이 아님).
    saved.skipExistingCheck = skipExistingCheck;
    saved.favorites = favorites;
    saved.localRoots = localRoots;
    if (!saved.localRoot) saved.localRoot = localRoots[0];
    // 아직 고른 게 없으면 펼친 채로 시작해서 로컬/rclone부터 바로 보이게 한다 —
    // "폴더 선택하기"를 한 번 더 눌러야 하는 건 클릭 한 번을 그냥 낭비하는
    // 것뿐이라는 지적이 있었다. 이미 골라둔 게 있을 때만 접어서 "선택됨: ..."
    // 요약만 보여주고, 공간을 아낀다.
    saved.expanded = !saved.selectedLabel;
    archiveFolderPickerState[containerId] = saved;
    renderFolderPickerContents(containerId, onSelect);
    return;
  }

  // 로컬이 설정 안 돼 있는데 무조건 "local"로 시작하면, 그 즉시 폴더 조회가
  // 실패해서 에러만 뜨고 rclone으로 바꿀 방법이 없어지는 문제가 실제로 있었다 —
  // 그래서 시작 모드를 실제로 뭐가 되는지 먼저 확인해서 정한다.
  let startMode = "local";
  try {
    const archiveSettings = await getArchiveSettingsCached();
    if (!archiveSettings.local_available && archiveSettings.rclone_available) {
      startMode = "rclone";
    }
  } catch (e) {
    // 조용히 무시하고 기본값(local)으로 진행 — 아래에서 다시 확인하고 에러 표시함
  }
  archiveFolderPickerState[containerId] = {
    mode: startMode, path: initialPath || "", remote: "", skipExistingCheck, favorites, localRoots, localRoot: localRoots[0],
    expanded: true, modeConfirmed: false, rootConfirmed: false,
  };
  renderFolderPickerContents(containerId, onSelect);
}

let _folderListCache = {}; // "local:root:path" 또는 "rclone:remote:path" -> {folders, current_path_selectable}

function _folderListCacheKey(isRclone, remoteOrRoot, path) {
  return `${isRclone ? "rclone" : "local"}:${remoteOrRoot || ""}:${path}`;
}

function _invalidateFolderListCache(isRclone, remoteOrRoot, path) {
  delete _folderListCache[_folderListCacheKey(isRclone, remoteOrRoot, path)];
}

function _invalidateAllRcloneCacheForRemote(remote) {
  // 원격 서비스에서 직접(이 앱 밖에서) 폴더를 새로 만들면, 캐시에 남아있는 예전
  // 목록 때문에 "이 원격 사용"을 다시 눌러도 새 폴더가 안 보이는 문제가 실제로
  // 있었다 — 원격을 다시 고를 때는 그 원격에 대한 캐시를 전부 지워서 항상
  // 새로 조회하게 한다.
  const prefix = `rclone:${remote}:`;
  for (const key of Object.keys(_folderListCache)) {
    if (key.startsWith(prefix)) delete _folderListCache[key];
  }
}

// ── 폴더 선택기 그리기 ─────────────────────────────────────────────────────────────────────
// 단계적으로 펼쳐진다: 접힘(요약) → 로컬/rclone 선택 → (로컬 루트가 둘 이상이면) 루트 선택 → (rclone이면) 원격 선택 → 폴더 목록.
// 처음부터 다 펼쳐놓으면 아직 고르지도 않은 다음 단계 UI(그리고 곧바로 시작되는 목록 조회 API 호출)까지 화면을 차지해서 공간도 낭비되고,
// 뭘 먼저 눌러야 하는지도 헷갈린다는 문제가 있었다. 그래서 한 단계씩만 보여 준다. 각 단계는 아래의 작은 함수가 맡고,
// renderFolderPickerContents는 순서만 정한다(동작은 tests/js/test_folder_picker.js가 고정한다).
// ctx = { containerId, state, onSelect, rerender } — 한 번 그릴 때의 상태와 "다시 그리기".

// 탐색 상태를 새로 만든다 — 호출자가 정한 설정(skipExistingCheck/favorites/localRoots)은 그대로 두고, 골라 둔 폴더 표시(selectedLabel)는 비운다.
function freshPickerState(state, overrides) {
  return {
    mode: state.mode, path: "", remote: "", skipExistingCheck: state.skipExistingCheck, favorites: state.favorites,
    localRoots: state.localRoots, localRoot: state.localRoot, expanded: true,
    modeConfirmed: state.modeConfirmed, rootConfirmed: state.rootConfirmed,
    ...overrides,
  };
}

// 접힌 상태 — 지금 뭐가 골라져 있는지 한 줄로만 보여주고, 실제 폴더 목록은 눌러야 나온다.
// 폴더 선택기가 여러 개 세로로 쌓인 화면에서 전부 펼쳐진 채로 나오면 스크롤이 끔찍하게 길어진다는 문제가 실제로 있었다.
function renderPickerSummary(container, ctx) {
  const { state } = ctx;
  container.innerHTML = "";
  const summary = document.createElement("div");
  summary.className = "folder-picker-summary";
  const label = document.createElement("span");
  label.className = "folder-picker-summary-text";
  label.textContent = state.selectedLabel ? `선택됨: ${state.selectedLabel}` : "폴더를 선택하지 않았습니다.";
  const expandBtn = makeButton(state.selectedLabel ? "변경" : "폴더 선택하기", () => {
    state.expanded = true;
    ctx.rerender();
  });
  summary.appendChild(label);
  summary.appendChild(expandBtn);
  container.appendChild(summary);
}

// 로컬 폴더 / rclone 원격 전환 버튼 줄 — 이 함수가 그리는 줄은 목록 조회가 실패하더라도 항상 살아있어야 한다(로컬이 미설정이라 목록 조회가 실패해도
// 최소한 rclone으로 바꿀 방법은 남아있어야 한다 — 실제로 이게 막혀서 오도가도 못하는 문제가 있었다). 이미 펼쳐진 쪽을 다시 누르면 접는다.
function renderPickerModeRow(container, ctx) {
  const { state, containerId } = ctx;
  const modeRow = document.createElement("div");
  modeRow.className = "folder-picker-mode-row";
  for (const [mode, label] of [["local", "로컬 폴더"], ["rclone", "rclone 원격"]]) {
    const active = state.mode === mode && state.modeConfirmed;
    const btn = makeButton(label, () => {
      if (active) {
        state.modeConfirmed = false; // 그 아래 단계(루트 선택/폴더 목록)까지 같이 접힌다
        ctx.rerender();
        return;
      }
      archiveFolderPickerState[containerId] = freshPickerState(state, { mode, localRoot: state.localRoots[0], modeConfirmed: true, rootConfirmed: false });
      ctx.rerender();
    });
    if (active) btn.classList.add("folder-picker-choice-active");
    modeRow.appendChild(btn);
  }
  container.appendChild(modeRow);
}

// 로컬 루트가 2개 이상이면(예: 일괄 이동에서 ARCHIVE_ROOT/DOWNLOAD_ROOT 둘 다 고를 수 있는 경우) 로컬 모드일 때만 어느 루트 기준으로 찾아볼지 전환 버튼을 보여 준다.
const LOCAL_ROOT_LABELS = { archive: "보관 폴더(ARCHIVE_ROOT)", download: "다운로드 폴더(네이버)", kakao_download: "카카오페이지 다운로드 폴더" };

function renderPickerRootRow(container, ctx) {
  const { state } = ctx;
  const rootRow = document.createElement("div");
  rootRow.className = "folder-picker-mode-row";
  for (const rootName of state.localRoots) {
    const btn = makeButton(LOCAL_ROOT_LABELS[rootName] || rootName, () => {
      if (state.localRoot === rootName && state.rootConfirmed) {
        state.rootConfirmed = false; // 이미 펼쳐진 걸 다시 누르면 접는다 — 그 아래 폴더 목록이 같이 접힘
        ctx.rerender();
        return;
      }
      state.localRoot = rootName;
      state.path = ""; // 루트가 바뀌면 경로 기준이 달라지므로 처음부터 다시 찾아봄
      state.rootConfirmed = true;
      ctx.rerender();
    });
    if (state.localRoot === rootName && state.rootConfirmed) btn.classList.add("folder-picker-choice-active");
    rootRow.appendChild(btn);
  }
  container.appendChild(rootRow);
}

// 고른 모드를 쓸 수 없는 환경이면 이유를 알려 주는 문구(쓸 수 있으면 null)
function pickerUnavailableMessage(state, archiveSettings) {
  if (state.mode === "local" && !archiveSettings.local_available) return "로컬 아카이빙 경로(ARCHIVE_ROOT)가 설정되어 있지 않습니다.";
  if (state.mode === "rclone" && !archiveSettings.rclone_available) return "rclone 설정 파일이 등록되어 있지 않습니다.";
  return null;
}

// rclone 원격을 아직 안 골랐으면 원격 선택 드롭다운부터
async function renderRemoteChooser(listArea, ctx) {
  const { state } = ctx;
  listArea.innerHTML = '<p class="hint-inline">⏳ 원격 목록을 불러오는 중입니다...</p>';
  const remotesData = await getRcloneRemotesCached();
  listArea.innerHTML = "";
  const remoteRow = document.createElement("div");
  remoteRow.className = "registry-add-row";
  const select = document.createElement("select");
  select.innerHTML = remotesData.remotes.map((r) => `<option value="${escapeHtml(r)}">${escapeHtml(r)}</option>`).join("");
  const chooseBtn = makeButton("이 원격 사용", () => {
    state.remote = select.value;
    _invalidateAllRcloneCacheForRemote(state.remote);
    ctx.rerender();
  });
  remoteRow.appendChild(select);
  remoteRow.appendChild(chooseBtn);
  listArea.appendChild(remoteRow);
}

// 폴더 목록 — 한 번 받은 경로는 기억해 두고(_folderListCache) 없으면 요청한다. 로딩 중에도 무한정 기다리지 않고 벗어날 수 있게 취소 버튼을 로딩 문구와 함께 바로 보여 준다
// (예전엔 요청이 오래 걸리는 동안 — 특히 원격 저장소가 느리거나 응답이 없을 때 — 화면에 아무 것도 못 누르고 새로고침하는 수밖에 없었다.
// 요청 자체(백엔드의 rclone 실행)를 강제로 멈추진 못하지만 화면은 바로 이전 상태로 돌아갈 수 있다).
async function loadFolderList(listArea, ctx, isRclone, currentPath) {
  const { state } = ctx;
  const cacheKey = _folderListCacheKey(isRclone, isRclone ? state.remote : state.localRoot, currentPath);
  let data = _folderListCache[cacheKey];
  if (data) return data;
  const controller = new AbortController();
  listArea.innerHTML = "";
  listArea.appendChild(Object.assign(document.createElement("p"), { className: "hint-inline", textContent: "⏳ 폴더 목록을 불러오는 중입니다... (원격 저장소는 응답이 느릴 수 있습니다)" }));
  listArea.appendChild(makeButton("취소하고 돌아가기", () => {
    controller.abort();
    ctx.rerender();
  }));
  const url = isRclone
    ? `/api/archive/rclone/folders?remote=${encodeURIComponent(state.remote)}&path=${encodeURIComponent(currentPath)}`
    : `/api/archive/folders?path=${encodeURIComponent(currentPath)}&local_root=${encodeURIComponent(state.localRoot)}`;
  data = await apiCall(url, { signal: controller.signal });
  _folderListCache[cacheKey] = data;
  return data;
}

// 폴더를 고른다 — 고른 값/종류(/로컬이면 루트)를 알리고, 접어서 공간을 돌려준다(선택 요약은 접힌 화면에 그대로 보임). 방금 고른 걸 화면에서도 바로 보이게 다시 그린다
// (예전엔 onSelect를 호출만 하고 화면엔 아무 표시가 없어서 실제로 선택이 됐는지 눈으로 확인할 방법이 없었다).
function selectPickerFolder(ctx, value, destType, label) {
  const { state } = ctx;
  state.selectedLabel = label;
  state.expanded = false;
  ctx.onSelect(value, destType, destType === "local" ? state.localRoot : undefined);
  ctx.rerender();
}

// "이 폴더 선택"을 눌렀을 때 — 폴더가 비어있는지 확인은 목록을 그릴 때 전부 미리 하지 않고 사용자가 실제로 선택을 누른 폴더 딱 하나에 대해서만 그 자리에서 확인한다
// (예전엔 목록 조회 시점에 하위 폴더 전부를 확인해서, 폴더가 많으면 — 특히 rclone 원격은 폴더 개수만큼 원격에 개별 요청을 보내야 해서 — 몇 분씩 걸렸다).
// 일괄 이동용 선택기는 애초에 "이미 파일이 있는 폴더"를 다루는 게 목적이라 이 확인 자체가 불필요하다.
async function trySelectPickerFolder(ctx, btn, warnHost, folderName, folderPath, destValue, destType) {
  const { state } = ctx;
  if (state.skipExistingCheck) {
    selectPickerFolder(ctx, destValue, destType, folderPath);
    return;
  }
  const originalText = btn.textContent;
  btn.textContent = "확인 중...";
  btn.disabled = true;
  try {
    const checkResult = await apiCall(
      `/api/archive/folder-check?dest_type=${destType}&remote=${encodeURIComponent(state.remote || "")}&path=${encodeURIComponent(folderPath)}`
    );
    if (checkResult.selectable) {
      selectPickerFolder(ctx, destValue, destType, folderPath);
      return;
    }
    // 그 자리에서 경고 + "그래도 선택"으로 전환한다 (팝업 없이)
    btn.remove();
    const warnWrap = document.createElement("div");
    warnWrap.className = "folder-picker-warn";
    const warnText = document.createElement("span");
    warnText.textContent = `⚠ "${folderName}"엔 이미 파일이 있습니다.`;
    warnWrap.appendChild(warnText);
    warnWrap.appendChild(makeButton("그래도 선택", () => selectPickerFolder(ctx, destValue, destType, folderPath)));
    warnHost.appendChild(warnWrap);
  } catch (e) {
    btn.textContent = originalText;
    btn.disabled = false;
    alert(`확인 실패: ${e.message}`);
  }
}

// 현재 위치 줄(즐겨찾기를 쓰는 선택기는 옆에 별 버튼)
async function renderPickerPathRow(listArea, ctx, isRclone, currentPath) {
  const { state } = ctx;
  const pathRow = document.createElement("div");
  pathRow.className = "folder-picker-path";
  pathRow.textContent = isRclone ? `현재 위치: ${state.remote}:/${currentPath}` : `현재 위치: /${currentPath}`;
  if (!state.favorites) {
    listArea.appendChild(pathRow);
    return;
  }
  const pathWrap = document.createElement("div");
  pathWrap.className = "folder-picker-path-row";
  pathWrap.appendChild(pathRow);
  pathWrap.appendChild(await makeFolderFavoriteStar(ctx.containerId, state, isRclone, currentPath, ctx.onSelect));
  listArea.appendChild(pathWrap);
}

// 폴더 목록 상자 — (rclone이면) 원격 다시 선택, (하위면) 상위 폴더, 폴더마다 이름(누르면 그 안으로)과 "이 폴더 선택"
function renderPickerFolderList(ctx, data, isRclone, currentPath) {
  const { state } = ctx;
  const listBox = document.createElement("div");
  listBox.className = "folder-picker-list";
  if (isRclone) {
    listBox.appendChild(makeButton("⬅ 원격 다시 선택", () => {
      state.remote = "";
      state.path = "";
      ctx.rerender();
    }));
  }
  if (currentPath) {
    listBox.appendChild(makeButton("⬆ 상위 폴더", () => {
      state.path = currentPath.split("/").slice(0, -1).join("/");
      ctx.rerender();
    }));
  }
  for (const folder of data.folders) {
    const row = document.createElement("div");
    row.className = "folder-picker-row";
    const isSelected = state.selectedLabel === folder.path;
    if (isSelected) row.classList.add("folder-picker-row-selected");
    row.appendChild(makeButton(`📁 ${folder.name}${isSelected ? " ✅" : ""}`, () => {
      state.path = folder.path;
      ctx.rerender();
    }));
    const destValue = isRclone ? `${state.remote}:${folder.path}` : folder.path;
    const selectBtn = makeButton("이 폴더 선택", () => {
      trySelectPickerFolder(ctx, selectBtn, row, folder.name, folder.path, destValue, isRclone ? "rclone" : "local");
    });
    row.appendChild(selectBtn);
    listBox.appendChild(row);
  }
  return listBox;
}

// 새 폴더 만들기 줄 — 만든 뒤에도 같은 위치(상위 목록)에 그대로 머물러서 방금 만든 폴더를 목록에서 바로 선택할 수 있게 한다
// (예전엔 만들자마자 그 폴더 안으로 들어가버려서 그 폴더 자체를 고르려면 다시 상위로 나와야 하는 불편함이 있었다).
function renderPickerNewFolderRow(ctx, isRclone, currentPath) {
  const { state } = ctx;
  const newFolderRow = document.createElement("div");
  newFolderRow.className = "registry-add-row folder-picker-new-row";
  const newFolderInput = document.createElement("input");
  newFolderInput.type = "text";
  newFolderInput.placeholder = "새 폴더 이름";
  const newFolderBtn = makeButton("새 폴더 만들기", async () => {
    const name = newFolderInput.value.trim();
    if (!name) return;
    const newPath = currentPath ? `${currentPath}/${name}` : name;
    const originalText = newFolderBtn.textContent;
    newFolderBtn.textContent = "만드는 중...";
    newFolderBtn.disabled = true;
    newFolderInput.disabled = true;
    try {
      if (isRclone) {
        await apiCall("/api/archive/rclone/folders", { method: "POST", body: JSON.stringify({ remote: state.remote, path: newPath }) });
      } else {
        await apiCall("/api/archive/folders", { method: "POST", body: JSON.stringify({ path: newPath, root: state.localRoot }) });
      }
      _invalidateFolderListCache(isRclone, isRclone ? state.remote : state.localRoot, currentPath); // 새 폴더가 생겼으니 이 경로는 다시 조회해야 함
      newFolderInput.value = "";
      ctx.rerender();
    } catch (e) {
      newFolderBtn.textContent = originalText;
      newFolderBtn.disabled = false;
      newFolderInput.disabled = false;
      alert(e.message);
    }
  });
  newFolderRow.appendChild(newFolderInput);
  newFolderRow.appendChild(newFolderBtn);
  return newFolderRow;
}

// 목록 조회 등이 실패했을 때 — 직접 취소(AbortError)는 에러로 취급 안 한다. 조회에 실패한 위치를 계속 기억하고 있으면 새로고침해도 매번 똑같이 고장난 위치를
// 다시 열려다 또 실패하는 문제가 실제로 있었다(예: OneDrive의 Personal Vault처럼 API로 접근 자체가 원천적으로 안 되는 특수 폴더) —
// 그래서 실패하면 저장해둔 위치를 지우고, 처음으로 되돌아갈 방법을 준다.
function showPickerError(listArea, ctx, e) {
  if (e.name === "AbortError") return;
  try {
    sessionStorage.removeItem(_folderPickerStorageKey(ctx.containerId));
  } catch (_) {
    // 조용히 무시
  }
  listArea.innerHTML = "";
  const errorMsg = document.createElement("p");
  errorMsg.className = "error";
  errorMsg.textContent = e.message;
  listArea.appendChild(errorMsg);
  listArea.appendChild(makeButton("⬅ 처음으로 돌아가기", () => {
    archiveFolderPickerState[ctx.containerId] = freshPickerState(ctx.state, {});
    ctx.rerender();
  }));
}

async function renderFolderPickerContents(containerId, onSelect) {
  const container = document.getElementById(containerId);
  const state = archiveFolderPickerState[containerId];
  saveFolderPickerState(containerId);
  const ctx = { containerId, state, onSelect, rerender: () => renderFolderPickerContents(containerId, onSelect) };

  if (!state.expanded) {
    renderPickerSummary(container, ctx);
    return;
  }

  // 폴더를 선택하면 목록 전체를 다시 그리는데, 그때마다 스크롤이 맨 위로 돌아가버리면 방금 고른 게 지금 보이는 위치에서 벗어나 있을 수 있어서
  // "선택이 제대로 됐는지" 눈으로 바로 확인하기 어려웠다 — 다시 그리기 전의 스크롤 위치를 기억해뒀다가 그대로 복원한다.
  const prevScrollTop = container.querySelector(".folder-picker-list")?.scrollTop || 0;
  container.innerHTML = '<p class="hint-inline">불러오는 중...</p>';

  let archiveSettings;
  try {
    archiveSettings = await getArchiveSettingsCached();
  } catch (e) {
    container.innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
    return;
  }
  container.innerHTML = "";
  if (state.favorites) await renderFolderFavoritesRow(container, containerId, state, archiveSettings, onSelect);

  // 로컬 폴더/rclone 원격 → (로컬이면) 보관 폴더/다운로드 폴더 → 실제 폴더 목록, 이 순서로 한 단계씩만 펼쳐서 보여준다.
  const needsModeChoice = archiveSettings.rclone_available && archiveSettings.local_available;
  if (needsModeChoice) renderPickerModeRow(container, ctx);
  if (needsModeChoice && !state.modeConfirmed) return; // 로컬/rclone을 아직 안 골랐으면 그 다음 단계는 아직 안 보여줌

  const needsRootChoice = state.mode === "local" && state.localRoots.length > 1;
  if (needsRootChoice) renderPickerRootRow(container, ctx);
  if (needsRootChoice && !state.rootConfirmed) return; // 보관/다운로드 폴더를 아직 안 골랐으면 실제 폴더 목록은 아직 안 보여줌

  const listArea = document.createElement("div");
  container.appendChild(listArea);
  const unavailable = pickerUnavailableMessage(state, archiveSettings);
  if (unavailable) {
    listArea.innerHTML = `<p class="error">${unavailable}</p>`;
    return;
  }

  try {
    if (state.mode === "rclone" && !state.remote) {
      await renderRemoteChooser(listArea, ctx);
      return;
    }
    const isRclone = state.mode === "rclone";
    const currentPath = state.path || "";
    const data = await loadFolderList(listArea, ctx, isRclone, currentPath);
    listArea.innerHTML = "";
    await renderPickerPathRow(listArea, ctx, isRclone, currentPath);
    const listBox = renderPickerFolderList(ctx, data, isRclone, currentPath);
    listArea.appendChild(listBox);
    listBox.scrollTop = prevScrollTop;
    listArea.appendChild(renderPickerNewFolderRow(ctx, isRclone, currentPath));
  } catch (e) {
    showPickerError(listArea, ctx, e);
  }
}

let archiveSelectedTargetPath = "";
let archiveEditingTitleId = null; // 수정 중인 대상의 title_id (null이면 신규 등록 모드)
let archiveEditingFolderTargetId = null; // 수정 중인 폴더 대상의 id (null이면 신규 등록 모드)

function enterArchiveTargetEditMode(target) {
  if (target.source_type === "folder") {
    setArchiveTargetTypeTab("folder");
    archiveEditingFolderTargetId = target.title_id;
    document.getElementById("archive-folder-target-display-name").value = target.title_name;
    document.getElementById("btn-add-folder-archive-target").textContent = "수정 저장";
    archiveSelectedFolderTargetSourcePath = target.source_path;
    archiveSelectedFolderTargetSourceType = target.source_dest_type;
    archiveSelectedFolderTargetDestPath = target.dest_base_path;
    archiveSelectedFolderTargetDestType = target.dest_type;
    // 지금 쓰는 파일명 프리셋을 골라 둔다(그대로 저장하면 바뀌지 않게 — 기본이면 빈 값)
    document.getElementById("archive-folder-target-preset-select").value =
      target.filename_template_preset_id == null ? "" : String(target.filename_template_preset_id);
    renderFolderPicker(
      "archive-folder-target-source-picker",
      (path, destType) => {
        archiveSelectedFolderTargetSourcePath = path;
        archiveSelectedFolderTargetSourceType = destType;
      },
      "",
      { skipExistingCheck: true }
    );
    renderFolderPicker("archive-folder-target-dest-picker", (path, destType) => {
      archiveSelectedFolderTargetDestPath = path;
      archiveSelectedFolderTargetDestType = destType;
    });
    return;
  }

  setArchiveTargetTypeTab("webtoon");
  archiveEditingTitleId = target.title_id;
  const banner = document.getElementById("archive-target-edit-banner");
  const bannerText = document.getElementById("archive-target-edit-banner-text");
  const currentLocation = `${target.dest_type === "rclone" ? "☁️" : "💾"} ${target.dest_base_path}`;
  bannerText.textContent = `"${archiveTargetLabel(target)}" 수정 중 — 현재 위치: ${currentLocation}`;
  banner.classList.remove("hidden");

  const select = document.getElementById("archive-target-webtoon-select");
  select.innerHTML = `<option value="${escapeHtml(target.title_id)}">${escapeHtml(archiveTargetLabel(target))}</option>`;
  select.disabled = true;

  document.getElementById("btn-add-archive-target").textContent = "수정 저장";
  // 지금 쓰는 파일명 프리셋을 골라 둔다(기본이면 빈 값) — 앞서 고른 다른 프리셋이 저장되지 않게
  document.getElementById("archive-target-webtoon-preset-select").value =
    target.filename_template_preset_id == null ? "" : String(target.filename_template_preset_id);
  archiveSelectedTargetPath = "";
  try {
    sessionStorage.removeItem("folderPickerState:archive-target-folder-picker");
  } catch (_) {
    // 조용히 무시
  }
  renderFolderPicker("archive-target-folder-picker", (path, destType) => {
    archiveSelectedTargetPath = path;
    archiveSelectedTargetDestType = destType;
  });
}

function exitArchiveTargetEditMode() {
  archiveEditingTitleId = null;
  document.getElementById("archive-target-edit-banner").classList.add("hidden");
  document.getElementById("archive-target-webtoon-select").disabled = false;
  document.getElementById("btn-add-archive-target").textContent = "등록";
  document.getElementById("archive-target-webtoon-preset-select").value = "";
  loadArchiveTargetWebtoonOptions();
}

function exitFolderArchiveTargetEditMode() {
  archiveEditingFolderTargetId = null;
  document.getElementById("archive-folder-target-display-name").value = "";
  document.getElementById("archive-folder-target-preset-select").value = "";
  document.getElementById("btn-add-folder-archive-target").textContent = "등록";
}

document.getElementById("btn-cancel-archive-edit").addEventListener("click", () => {
  exitArchiveTargetEditMode();
  exitFolderArchiveTargetEditMode();
});

function setArchiveTargetTypeTab(type) {
  document.querySelectorAll(".archive-target-type-tab").forEach((btn) => btn.classList.toggle("active", btn.dataset.type === type));
  document.getElementById("archive-target-webtoon-panel").classList.toggle("hidden", type !== "webtoon");
  document.getElementById("archive-target-folder-panel").classList.toggle("hidden", type !== "folder");
}

document.querySelectorAll(".archive-target-type-tab").forEach((btn) => {
  btn.addEventListener("click", () => setArchiveTargetTypeTab(btn.dataset.type));
});

let archiveSelectedTargetDestType = "local";
let archiveSelectedDefaultPath = "";
let archiveSelectedDefaultDestType = "local";
let archiveSelectedBulkSourcePath = "";
let archiveSelectedBulkSourceType = "local";
let archiveSelectedBulkSourceLocalRoot = "archive";
let archiveSelectedBulkDestPath = "";
let archiveSelectedBulkDestType = "local";
let archiveSelectedBulkDestLocalRoot = "archive";
let archiveSelectedFolderTargetSourcePath = "";
let archiveSelectedFolderTargetSourceType = "local";
let archiveSelectedFolderTargetDestPath = "";
let archiveSelectedFolderTargetDestType = "local";
let archiveTargetSelectedIds = new Set();

async function loadArchivePage() {
  invalidateArchiveCaches(); // 탭을 새로 열 때마다 최신값을 다시 받아오게 캐시 초기화
  try {
    const settingsCheck = await getArchiveSettingsCached();
    const isAvailable = settingsCheck.local_available || settingsCheck.rclone_available;
    document.getElementById("archive-disabled-guide").classList.toggle("hidden", isAvailable);
    document.getElementById("archive-main-content").classList.toggle("hidden", !isAvailable);
    if (!isAvailable) return;
  } catch (e) {
    // 조용히 무시하고 본문 계속 로드 시도
  }

  await loadArchiveTargetWebtoonOptions();
  renderFolderPicker("archive-target-folder-picker", (path, destType) => {
    archiveSelectedTargetPath = path;
    archiveSelectedTargetDestType = destType;
  });
  renderFolderPicker("archive-default-folder-picker", (path, destType) => {
    archiveSelectedDefaultPath = path;
    archiveSelectedDefaultDestType = destType;
  });
  renderFolderPicker(
    "archive-folder-target-source-picker",
    (path, destType) => {
      archiveSelectedFolderTargetSourcePath = path;
      archiveSelectedFolderTargetSourceType = destType;
    },
    "",
    { skipExistingCheck: true }
  );
  renderFolderPicker("archive-folder-target-dest-picker", (path, destType) => {
    archiveSelectedFolderTargetDestPath = path;
    archiveSelectedFolderTargetDestType = destType;
  });
  // 일괄 이동은 "이미 파일이 있는 폴더"를 다루는 게 목적이므로, 대상 지정용
  // 선택기와 달리 "이미 파일 있음" 확인 절차를 건너뛴다(skipExistingCheck).
  // 원본/목적지가 로컬/원격 어느 조합이든(로컬-로컬, 로컬-원격, 원격-로컬,
  // 원격-원격) 지원해야 하므로 destType/localRoot도 각각 따로 기억해둔다.
  // localRoots: ["archive","download"] — 이미 완결됐는데 구독 안 해서 자동
  // 아카이빙 대상엔 못 올리는 웹툰처럼, 다운로드 폴더에 있는 걸 그대로 보관
  // 폴더로 옮기고 싶을 때 DOWNLOAD_ROOT도 원본으로 고를 수 있게 하기 위함.
  renderFolderPicker(
    "bulk-move-source-picker",
    (path, destType, localRoot) => {
      archiveSelectedBulkSourcePath = path;
      archiveSelectedBulkSourceType = destType;
      archiveSelectedBulkSourceLocalRoot = localRoot || "archive";
      updateBulkMovePresetPreview();
    },
    "",
    { skipExistingCheck: true, localRoots: kakaoWebtoonsEnabled ? ["archive", "download", "kakao_download"] : ["archive", "download"] }
  );
  renderFolderPicker(
    "bulk-move-dest-picker",
    (path, destType, localRoot) => {
      archiveSelectedBulkDestPath = path;
      archiveSelectedBulkDestType = destType;
      archiveSelectedBulkDestLocalRoot = localRoot || "archive";
    },
    "",
    { skipExistingCheck: true, localRoots: kakaoWebtoonsEnabled ? ["archive", "download", "kakao_download"] : ["archive", "download"] }
  );
  await loadFilenamePresets();
  await loadArchiveTargetList();
  await loadArchiveSettings();
  await resumeBulkMoveStatusIfRunning(); // 탭을 나갔다 들어와도 실행 중이던 일괄이동을 이어서 보여줌
}

// 웹툰 유형 아카이빙 대상의 표시 이름 — 카카오페이지 작품은 "[카카오]"를 붙인다(대상 id는 "kakao_<시리즈 번호>")
function archiveTargetLabel(t) {
  return t.platform === "kakao" ? `[카카오] ${t.title_name}` : t.title_name;
}

async function loadArchiveTargetWebtoonOptions() {
  const select = document.getElementById("archive-target-webtoon-select");
  try {
    const [webtoons, kakaoWebtoons, targets] = await Promise.all([
      apiCall("/api/webtoons?status=active"),
      // 구독 중인 카카오페이지 작품도 등록할 수 있다(카카오웹툰 관리를 켰을 때). 조회가 실패해도 네이버 목록은 그대로 보여준다.
      kakaoWebtoonsEnabled ? apiCall("/api/kakao-webtoons?status=active").catch(() => []) : Promise.resolve([]),
      apiCall("/api/archive/targets"),
    ]);
    const registeredIds = new Set(targets.map((t) => t.title_id));
    select.innerHTML = "";
    const addOption = (value, label) => {
      if (registeredIds.has(value)) return; // 이미 등록된 웹툰은 다시 고를 필요가 없음
      const opt = document.createElement("option");
      opt.value = value;
      opt.textContent = label;
      select.appendChild(opt);
    };
    for (const w of webtoons) addOption(w.title_id, kakaoWebtoonsEnabled ? `[네이버] ${w.title}` : w.title);
    for (const w of kakaoWebtoons) addOption(`kakao_${w.title_id}`, `[카카오] ${w.title}`);
    if (select.options.length === 0) {
      select.innerHTML = '<option value="">등록 가능한 웹툰이 없습니다</option>';
    }
  } catch (e) {
    select.innerHTML = `<option>${escapeHtml(e.message)}</option>`;
  }
}
