import {
  $,
  WELCOME_KEY,
  api,
  asDate,
  el,
  flash,
  formatFull,
  formatWhen,
  hooks,
  iconMarkup,
  store,
  targetName,
} from "./store.js";
import { resultPill } from "./home.js";

export function updateCredentialControls() {
  const locked = !store.state || store.credentialBusy || Boolean(store.state?.running) || store.healthCheckingAccount === store.activeAccountId;
  el.loginBtn.disabled = el.credentialImport.disabled = $("checkLoginBtn").disabled = locked;
  el.clearCred.disabled = locked || !store.state?.credential?.present;
  el.submitCredential.disabled = store.credentialBusy;
  el.credentialText.disabled = store.credentialBusy; el.credentialPickFile.disabled = store.credentialBusy;
  el.closeCredentialDialog.disabled = el.cancelCredentialDialog.disabled = store.credentialBusy;
  $("confirmClearCredential").disabled = $("cancelClearCredential").disabled = store.credentialBusy;
}

export function renderCredential() {
  const state = store.state;
  const credential = state.credential || { present: false };
  const checking = store.healthCheckingAccount === store.activeAccountId || state.running?.action === "health-check";
  const health = checking ? "checking" : credential.health || (credential.present ? "unchecked" : "missing");
  const labels = { valid: "本次检查可用", unchecked: "待验证", missing: "未配置凭证", expired: "需要重新登录", verification_required: "需要安全验证", check_failed: "检查未完成", checking: "正在检查登录" };
  el.credState.dataset.present = String(Boolean(credential.present));
  el.credState.dataset.health = el.credBadge.dataset.health = health;
  el.credBadge.className = "credential-health";
  el.credBadge.textContent = labels[health] || "待验证";
  $("credentialCardTitle").textContent = state.accountName || store.activeAccountId;
  const checked = asDate(credential.checkedAt);
  el.credStateText.textContent = `最近检查：${checked ? formatWhen(credential.checkedAt) : "尚未检查"}`;
  el.credStateText.title = credential.detail || "";
  if (credential.detail && !["valid", "unchecked"].includes(health)) el.credStateText.textContent += ` · ${credential.detail}`;
  $("credentialFeedback").textContent = store.credentialError;
  $("credentialFeedback").hidden = !store.credentialError;
  $("retrySystemLoad").hidden = true;
  $("systemAccountFooter").textContent = `当前账户：${state.accountName || store.activeAccountId}`;
  updateCredentialControls();
}

export function historyParams() {
  return new URLSearchParams({ accountId: store.activeAccountId, mode: store.historyFilter, page: String(store.historyPageNumber), ...store.historyQuery });
}

export async function loadHistory() {
  const params = historyParams();
  const key = `${params}:${store.state?.lastRun?.finishedAt || ""}`;
  if (key === store.historyKey) return;
  store.historyKey = key;
  const request = ++store.historyRequest;
  store.historyBusy = true;
  store.historyError = "";
  store.historyData = null;
  try {
    const result = await api(`/api/history?${params}`);
    if (request !== store.historyRequest) return;
    if (!Array.isArray(result.items)) throw new Error("历史记录读取失败");
    store.historyData = result;
  } catch (error) {
    if (request !== store.historyRequest) return;
    store.historyError = error.message;
  } finally {
    if (request === store.historyRequest) { store.historyBusy = false; renderHistory(); }
  }
}

