// 아카이빙: 대상 목록(웹툰 + 폴더)과 이력
// (index.html에서 파일 이름 순서대로 로드된다 — 클래식 스크립트라 최상위 선언은 전역으로 공유된다)
// ── 아카이빙 대상 목록 (웹툰 + 폴더) ────────────────────────

function updateArchiveTargetBulkBar() {
  const bar = document.getElementById("archive-target-bulk-bar");
  const count = archiveTargetSelectedIds.size;
  bar.classList.toggle("hidden", count === 0);
  document.getElementById("archive-target-bulk-count").textContent = `${count}개 선택됨`;
}

document.getElementById("btn-apply-preset-to-selected").addEventListener("click", async () => {
  const presetValue = document.getElementById("archive-target-bulk-preset-select").value;
  const presetId = presetValue ? Number(presetValue) : null;
  try {
    await apiCall("/api/archive/targets/apply-preset", {
      method: "POST",
      body: JSON.stringify({ target_ids: [...archiveTargetSelectedIds], preset_id: presetId }),
    });
    archiveTargetSelectedIds = new Set();
    updateArchiveTargetBulkBar();
    loadArchiveTargetList();
  } catch (e) {
    alert(e.message);
  }
});

// 초성 버튼 — 고른 초성("" = 전체). 대상이 있는 초성의 버튼만 보여 주고, 고른 초성의 대상이 모두 사라지면 전체로 돌아간다.
let archiveTargetInitialFilter = "";

function renderArchiveTargetInitialBar(targets) {
  archiveTargetInitialFilter = renderInitialFilterBar(
    document.getElementById("archive-target-initial-bar"), targets.map((t) => t.title_name), archiveTargetInitialFilter,
    (group) => { archiveTargetInitialFilter = group; loadArchiveTargetList(); },
  );
}

async function loadArchiveTargetList() {
  const container = document.getElementById("archive-target-list");
  try {
    const allTargets = await apiCall("/api/archive/targets");
    container.innerHTML = "";
    renderArchiveTargetInitialBar(allTargets);
    if (allTargets.length === 0) {
      container.innerHTML = '<p class="chip-empty-message">지정된 아카이빙 대상이 없습니다.</p>';
      updateArchiveTargetBulkBar();
      return;
    }
    // 전체는 서버 순서(최근 등록순) 그대로, 초성을 고르면 그 초성의 대상만 이름순으로
    const targets = archiveTargetInitialFilter
      ? allTargets.filter((t) => nameInitialGroup(t.title_name) === archiveTargetInitialFilter).sort((a, b) => compareNames(a.title_name, b.title_name))
      : allTargets;
    for (const t of targets) {
      const entry = document.createElement("div");
      entry.className = "job-history-entry";
      const summary = document.createElement("div");
      summary.className = "job-history-summary archive-target-row";

      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = archiveTargetSelectedIds.has(t.title_id);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked) archiveTargetSelectedIds.add(t.title_id);
        else archiveTargetSelectedIds.delete(t.title_id);
        updateArchiveTargetBulkBar();
      });
      summary.appendChild(checkbox);

      const typeIcon = document.createElement("span");
      typeIcon.textContent = t.source_type === "folder" ? "📁" : "📖";
      summary.appendChild(typeIcon);

      const nameSpan = document.createElement("span");
      nameSpan.className = "job-history-name";
      nameSpan.textContent = archiveTargetLabel(t);
      summary.appendChild(nameSpan);

      const locationSpan = document.createElement("span");
      locationSpan.className = "job-history-time";
      const sourceLabel = t.source_type === "folder" ? `${t.source_dest_type === "rclone" ? "☁️" : "💾"} ${t.source_path} → ` : "";
      locationSpan.textContent = `${sourceLabel}${t.dest_type === "rclone" ? "☁️ " : "💾 "}${t.dest_base_path}`;
      summary.appendChild(locationSpan);

      const presetBadge = document.createElement("span");
      presetBadge.className = "archive-target-preset-badge";
      presetBadge.textContent = t.filename_template_preset_name || "기본";
      summary.appendChild(presetBadge);

      const statusBadge = document.createElement("span");
      statusBadge.className = "badge";
      statusBadge.textContent = t.enabled ? "사용중" : "꺼짐";
      summary.appendChild(statusBadge);

      const toggleBtn = makeButton(t.enabled ? "끄기" : "켜기", async (ev) => {
        ev.stopPropagation();
        await apiCall(`/api/archive/targets/${encodeURIComponent(t.title_id)}/${t.enabled ? "disable" : "enable"}`, { method: "POST" });
        loadArchiveTargetList();
        loadArchiveManualSelectList();
        loadArchiveTargetWebtoonOptions();
      });
      toggleBtn.className = "job-history-delete-btn";
      const deleteBtn = makeButton("삭제", async (ev) => {
        ev.stopPropagation();
        await apiCall(`/api/archive/targets/${encodeURIComponent(t.title_id)}`, { method: "DELETE" });
        archiveTargetSelectedIds.delete(t.title_id);
        loadArchiveTargetList();
        loadArchiveManualSelectList();
        loadArchiveTargetWebtoonOptions();
      });
      deleteBtn.className = "job-history-delete-btn";
      const editBtn = makeButton("수정", (ev) => {
        ev.stopPropagation();
        enterArchiveTargetEditMode(t);
      });
      editBtn.className = "job-history-delete-btn";
      summary.appendChild(editBtn);
      summary.appendChild(toggleBtn);
      summary.appendChild(deleteBtn);
      entry.appendChild(summary);
      container.appendChild(entry);
    }
    updateArchiveTargetBulkBar();
  } catch (e) {
    container.innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
  }
}