export function renderHistory() {
  if (store.activePage !== "system") return;
  loadHistory();
  const filtered = store.historyData?.items || [];
  const total = store.historyData?.total || 0;
  const counts = store.historyData?.counts || {};
  [["historySendTotal", "send"], ["historyDryTotal", "dry"], ["historyAllTotal", "all"]].forEach(([id, key]) => {
    $(id).textContent = store.historyBusy || store.historyError || !store.historyData ? "—" : String(counts[key] ?? 0);
  });
  el.historyMeta.textContent = store.historyBusy ? "正在读取…" : store.historyError ? "读取失败" : `共 ${counts.all ?? total} 条`;
  $("historyPageSize").textContent = store.historyBusy ? "正在读取记录…" : store.historyError ? "记录未载入" : `每页 10 条 · 共 ${total} 条`;
  $("historyRetry").hidden = !store.historyError;
  $("historySearch").disabled = store.historyBusy;
  updateHistoryDraftHint();
  const activeFilters = Number(Boolean(store.historyQuery.start || store.historyQuery.end)) + Number(store.historyQuery.status !== "all");
  $("historyFilterLabel").textContent = activeFilters ? `筛选 · ${activeFilters}` : "筛选";
  $("historyFilterToggle").dataset.active = String(Boolean(activeFilters));
  $("historyPageText").textContent = store.historyBusy ? "正在读取…" : store.historyError ? "—" : `第 ${store.historyData?.page || 1} / ${store.historyData?.pages || 1} 页`;
  $("historyPrev").disabled = store.historyBusy || !store.historyData || store.historyData.page <= 1;
  $("historyNext").disabled = store.historyBusy || !store.historyData || store.historyData.page >= store.historyData.pages;
  el.historyFilters.querySelectorAll("button[data-history-filter]").forEach((button) => {
    const key = button.dataset.historyFilter;
    button.querySelector("b").textContent = store.historyData ? String(counts[key] || 0) : "—";
    button.setAttribute("aria-pressed", String(key === store.historyFilter));
  });
  el.historyList.textContent = "";
  if (!filtered.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.className = "history-empty-cell";
    cell.textContent = store.historyBusy ? "正在读取历史记录…" : store.historyError ? "运行记录读取失败，请重新读取。" : "没有符合条件的运行记录。";
    row.append(cell);
    el.historyList.append(row);
    return;
  }

  filtered.forEach((run) => {
    const results = Array.isArray(run.results) ? run.results : [];
    const succeeded = results.filter((item) => item.status === "success").length;
    const failed = results.filter((item) => item.status === "failed").length;
    const unknown = results.filter((item) => item.status === "unknown").length;

    const row = document.createElement("tr");
    const time = document.createElement("td");
    time.dataset.label = "完成时间";
    time.textContent = formatWhen(run.finishedAt);
    time.title = formatFull(run.finishedAt);

    const typeCell = document.createElement("td");
    typeCell.dataset.label = "运行方式";
    const type = document.createElement("span");
    type.className = `history__kind${run.dryRun ? " is-dry" : ""}`;
    type.textContent = run.messageScoped ? "单条补发" : run.dryRun ? "试运行" : "正式发送";
    typeCell.append(type);

    const resultCell = document.createElement("td");
    resultCell.dataset.label = "运行结果";
    resultCell.className = "history__result";
    const resultCounts = document.createElement("div"); resultCounts.className = "history__counts";
    const skipped = results.filter((item) => ["skipped", "duplicate"].includes(item.status)).length;
    if (!results.length || (run.dryRun && succeeded === results.length)) {
      resultCounts.textContent = results.length ? "检查完成" : "无逐好友结果";
      resultCounts.classList.add("history-check-complete");
    } else {
      const add = (text, tone) => { const span = document.createElement("span"); span.className = `history-outcome history-outcome--${tone}`; span.textContent = text; resultCounts.append(span); };
      add(`${run.dryRun ? "通过" : "成功"} ${succeeded}`, unknown ? "neutral-warning" : "ok");
      if (failed || !unknown) add(`${run.dryRun ? "未通过" : "失败"} ${failed}`, failed ? "bad" : "neutral");
      if (unknown) add(`待核对 ${unknown}`, "warn");
      if (skipped) add(`跳过 ${skipped}`, "neutral");
    }
    resultCell.append(resultCounts);

    const friendCount = document.createElement("td");
    friendCount.dataset.label = "好友数";
    friendCount.textContent = `${results.length} 位`;

    const action = document.createElement("td");
    action.dataset.label = "详情";
    const open = document.createElement("button");
    open.type = "button";
    open.className = "row-action history-open";
    open.innerHTML = `<span>查看详情</span>${iconMarkup("i-chevron-right", "i i--xs")}`;
    open.setAttribute("aria-label", `查看 ${formatWhen(run.finishedAt)} 的运行详情`);
    open.addEventListener("click", () => openRunDetail(run));
    action.append(open);
    row.append(time, typeCell, resultCell, friendCount, action);
    el.historyList.append(row);
  });
}

export function runStatusLabel(run, status) {
  const labels = run.dryRun
    ? { success: "通过", failed: "未通过", skipped: "跳过", duplicate: "重复跳过", unknown: "结果未确认" }
    : { success: "成功", failed: "失败", skipped: "跳过", duplicate: "重复跳过", unknown: "结果未确认" };
  return labels[status] || "状态未知";
}

export function openRunDetail(run) {
  $("reviewFromRun").hidden = !(run.results || []).some((item) => item.status === "unknown");
  const results = Array.isArray(run.results) ? run.results : [];
  const succeeded = results.filter((item) => item.status === "success").length;
  const failed = results.filter((item) => item.status === "failed").length;
  const unknown = results.filter((item) => item.status === "unknown").length;
  el.runDetailTitle.textContent = `${run.messageScoped ? "单条补发" : run.dryRun ? "试运行" : "正式发送"} · ${formatWhen(run.finishedAt)}`;
  el.runDetailSummary.textContent = "";
  el.runDetailSummary.append(resultPill(`${run.dryRun ? "通过" : "成功"} ${succeeded}`, "ok"));
  if (failed) el.runDetailSummary.append(resultPill(`${run.dryRun ? "未通过" : "失败"} ${failed}`, "bad"));
  if (unknown) el.runDetailSummary.append(resultPill(`待核对 ${unknown}`, "warn"));
  const meta = document.createElement("span");
  meta.className = "meta";
  meta.textContent = `${results.length} 位好友 · ${formatFull(run.finishedAt)}`;
  el.runDetailSummary.append(meta);

  el.runDetailList.textContent = "";
  if (!results.length) {
    const item = document.createElement("li");
    item.className = "run-detail-item";
    item.innerHTML = `<span class="run-detail-name">没有逐好友结果</span><span></span><span class="run-detail-text">这次运行没有留下逐好友记录。</span>`;
    el.runDetailList.append(item);
  } else {
    results.forEach((item) => {
      const row = document.createElement("li");
      row.className = "run-detail-item";
      const name = document.createElement("span");
      name.className = "run-detail-name";
      name.textContent = targetName(item.target);
      const status = document.createElement("span");
      status.className = `run-detail-status is-${item.status || "unknown"}`;
      status.textContent = runStatusLabel(run, item.status);
      const detail = document.createElement("span");
      detail.className = "run-detail-text";
      detail.textContent = item.error || (item.sent ? `已发送 ${item.sent} 条消息` : run.dryRun && item.status === "success" ? "好友定位与消息输入框检查通过" : "没有发送消息");
      row.append(name, status, detail);
      el.runDetailList.append(row);
    });
  }
  el.runDetailDialog.showModal();
}

export function welcomeDismissed() {
  try { return sessionStorage.getItem(WELCOME_KEY) === "1"; } catch { return false; }
}

export function rememberWelcomeDismissed() {
  try { sessionStorage.setItem(WELCOME_KEY, "1"); } catch { /* 隐私模式下忽略 */ }
}

export function maybeShowWelcome() {
  if (store.welcomeChecked || !store.state) return;
  store.welcomeChecked = true;
  if (store.state.credential?.present) return;
  if (store.activePage === "system" || store.activePage === "accounts") return;
  if (store.state.running?.action === "login") return;
  if (welcomeDismissed()) return;
  if (document.querySelector("dialog[open]")) return;
  el.welcomeDialog.showModal();
  requestAnimationFrame(() => el.welcomeLogin.focus());
}

export function showCredentialHint(message, tone = "error") {
  el.credentialHint.hidden = !message;
  el.credentialHint.textContent = message || "";
  el.credentialHint.dataset.tone = tone;
}

export function openCredentialDialog() {
  el.credentialText.value = "";
  showCredentialHint("");
  if (!store.state || el.credentialImport.disabled) return;
  store.credentialAccount = store.activeAccountId; store.credentialEpoch++;
  $("credentialDialogAccount").textContent = `当前账户：${store.state.accountName || store.activeAccountId}`;
  updateCredentialControls();
  el.credentialDialog.showModal();
  requestAnimationFrame(() => el.credentialText.focus());
}

export function resetCredentialDialog() {
  store.credentialEpoch++;
  el.credentialText.value = ""; el.credentialFile.value = "";
  showCredentialHint("");
}