document.getElementById("btn-add-archive-target").addEventListener("click", async () => {
  const resultEl = document.getElementById("archive-target-add-result");
  const titleId = archiveEditingTitleId || document.getElementById("archive-target-webtoon-select").value;
  if (!titleId) return;
  if (!archiveSelectedTargetPath) {
    resultEl.textContent = "폴더를 먼저 선택하세요.";
    return;
  }
  resultEl.textContent = "";
  const presetValue = document.getElementById("archive-target-webtoon-preset-select").value;
  try {
    await apiCall("/api/archive/targets", {
      method: "POST",
      body: JSON.stringify({
        title_id: titleId, dest_base_path: archiveSelectedTargetPath, dest_type: archiveSelectedTargetDestType,
        filename_template_preset_id: presetValue ? Number(presetValue) : null,
      }),
    });
    resultEl.style.color = "";
    resultEl.textContent = archiveEditingTitleId ? "수정했습니다." : "등록했습니다.";
    exitArchiveTargetEditMode();
    loadArchiveTargetList();
    loadArchiveManualSelectList();
    loadArchiveTargetWebtoonOptions();
  } catch (e) {
    resultEl.textContent = e.message;
  }
});

document.getElementById("btn-add-folder-archive-target").addEventListener("click", async () => {
  const resultEl = document.getElementById("archive-folder-target-add-result");
  if (!archiveSelectedFolderTargetSourcePath) {
    resultEl.textContent = "원본 폴더를 먼저 선택하세요.";
    return;
  }
  if (!archiveSelectedFolderTargetDestPath) {
    resultEl.textContent = "보관할 폴더를 먼저 선택하세요.";
    return;
  }
  resultEl.textContent = "";
  const presetValue = document.getElementById("archive-folder-target-preset-select").value;
  const payload = {
    display_name: document.getElementById("archive-folder-target-display-name").value.trim(),
    source_dest_type: archiveSelectedFolderTargetSourceType,
    source_path: archiveSelectedFolderTargetSourcePath,
    dest_base_path: archiveSelectedFolderTargetDestPath,
    dest_type: archiveSelectedFolderTargetDestType,
    filename_template_preset_id: presetValue ? Number(presetValue) : null,
  };
  try {
    if (archiveEditingFolderTargetId) {
      await apiCall(`/api/archive/folder-targets/${archiveEditingFolderTargetId}`, { method: "POST", body: JSON.stringify(payload) });
      resultEl.textContent = "수정했습니다.";
    } else {
      await apiCall("/api/archive/folder-targets", { method: "POST", body: JSON.stringify(payload) });
      resultEl.textContent = "등록했습니다.";
    }
    resultEl.style.color = "";
    exitFolderArchiveTargetEditMode();
    loadArchiveTargetList();
    loadArchiveManualSelectList();
    loadArchiveTemplatePreviewTitleList();
  } catch (e) {
    resultEl.textContent = e.message;
  }
});

async function loadArchiveSettings() {
  try {
    const data = await getArchiveSettingsCached();
    setArchiveConflictPolicy(data.conflict_policy);
    archiveGlobalFilenameTemplate = data.filename_template || "";
    document.getElementById("archive-filename-template").value = archiveGlobalFilenameTemplate;
    await loadArchiveTemplatePreviewTitleList();
    renderFolderPicker(
      "archive-filename-template-preview-folder-picker",
      (path, destType) => {
        archivePreviewFolderPath = path;
        archivePreviewFolderDestType = destType;
        updateArchiveFilenameTemplatePreview();
      },
      "",
      { skipExistingCheck: true }
    );
    updateArchiveFilenameTemplatePreview();
  } catch (e) {
    // 조용히 무시
  }
}

// 서버에 있는 실제 웹툰/폴더 대상의 실제 zip 파일 하나로 미리보기한다 — 예시 값보다
// 훨씬 신뢰도 높은 미리보기라서, 하드코딩된 샘플 값 방식을 대체한다.
let archiveTemplatePreviewDebounceTimer = null;

async function loadArchiveTemplatePreviewTitleList() {
  const select = document.getElementById("archive-filename-template-preview-title");
  try {
    const webtoons = await apiCall("/api/webtoons?status=active");
    const previousValue = select.value;
    select.innerHTML = "";
    if (webtoons.length === 0) {
      select.innerHTML = '<option value="">구독 중인 웹툰이 없습니다</option>';
      return;
    }
    for (const wt of webtoons) {
      const opt = document.createElement("option");
      opt.value = wt.title_id;
      opt.textContent = wt.title;
      select.appendChild(opt);
    }
    if (previousValue && [...select.options].some((o) => o.value === previousValue)) {
      select.value = previousValue;
    }
  } catch (e) {
    select.innerHTML = '<option value="">목록을 불러오지 못했습니다</option>';
  }
}

let archivePreviewType = "webtoon";
let archivePreviewFolderPath = "";
let archivePreviewFolderDestType = "local";

document.querySelectorAll(".archive-preview-type-tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    archivePreviewType = btn.dataset.type;
    document.querySelectorAll(".archive-preview-type-tab").forEach((b) => b.classList.toggle("active", b === btn));
    document.getElementById("archive-filename-template-preview-title").classList.toggle("hidden", archivePreviewType !== "webtoon");
    document.getElementById("archive-filename-template-preview-folder-picker").classList.toggle("hidden", archivePreviewType !== "folder");
    updateArchiveFilenameTemplatePreview();
  });
});

async function updateArchiveFilenameTemplatePreview() {
  const template = document.getElementById("archive-filename-template").value;
  const previewEl = document.getElementById("archive-filename-template-preview");
  let payload;
  if (archivePreviewType === "folder") {
    if (!archivePreviewFolderPath) {
      previewEl.textContent = "미리보기할 폴더를 선택하세요.";
      return;
    }
    payload = { source_type: "folder", source_dest_type: archivePreviewFolderDestType, source_path: archivePreviewFolderPath, template };
  } else {
    const titleId = document.getElementById("archive-filename-template-preview-title").value;
    if (!titleId) {
      previewEl.textContent = "미리보기할 웹툰을 선택하세요.";
      return;
    }
    payload = { source_type: "webtoon", title_id: titleId, template };
  }
  previewEl.textContent = "확인 중...";
  try {
    const result = await apiCall("/api/archive/preview-filename", { method: "POST", body: JSON.stringify(payload) });
    if (!result.original_filename) {
      previewEl.textContent = result.message;
    } else if (result.rendered_filename) {
      previewEl.textContent = `${result.original_filename}  →  ${result.rendered_filename}`;
    } else {
      previewEl.textContent = `${result.original_filename} (${result.message})`;
    }
  } catch (e) {
    previewEl.textContent = e.message;
  }
}

function scheduleArchiveFilenameTemplatePreview() {
  clearTimeout(archiveTemplatePreviewDebounceTimer);
  archiveTemplatePreviewDebounceTimer = setTimeout(updateArchiveFilenameTemplatePreview, 400);
}

document.getElementById("archive-filename-template").addEventListener("input", scheduleArchiveFilenameTemplatePreview);
document.getElementById("archive-filename-template-preview-title").addEventListener("change", updateArchiveFilenameTemplatePreview);

document.querySelectorAll("#archive-filename-template-tokens .token-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const input = document.getElementById("archive-filename-template");
    const token = btn.dataset.token;
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    input.value = input.value.slice(0, start) + token + input.value.slice(end);
    input.focus();
    input.selectionStart = input.selectionEnd = start + token.length;
    updateArchiveFilenameTemplatePreview();
  });
});

// 같은 이름 파일 처리 저장(이 항목만)
document.getElementById("btn-save-archive-conflict").addEventListener("click", async () => {
  const resultEl = document.getElementById("archive-conflict-save-result");
  resultEl.textContent = "";
  try {
    await saveArchiveSettings({ conflict_policy: getArchiveConflictPolicy() });
    resultEl.style.color = "";
    resultEl.textContent = "저장했습니다.";
  } catch (e) {
    resultEl.textContent = e.message;
  }
});

// 수동 실행 목록의 초성 버튼 — 고른 초성("" = 전체). 거른 것은 숨기기만 하므로 체크는 그대로이고 "지금 이동"에는 숨겨진 체크도 들어간다(그래서 선택 개수를 보여 준다).
let archiveManualInitialFilter = "";

function applyArchiveManualFilter() {
  const container = document.getElementById("archive-manual-select-list");
  const labels = [...container.querySelectorAll("label")];
  archiveManualInitialFilter = renderInitialFilterBar(
    document.getElementById("archive-manual-initial-bar"), labels.map((l) => l.dataset.name), archiveManualInitialFilter,
    (group) => { archiveManualInitialFilter = group; applyArchiveManualFilter(); },
  );
  for (const label of labels) label.hidden = !!archiveManualInitialFilter && nameInitialGroup(label.dataset.name) !== archiveManualInitialFilter;
  updateArchiveManualSelectedCount();
}

function updateArchiveManualSelectedCount() {
  const checked = [...document.querySelectorAll("#archive-manual-select-list input:checked")];
  const hiddenCount = checked.filter((input) => input.closest("label").hidden).length;
  document.getElementById("archive-manual-selected-count").textContent =
    checked.length > 0 ? `선택 ${checked.length}개${hiddenCount ? ` (보이는 목록 밖 ${hiddenCount}개 포함)` : ""}`
      : document.getElementById("archive-manual-full-move-toggle").checked ? "완결 처리로 이동할 웹툰을 먼저 선택하세요" // 완결 처리는 선택 없이는 실행되지 않는다
      : archiveManualInitialFilter ? "선택 없음 — 지금 이동은 전체 대상에 적용됩니다" // 체크가 없으면 전체 실행(기존 동작) — 초성으로 걸러 보는 중에 보이는 것만 옮겨진다고 오해하지 않게
      : "";
}