export async function submitCredential() {
  if (store.credentialBusy || !el.credentialDialog.open || store.credentialAccount !== store.activeAccountId) return;
  const accountId = store.credentialAccount, epoch = store.credentialEpoch;
  const raw = el.credentialText.value.trim();
  if (!raw) {
    showCredentialHint("请先粘贴 Cookie JSON，或选择一个 JSON 文件。");
    el.credentialText.focus();
    return;
  }
  let credential;
  try {
    credential = JSON.parse(raw);
  } catch {
    showCredentialHint("这段内容不是有效的 JSON，请检查后重试。");
    el.credentialText.focus();
    return;
  }
  store.credentialBusy = true; updateCredentialControls(); showCredentialHint("");
  try {
    const next = await api("/api/credential/import", { accountId, credential });
    if (accountId !== store.activeAccountId || epoch !== store.credentialEpoch) return;
    store.state = next; store.credentialError = ""; store.credentialBusy = false;
    el.credentialDialog.close();
    flash("Cookie JSON 已导入到当前账号", "quiet", 3000);
    hooks.render();
  } catch {
    if (accountId === store.activeAccountId && epoch === store.credentialEpoch) showCredentialHint("导入未完成，请检查 JSON 格式或稍后重试。");
  } finally {
    store.credentialBusy = false; updateCredentialControls();
  }
}

export function updateHistoryDraftHint() {
  for (const key of ["Start", "End"]) $("history" + key + "Display").textContent = $("history" + key).value || "年-月-日";
  const pending = $("historyStart").value !== store.historyQuery.start || $("historyEnd").value !== store.historyQuery.end || $("historyStatus").value !== store.historyQuery.status;
  $("historyDraftHint").hidden = !pending;
}

export function applyHistoryQuery() {
  if (store.historyBusy) return;
  const query = { start: $("historyStart").value, end: $("historyEnd").value, status: $("historyStatus").value };
  if (query.start && query.end && query.start > query.end) { $("historyQueryError").textContent = "开始日期不能晚于结束日期。"; $("historyQueryError").hidden = false; return; }
  $("historyQueryError").hidden = true;
  store.historyQuery = query; store.historyPageNumber = 1; store.historyKey = ""; renderHistory();
}