async function loadArchiveManualSelectList(preserveChecked = false) {
  const container = document.getElementById("archive-manual-select-list");
  // 목록을 다시 그려도 지금 체크해 둔 것(남아 있는 웹툰)은 그대로 체크해 둔다 — 완결 처리가 끝난 뒤 갱신할 때 쓴다
  const previouslyChecked = preserveChecked ? new Set(Array.from(container.querySelectorAll("input:checked")).map((el) => el.value)) : null;
  try {
    const targets = await apiCall("/api/archive/targets");
    container.innerHTML = "";
    const enabled = targets.filter((t) => t.enabled).sort((a, b) => compareNames(a.title_name, b.title_name));  // 이름(가나다) 순 — 서버는 최근 등록순으로 준다
    if (enabled.length === 0) {
      container.innerHTML = '<p class="chip-empty-message">지정된 대상이 없습니다.</p>';
      applyArchiveManualFilter();
      return;
    }
    for (const t of enabled) {
      const label = document.createElement("label");
      label.className = "chip chip-available";
      label.dataset.name = t.title_name;
      label.innerHTML = `<input type="checkbox" value="${escapeHtml(t.title_id)}" style="margin-right:6px;" />${escapeHtml(t.title_name)}`;
      const input = label.querySelector("input");
      if (previouslyChecked && previouslyChecked.has(t.title_id)) input.checked = true;
      input.addEventListener("change", updateArchiveManualSelectedCount);
      container.appendChild(label);
    }
    applyArchiveManualFilter();
  } catch (e) {
    container.innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
    applyArchiveManualFilter(); // 체크박스가 사라졌으니 초성 버튼 줄과 선택 개수도 함께 지운다
  }
}

document.getElementById("archive-manual-full-move-toggle").addEventListener("change", (e) => {
  updateArchiveManualSelectedCount(); // 안내 문구가 완결 처리 여부에 따라 달라진다
  document.getElementById("archive-manual-full-move-warning").classList.toggle("hidden", !e.target.checked);
});

document.getElementById("btn-run-archive-now").addEventListener("click", async () => {
  const checked = Array.from(document.querySelectorAll("#archive-manual-select-list input:checked")).map((el) => el.value);
  const fullMove = document.getElementById("archive-manual-full-move-toggle").checked;
  if (fullMove) {
    if (checked.length === 0) {
      alert("완결 처리로 이동할 웹툰을 먼저 선택하세요.");
      return;
    }
    // 체크박스 자체가 1차 경고이고, 이 확인창이 실행 직전 마지막 재확인이다 —
    // 되돌릴 수 없는 작업(폴더 삭제까지 포함)이라 두 단계로 막는다.
    const proceed = confirm(
      `선택한 웹툰 ${checked.length}개를 완결 처리로 이동합니다.\n마지막 파일까지 전부 옮기고, 다운로드 폴더가 비면 삭제됩니다.\n문제없이 끝나면 이 웹툰의 아카이빙 대상에서도 삭제됩니다.\n되돌릴 수 없습니다. 계속할까요?`
    );
    if (!proceed) return;
  }
  const btn = document.getElementById("btn-run-archive-now");
  btn.disabled = true;
  try {
    await apiCall("/api/archive/run", { method: "POST", body: JSON.stringify({ title_ids: checked, full_move: fullMove }) });
    archiveRunFullMove = fullMove;
    archiveWasRunning = true;
    startArchiveJobPolling();
  } catch (e) {
    btn.disabled = false;
    alert(e.message);
    await resumeArchiveJobStatusIfRunning(); // 정기 실행이 먼저 돌고 있어서 거절당한 경우 — 화면도 정기 실행 중 상태(안내 한 줄, 이동 잠금)로 바꾼다
  }
});

// 실행 중일 때만 "중단" 버튼을 보인다 — 누르면 확인한 뒤 중단을 요청한다(지금 옮기는 파일은 끝까지 옮긴 뒤 멈춘다). 요청한 뒤에는 끝날 때까지 다시 누르지 못하게 "요청됨"으로 둔다.
function updateArchiveCancelButton(running) {
  const btn = document.getElementById("btn-cancel-archive");
  btn.classList.toggle("hidden", !running);
  if (!running) {
    btn.disabled = false;
    btn.textContent = "중단"; // 다음 실행은 처음 상태로
  }
}

document.getElementById("btn-cancel-archive").addEventListener("click", async () => {
  if (!confirm("실행 중인 아카이빙을 중단할까요?\n지금 옮기는 파일은 끝까지 옮긴 뒤 멈추고, 이미 옮긴 파일은 그대로입니다. 남은 파일은 다음 실행에서 옮깁니다.")) return;
  const btn = document.getElementById("btn-cancel-archive");
  btn.disabled = true;
  try {
    const result = await apiCall("/api/archive/cancel", { method: "POST" });
    if (result.status === "idle") {
      alert("실행 중이 아닙니다.");
      await refreshArchiveJobStatus();
      return;
    }
    btn.textContent = "중단 요청됨 — 파일 하나가 끝나면 멈춥니다";
  } catch (e) {
    btn.disabled = false;
    alert(e.message);
  }
});

// 수동 실행 화면의 아카이빙 칸 — 수동 실행("지금 이동", 서버의 archive_manual 칸)의 결과와 로그만 보여 준다.
// 정기 아카이빙(archive 칸)은 로그를 섞지 않고, 실행 중일 때만 안내 한 줄과 "지금 이동" 잠금으로 나타난다(둘이 동시에 돌지 않게). 정기 실행의 기록은 이력 탭의 통합 이력에서 본다.
function renderArchiveManualState(manual, scheduledRunning) {
  applyJobBadge(document.getElementById("archive-status-badge"), manual.status);
  renderJobLog("archive", manual.log || []);
  document.getElementById("archive-scheduled-note").classList.toggle("hidden", !scheduledRunning);
  document.getElementById("btn-run-archive-now").disabled = manual.status === "running" || scheduledRunning;
  updateArchiveCancelButton(manual.status === "running"); // 중단 버튼은 이 화면에서 시작한 수동 실행에만 — 정기 실행은 이 화면이 다루지 않는다
}

async function refreshArchiveJobStatus() {
  let statuses;
  try {
    statuses = await apiCall("/api/jobs/status");
  } catch (e) {
    return;
  }
  const manual = statuses.archive_manual;
  if (!manual) return;
  const scheduledRunning = statuses.archive?.status === "running";
  renderArchiveManualState(manual, scheduledRunning);
  if (manual.status === "running") {
    archiveWasRunning = true;
  } else if (!scheduledRunning) { // 정기 실행이 도는 동안은 끝나서 "지금 이동"이 풀릴 때까지 계속 확인한다
    stopArchiveJobPolling();
    if (archiveWasRunning) {
      archiveWasRunning = false;
      await onArchiveJobFinished(manual.status);
    }
  }
}

// 실행 중이던 아카이빙이 끝난 직후 한 번만 부른다.
// 완결 처리로 이동한 웹툰은 문제없이 끝나면 아카이빙 대상 설정이 삭제된다 — 새로고침하면 사라지지만 그러면 진행 로그도 같이 사라져서
// "성공했다는데 목록엔 그대로"라 헷갈렸다. 로그는 그대로 두고 목록만 서버 기준으로 다시 그린다(남은 항목의 체크는 유지).
// 성공으로 끝났으면 "완결 처리로 이동" 체크도 풀어서 다음 실행에 실수로 이어지지 않게 한다(실패로 끝나면 다시 시도하기 쉽게 그대로 둔다).
// archiveRunFullMove: true/false = 이 화면에서 시작한 실행의 종류, null = 화면을 다시 열어 이어서 본 실행(종류를 모르니 목록만 갱신).
async function onArchiveJobFinished(status) {
  const kind = archiveRunFullMove;
  archiveRunFullMove = false;
  if (kind === false) return; // 일반 수동 이동은 대상이 그대로라 다시 읽을 필요가 없다
  if (kind === true && status === "success") {
    document.getElementById("archive-manual-full-move-toggle").checked = false;
    document.getElementById("archive-manual-full-move-warning").classList.add("hidden");
  }
  await Promise.all([loadArchiveManualSelectList(true), loadArchiveTargetList(), loadArchiveTargetWebtoonOptions()]);
}

// 탭을 새로 열었을 때는, 마침 실행 중인 게 있으면 그 진행 상황을 이어서 보여주고,
// 실행 중이 아니면 마지막 실행의 결과와 로그를 그대로 보여준다(서버가 재시작돼도 실행 이력에서 복원된다) — 지난 실행이 실패했는지 바로 알 수 있게.
// 다음 실행을 시작하면 지워진다. 한 번도 실행한 적이 없으면(상태 idle) 빈 상태.
async function resumeArchiveJobStatusIfRunning() {
  let statuses;
  try {
    statuses = await apiCall("/api/jobs/status");
  } catch (e) {
    return;
  }
  const manual = statuses.archive_manual;
  if (!manual) return;
  const scheduledRunning = statuses.archive?.status === "running";
  renderArchiveManualState(manual, scheduledRunning);
  if (manual.status === "running") {
    archiveWasRunning = true;
    archiveRunFullMove = null; // 이 화면이 시작한 실행이 아니라서 종류를 모른다 — 끝나면 목록만 갱신
    startArchiveJobPolling();
  } else if (scheduledRunning) {
    startArchiveJobPolling(); // 정기 실행이 끝나면 안내가 사라지고 "지금 이동"이 풀리도록 계속 확인한다
  }
}

let archiveJobPollTimer = null;
let archiveRunFullMove = false;
let archiveWasRunning = false;

function startArchiveJobPolling() {
  stopArchiveJobPolling();
  refreshArchiveJobStatus();
  archiveJobPollTimer = setInterval(refreshArchiveJobStatus, 2000);
}