export function bindSystemEvents() {
  $("homeRecentDetail").addEventListener("click", () => {
    const latest = store.state?.runHistory?.[0];
    if (latest) openRunDetail(latest);
  });
  el.closeRunDetail.addEventListener("click", () => el.runDetailDialog.close());
  el.closeRunDetailFoot.addEventListener("click", () => el.runDetailDialog.close());
  $("reviewFromRun").addEventListener("click", () => { el.runDetailDialog.close(); hooks.openReview(); });
  el.runDetailDialog.addEventListener("click", (event) => {
    if (event.target === el.runDetailDialog) el.runDetailDialog.close();
  });

  el.closeWelcome.addEventListener("click", () => el.welcomeDialog.close());
  el.welcomeLater.addEventListener("click", () => el.welcomeDialog.close());
  el.welcomeDialog.addEventListener("close", rememberWelcomeDismissed);
  el.welcomeLogin.addEventListener("click", async () => {
    el.welcomeDialog.close();
    await hooks.run("login");
  });
  el.welcomeImport.addEventListener("click", () => {
    el.welcomeDialog.close();
    openCredentialDialog();
  });

  el.credentialImport.addEventListener("click", openCredentialDialog);
  el.credentialPickFile.addEventListener("click", () => el.credentialFile.click());
  el.submitCredential.addEventListener("click", submitCredential);
  el.cancelCredentialDialog.addEventListener("click", () => el.credentialDialog.close());
  el.closeCredentialDialog.addEventListener("click", () => el.credentialDialog.close());
  el.credentialDialog.addEventListener("click", (event) => {
    if (event.target === el.credentialDialog && !store.credentialBusy) el.credentialDialog.close();
  });
  el.credentialDialog.addEventListener("close", resetCredentialDialog);
  el.credentialDialog.addEventListener("cancel", (event) => { if (store.credentialBusy) event.preventDefault(); });
  el.credentialText.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      submitCredential();
    }
  });

  el.credentialFile.addEventListener("change", async () => {
    const file = el.credentialFile.files?.[0];
    if (!file || store.credentialBusy) return;
    const epoch = store.credentialEpoch, accountId = store.credentialAccount;
    if (file.size > 2 * 1024 * 1024) {
      showCredentialHint("Cookie JSON 文件不能超过 2 MB。");
      el.credentialFile.value = "";
      return;
    }
    try {
      const text = await file.text();
      if (epoch !== store.credentialEpoch || accountId !== store.activeAccountId || !el.credentialDialog.open) return;
      el.credentialText.value = text;
      showCredentialHint(`已读取 ${file.name}，点击「导入凭证」完成导入。`, "ok");
      el.credentialText.focus();
    } catch {
      showCredentialHint("读取文件失败，请重试或直接粘贴内容。");
    } finally {
      el.credentialFile.value = "";
    }
  });

  el.loginBtn.addEventListener("click", async () => {
    if (!store.state || el.loginBtn.disabled) return;
    store.credentialBusy = true; updateCredentialControls();
    try { await hooks.run("login"); } finally { store.credentialBusy = false; if (store.state) { renderCredential(); hooks.refreshState(); } }
  });

  el.historyFilters.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-history-filter]");
    if (!button) return;
    store.historyFilter = button.dataset.historyFilter;
    store.historyPageNumber = 1;
    renderHistory();
  });
  $("historySearch").addEventListener("click", applyHistoryQuery);
  ["historyStart", "historyEnd", "historyStatus"].forEach((id) => {
    if (id !== "historyStatus") $(id).addEventListener("click", () => { try { $(id).showPicker?.(); } catch {} });
    $(id).addEventListener("input", updateHistoryDraftHint);
    $(id).addEventListener("change", updateHistoryDraftHint);
    $(id).addEventListener("keydown", (event) => { if (event.key === "Enter") { event.preventDefault(); applyHistoryQuery(); } });
  });
  $("historyReset").addEventListener("click", () => {
    $("historyStart").value = $("historyEnd").value = ""; $("historyStatus").value = "all";
    store.historyQuery = { start: "", end: "", status: "all" }; store.historyFilter = "all"; store.historyPageNumber = 1; store.historyKey = "";
    $("historyQueryError").hidden = true; renderHistory();
  });
  $("historyPrev").addEventListener("click", () => { if (!store.historyBusy && store.historyData && store.historyData.page > 1) { store.historyPageNumber = store.historyData.page - 1; renderHistory(); } });
  $("historyNext").addEventListener("click", () => { if (!store.historyBusy && store.historyData && store.historyData.page < store.historyData.pages) { store.historyPageNumber = store.historyData.page + 1; renderHistory(); } });
  $("historyFilterToggle").addEventListener("click", () => {
    const expanded = $("historyFilterToggle").getAttribute("aria-expanded") !== "true";
    $("historyFilterToggle").setAttribute("aria-expanded", String(expanded)); $("historyQueryPanel").hidden = !expanded;
  });
  $("exportDiagnosticsBtn")?.addEventListener("click", async () => {
    const btn = $("exportDiagnosticsBtn");
    if (!store.activeAccountId || btn.disabled) return;
    btn.disabled = true;
    try {
      const data = await api(`/api/diagnostics?accountId=${encodeURIComponent(store.activeAccountId)}`);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `douyin-fire-diagnostics-${store.activeAccountId}.json`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      flash("已导出脱敏诊断文件（不含 Cookie、密钥与好友姓名）", "quiet", 3500);
    } catch {
      flash("诊断文件导出失败，请稍后重试", "error", 3500);
    } finally {
      btn.disabled = false;
    }
  });
  $("historyRetry").addEventListener("click", () => { store.historyKey = ""; renderHistory(); });
  $("retrySystemLoad").addEventListener("click", () => hooks.showRoute());
  el.clearCred.addEventListener("click", () => {
    if (!store.state || el.clearCred.disabled) return;
    store.credentialAccount = store.activeAccountId;
    $("clearCredentialAccount").textContent = `当前账户：${store.state.accountName || store.activeAccountId}`;
    $("clearCredentialError").hidden = true; $("clearCredentialDialog").showModal(); $("cancelClearCredential").focus();
  });
  $("cancelClearCredential").addEventListener("click", () => $("clearCredentialDialog").close());
  $("clearCredentialDialog").addEventListener("cancel", (event) => { if (store.credentialBusy) event.preventDefault(); });
  $("confirmClearCredential").addEventListener("click", async () => {
    if (store.credentialBusy || store.credentialAccount !== store.activeAccountId || !$("clearCredentialDialog").open) return;
    const accountId = store.credentialAccount; store.credentialBusy = true; updateCredentialControls();
    try {
      const next = await api("/api/credential/clear", { accountId });
      if (accountId !== store.activeAccountId) return;
      store.state = next; store.credentialBusy = false; $("clearCredentialDialog").close(); hooks.render(); flash("当前账户凭证已清除", "quiet");
    } catch { $("clearCredentialError").textContent = "清除未完成，请稍后重试。"; $("clearCredentialError").hidden = false; }
    finally { store.credentialBusy = false; updateCredentialControls(); }
  });
}