function stopArchiveJobPolling() {
  if (archiveJobPollTimer) {
    clearInterval(archiveJobPollTimer);
    archiveJobPollTimer = null;
  }
}

async function resumeBulkMoveStatusIfRunning() {
  try {
    const statuses = await apiCall("/api/jobs/status");
    const s = statuses.bulk_move;
    if (!s) return;
    if (s.status === "running") {
      // 마침 실행 중이면 그 진행 상황을 이어서 보여준다.
      applyJobBadge(document.getElementById("bulk-move-status-badge"), s.status);
      renderJobLog("bulk_move", s.log || []);
      document.getElementById("btn-run-bulk-move").disabled = true;
      startBulkMoveJobPolling();
    } else {
      // 실행 중이 아니면(완료/오류/유휴) 이전 실행 로그는 다시 보여주지 않고
      // 빈 상태로 둔다 — 브라우저/탭을 닫았다 열면 초기화되어야 한다는 요청 반영.
      // 실제 이동 이력 자체는 "이력" 탭의 아카이빙 이력에 그대로 남아있다.
      applyJobBadge(document.getElementById("bulk-move-status-badge"), "idle");
      renderJobLog("bulk_move", []);
      document.getElementById("btn-run-bulk-move").disabled = false;
    }
  } catch (e) {
    // 조용히 무시 — 탭 진입 자체를 막을 정도는 아님
  }
}

async function updateBulkMovePresetPreview() {
  const previewEl = document.getElementById("bulk-move-preset-preview");
  const presetId = document.getElementById("bulk-move-preset-select").value;
  if (!presetId) {
    previewEl.textContent = "";
    return;
  }
  if (!archiveSelectedBulkSourcePath) {
    previewEl.textContent = "미리보기하려면 원본 폴더를 먼저 선택하세요.";
    return;
  }
  const preset = filenamePresetsCache.find((p) => String(p.id) === String(presetId));
  previewEl.textContent = "확인 중...";
  try {
    const payload =
      archiveSelectedBulkSourceType === "local"
        ? {
            source_type: "folder", source_dest_type: "local",
            source_local_root: archiveSelectedBulkSourceLocalRoot, source_path: archiveSelectedBulkSourcePath,
            template: preset.template,
          }
        : { source_type: "folder", source_dest_type: "rclone", source_path: archiveSelectedBulkSourcePath, template: preset.template };
    const result = await apiCall("/api/archive/preview-filename", { method: "POST", body: JSON.stringify(payload) });
    if (!result.original_filename) {
      previewEl.textContent = result.message;
    } else if (result.rendered_filename) {
      previewEl.textContent = `미리보기: ${result.original_filename}  →  ${result.rendered_filename}`;
    } else {
      previewEl.textContent = `${result.original_filename} (${result.message})`;
    }
  } catch (e) {
    previewEl.textContent = e.message;
  }
}

document.getElementById("bulk-move-preset-select").addEventListener("change", updateBulkMovePresetPreview);

document.getElementById("btn-run-bulk-move").addEventListener("click", async () => {
  const resultEl = document.getElementById("bulk-move-result");
  const btn = document.getElementById("btn-run-bulk-move");
  resultEl.textContent = "";
  if (!archiveSelectedBulkSourcePath || !archiveSelectedBulkDestPath) {
    resultEl.textContent = "원본/목적지 폴더를 모두 선택하세요.";
    return;
  }
  btn.disabled = true;
  try {
    await apiCall("/api/archive/bulk-move", {
      method: "POST",
      body: JSON.stringify({
        source_type: archiveSelectedBulkSourceType,
        source_path: archiveSelectedBulkSourcePath,
        source_local_root: archiveSelectedBulkSourceLocalRoot,
        dest_type: archiveSelectedBulkDestType,
        dest_path: archiveSelectedBulkDestPath,
        dest_local_root: archiveSelectedBulkDestLocalRoot,
        filename_template_preset_id: document.getElementById("bulk-move-preset-select").value
          ? Number(document.getElementById("bulk-move-preset-select").value)
          : null,
        regenerate_kakao_cover: document.getElementById("bulk-move-kakao-cover-toggle").checked,
      }),
    });
    // 파일 개수가 많으면 수 분 걸릴 수 있어서, 응답을 기다리지 않고 바로
    // 진행상황 폴링을 시작한다 — 끝나면(refreshBulkMoveJobStatus 안에서) 버튼을
    // 다시 켜고 이력을 새로고침한다.
    startBulkMoveJobPolling();
  } catch (e) {
    resultEl.textContent = e.message;
    btn.disabled = false;
  }
});

let bulkMoveJobPollTimer = null;

function startBulkMoveJobPolling() {
  stopBulkMoveJobPolling();
  refreshBulkMoveJobStatus();
  bulkMoveJobPollTimer = setInterval(refreshBulkMoveJobStatus, 1500);
}

function stopBulkMoveJobPolling() {
  if (bulkMoveJobPollTimer) {
    clearInterval(bulkMoveJobPollTimer);
    bulkMoveJobPollTimer = null;
  }
}

async function refreshBulkMoveJobStatus() {
  let statuses;
  try {
    statuses = await apiCall("/api/jobs/status");
  } catch (e) {
    return;
  }
  const s = statuses.bulk_move;
  if (!s) return;
  applyJobBadge(document.getElementById("bulk-move-status-badge"), s.status);
  renderJobLog("bulk_move", s.log || []);
  if (s.status !== "running") {
    stopBulkMoveJobPolling();
    document.getElementById("btn-run-bulk-move").disabled = false;
    const resultEl = document.getElementById("bulk-move-result");
    resultEl.textContent = s.status === "success" ? "이동 완료했습니다." : "이동 중 오류가 발생했습니다 (아래 로그 확인).";
    loadArchiveHistory(1);
  }
}

let archiveHistoryRequest = 0;  // 늦게 도착한 이전 요청의 결과는 버린다

function archiveHistoryFilters() {
  const params = new URLSearchParams();
  const values = {
    status: document.getElementById("archive-history-status").value,
    search: document.getElementById("archive-history-search").value.trim(),
    date_from: document.getElementById("archive-history-date-from").value,
    date_to: document.getElementById("archive-history-date-to").value,
  };
  for (const [key, value] of Object.entries(values)) if (value) params.set(key, value);
  return params;
}

// 한국 날짜(YYYY-MM-DD) — daysAgo일 전. 아카이빙 이력의 날짜는 모두 한국 시간 기준이다.
function koreanDate(daysAgo = 0) {
  return new Date(Date.now() - daysAgo * 86400000).toLocaleDateString("en-CA", { timeZone: "Asia/Seoul" });
}

// 날짜를 고를 수 있는 범위를 정하는 두 값 — 보관 기간 설정과, 아직 남아 있는 가장 오래된 기록(정리는 정기 아카이빙 때만 돈다).
let archiveHistoryRetentionDays = 0;
let archiveHistoryOldestDate = null;

// 달력에서는 보관 기간 안의 날짜부터 오늘까지만 고르게 하되, 아직 정리되지 않은 더 오래된 기록이 있으면 그 날짜부터 고를 수 있다.
// 이미 고른 날짜가 범위보다 이르면 범위 안으로 옮긴다. 돌려주는 값: 옮겼는지(목록을 다시 불러와야 하는지).
function applyArchiveHistoryDateLimits() {
  const days = archiveHistoryRetentionDays;
  const cutoff = days > 0 ? koreanDate(days) : "";
  const earliest = cutoff && archiveHistoryOldestDate && archiveHistoryOldestDate < cutoff ? archiveHistoryOldestDate : cutoff;
  let moved = false;
  for (const id of ["archive-history-date-from", "archive-history-date-to"]) {
    const input = document.getElementById(id);
    input.min = earliest;
    input.max = koreanDate();
    if (input.value && earliest && input.value < earliest && input !== document.activeElement) {  // 입력 중인 칸은 벗어날 때 맞춘다
      input.value = earliest;
      moved = true;
    }
  }
  const hint = document.getElementById("archive-history-date-hint");
  hint.classList.toggle("hidden", !cutoff);
  hint.textContent = cutoff ? `보관 기간 ${days}일: ${cutoff} 이전 기록은 정기 아카이빙 때 정리됩니다` : "";
  return moved;
}

function setArchiveHistoryDates(from, to) {
  document.getElementById("archive-history-date-from").value = from;
  document.getElementById("archive-history-date-to").value = to;
  loadArchiveHistory(1);
}

// date 입력은 키보드로 치는 중간값(일 "15"의 "1", 연도의 "0002")에도 change를 낸다. 그래서 입력 중에는 값을 고치지 않고,
// 기간이 뒤바뀐 동안은 조회만 건너뛴다. 범위와 시작·종료 맞추기는 칸을 벗어나거나 Enter를 누를 때 한다.
function onArchiveHistoryDateChange() {
  const from = document.getElementById("archive-history-date-from").value;
  const to = document.getElementById("archive-history-date-to").value;
  if (!(from && to && from > to)) loadArchiveHistory(1);
}

function settleArchiveHistoryDate(changed) {
  const from = document.getElementById("archive-history-date-from");
  const to = document.getElementById("archive-history-date-to");
  let moved = false;
  if (changed.value && changed.min && changed.value < changed.min) {
    changed.value = changed.min;
    moved = true;
  }
  if (from.value && to.value && from.value > to.value) {
    (changed === from ? to : from).value = changed.value;
    moved = true;
  }
  if (moved) loadArchiveHistory(1);
}

async function loadArchiveHistory(page) {
  loadArchiveHistoryRetentionDays();
  const listContainer = document.getElementById("archive-history-list");
  const request = ++archiveHistoryRequest;
  listContainer.innerHTML = "";
  try {
    const params = archiveHistoryFilters();
    const filtered = params.toString() !== "";
    params.set("page", String(page));
    const data = await apiCall(`/api/archive/history?${params.toString()}`);
    if (request !== archiveHistoryRequest) return;
    archiveHistoryOldestDate = data.oldest_date;
    applyArchiveHistoryDateLimits();
    if (data.items.length === 0) {
      listContainer.innerHTML = filtered ? "<p>조건에 맞는 기록이 없습니다.</p>" : "<p>기록이 없습니다.</p>";
    }
    for (const item of data.items) {
      const triggerLabel = { periodic: "주기적", manual: "수동", manual_finish: "수동완결", finish_unsubscribe: "완결자동", unsubscribed_all_read: "구독해제 완독", unsubscribed_finished: "구독해제 완결", bulk_move: "일괄이동" }[item.trigger_type] || item.trigger_type;
      const wrap = document.createElement("div");
      wrap.className = "job-history-entry";

      const summary = document.createElement("div");
      summary.className = "job-history-summary";
      const failed = item.status === "failed";
      summary.innerHTML = `
        <span class="job-history-name">${escapeHtml(item.title_name)}</span>
        <span class="job-history-time">${escapeHtml(item.file_name)} · ${escapeHtml(formatKoreanTime(item.archived_at))}</span>
        <span class="badge job-${failed ? "failed" : "success"}">${failed ? "실패" : "성공"}</span>
        <span class="badge">${escapeHtml(triggerLabel)}</span>
      `;
      const deleteBtn = makeButton("삭제", async (ev) => {
        ev.stopPropagation();
        await apiCall(`/api/archive/history/${item.id}`, { method: "DELETE" });
        loadArchiveHistory(page);
      });
      deleteBtn.className = "job-history-delete-btn";
      summary.appendChild(deleteBtn);
      wrap.appendChild(summary);
      if (failed && item.error_msg) {  // 실패한 줄은 사유 전문(원격/원본 바이트 수 등)을 바로 보여 준다
        const reason = document.createElement("div");
        reason.className = "archive-history-error log-error";
        reason.textContent = item.error_msg;
        wrap.appendChild(reason);
      }
      listContainer.appendChild(wrap);
    }
    renderArchiveHistoryPagination(data.page, data.total, data.page_size);
  } catch (e) {
    if (request !== archiveHistoryRequest) return;
    listContainer.innerHTML = `<p class="error">${escapeHtml(e.message)}</p>`;
  }
}

function renderArchiveHistoryPagination(page, total, pageSize) {
  const container = document.getElementById("archive-history-pagination");
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  container.innerHTML = "";
  if (totalPages <= 1) return;
  if (page > 1) container.appendChild(makeButton("이전", () => loadArchiveHistory(page - 1)));
  const label = document.createElement("span");
  label.textContent = ` ${page} / ${totalPages} `;
  container.appendChild(label);
  if (page < totalPages) container.appendChild(makeButton("다음", () => loadArchiveHistory(page + 1)));
}

document.getElementById("btn-refresh-archive-history").addEventListener("click", () => loadArchiveHistory(1));
document.getElementById("archive-history-status").addEventListener("change", () => loadArchiveHistory(1));
document.getElementById("archive-history-search").addEventListener("input", debounce(() => loadArchiveHistory(1), SEARCH_DEBOUNCE_MS));
for (const id of ["archive-history-date-from", "archive-history-date-to"]) {
  const input = document.getElementById(id);
  input.addEventListener("change", onArchiveHistoryDateChange);
  input.addEventListener("blur", () => settleArchiveHistoryDate(input));
  input.addEventListener("keydown", (event) => { if (event.key === "Enter") settleArchiveHistoryDate(input); });
}
document.getElementById("btn-archive-history-today").addEventListener("click", () => setArchiveHistoryDates(koreanDate(), koreanDate()));
document.getElementById("btn-archive-history-yesterday").addEventListener("click", () => setArchiveHistoryDates(koreanDate(1), koreanDate(1)));
document.getElementById("btn-archive-history-date-clear").addEventListener("click", () => setArchiveHistoryDates("", ""));

document.getElementById("btn-clear-archive-history").addEventListener("click", async () => {
  if (!confirm("아카이빙 이력을 전부 지웁니다 (실제로 옮겨진 파일은 그대로 유지됩니다). 계속할까요?")) return;
  await apiCall("/api/archive/history", { method: "DELETE" });
  loadArchiveHistory(1);
});

async function loadArchiveHistoryRetentionDays() {
  try {
    const data = await apiCall("/api/archive/history/retention-days");
    document.getElementById("archive-history-retention-days").value = data.retention_days || "";
    archiveHistoryRetentionDays = data.retention_days;
    applyArchiveHistoryDateLimits();
  } catch (e) {
    // 조용히 무시 — 핵심 목록 표시에 지장 없어야 함
  }
}

document.getElementById("btn-save-archive-history-retention").addEventListener("click", async () => {
  const resultEl = document.getElementById("archive-history-retention-result");
  resultEl.textContent = "";
  const input = document.getElementById("archive-history-retention-days");
  const days = Number(input.value) || 0;
  try {
    await apiCall("/api/archive/history/retention-days", {
      method: "POST",
      body: JSON.stringify({ retention_days: days }),
    });
    resultEl.style.color = "";
    resultEl.textContent = days > 0 ? "저장했습니다." : "자동삭제 껐습니다.";
    archiveHistoryRetentionDays = days;
    if (applyArchiveHistoryDateLimits()) loadArchiveHistory(1);
  } catch (e) {
    resultEl.textContent = e.message;
  }
});
