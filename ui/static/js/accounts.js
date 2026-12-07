import { $, api, el, flash, formatFull, formatWhen, hooks, iconMarkup, pad, store } from "./store.js";

export function updateIndicators(running) {
  const state = store.state;
  const last = state.lastRun;
  const unresolved = Array.isArray(state.friendStatuses)
    ? state.friendStatuses.some((status) => status === "failed" || status === "unknown")
    : Boolean(last && (Number(last.failed || 0) || Number(last.unknown || 0)));
  const needsAttention = state.accountEnabled === false || !state.credential?.present || (!running && unresolved);
  const label = running
    ? "任务运行中"
    : state.accountEnabled === false
      ? "账号已停用"
      : !state.credential?.present
        ? "需要登录"
        : unresolved
          ? "运行需留意"
          : "运行就绪";
  el.sidebarRunStatus.textContent = label;
  const scheduleEnabled = state.accountEnabled !== false && Boolean(state.schedule?.present);
  $("headerSchedule").textContent = scheduleEnabled ? "自动任务已启用" : "自动任务未启用";
  $("headerSchedule").insertAdjacentHTML("afterbegin", iconMarkup(scheduleEnabled ? "i-check" : "i-clock"));
  const picker = $("headerAccount");
  if (![...picker.options].some((option) => option.value === store.activeAccountId)) picker.replaceChildren(new Option(state.accountName || store.activeAccountId, store.activeAccountId));
  else [...picker.options].find((option) => option.value === store.activeAccountId).textContent = state.accountName || store.activeAccountId;
  picker.value = store.activeAccountId;
  el.sidebarStatus.dataset.running = String(Boolean(running));
  el.sidebarStatus.dataset.attention = String(Boolean(needsAttention));
  const nextText = state.schedule?.next ? `下次执行：${state.schedule.next}` : "下次执行：未配置";
  el.sidebarStatus.setAttribute("aria-label", `${label}，${nextText}`);
  el.mobileStatusText.textContent = label;
  el.mobileStatus.title = `${label} · ${nextText}`;
  el.mobileStatus.dataset.running = String(Boolean(running));
  el.mobileStatus.dataset.attention = String(Boolean(needsAttention));
}

export function accountBadge(text, tone = "") {
  const span = document.createElement("span");
  span.className = `badge${tone ? ` badge--${tone}` : ""}`;
  span.textContent = text;
  return span;
}

export function accountHealth(account) {
  if (account.error || !account.credential) return { key: "unknown", label: "状态未读取", icon: "i-info" };
  const key = account.credential.health || (account.credential.present ? "unchecked" : "missing");
  const labels = { valid: "本次检查可用", unchecked: "待验证（已配置凭证）", missing: "未登录", expired: "需要重新登录", verification_required: "需要安全验证", check_failed: "检查未完成" };
  return { key, label: labels[key] || "待验证", icon: key === "valid" ? "i-check" : key === "missing" ? "i-minus" : "i-info" };
}

export function accountToggleLabel(account) {
  if (account.error) return account.enabled ? "自动任务已开启（状态未读取）" : "自动任务已关闭（状态未读取）";
  if (!account.enabled) return account.credential?.present ? "自动任务已关闭" : "自动任务已关闭（登录后可开启）";
  const schedule = store.state?.schedule;
  if (!schedule) return "自动任务已开启（时间未载入）";
  return schedule.present && Number.isInteger(schedule.hour) && Number.isInteger(schedule.minute)
    ? `自动任务已开启（每天 ${pad(schedule.hour)}:${pad(schedule.minute)}）`
    : "自动任务已开启（未设置时间）";
}

export function accountLocked(kind, account) {
  return store.accountBusy || Boolean(store.overviewError) || (kind !== "rename" && Boolean(store.overview?.running)) || (kind === "toggle" && !account.enabled && Boolean(account.error));
}

export function buildAccountCard(account, running) {
  const current = account.id === store.activeAccountId, health = accountHealth(account);
  const card = document.createElement("article"); card.className = "account-card card";
  card.dataset.current = String(current); card.dataset.accountId = account.id; card.dataset.health = health.key;
  card.setAttribute("aria-label", `${account.name}${account.id === "main" ? "，主账号" : ""}${current ? "，当前账户" : ""}`);
  const head = document.createElement("header"); head.className = "account-card__head";
  const avatar = document.createElement("span"); avatar.className = "account-avatar"; avatar.setAttribute("aria-hidden", "true");
  avatar.textContent = Array.from(account.name || account.id)[0] || "账"; avatar.dataset.missing = String(health.key === "missing");
  const title = document.createElement("div"); title.className = "account-card__title";
  const nameLine = document.createElement("div"); nameLine.className = "account-card__name";
  const name = document.createElement("h3"); name.textContent = account.name || account.id; name.title = account.name || account.id; nameLine.append(name);
  if (current) nameLine.append(accountBadge("当前使用", "current"));
  if (running && running.accountId === account.id) nameLine.append(accountBadge(running.action === "login" ? "等待扫码" : running.action === "health-check" ? "检查中" : "运行中", "running"));
  const status = document.createElement("p"); status.className = "account-card__login-status"; status.dataset.health = health.key;
  status.innerHTML = iconMarkup(health.icon, "i account-health-icon"); status.append(document.createTextNode(health.label));
  title.append(nameLine, status); head.append(avatar, title);
  const more = document.createElement("details"); more.className = "account-card__more";
  const summary = document.createElement("summary"); summary.innerHTML = iconMarkup("i-more", "i"); summary.setAttribute("aria-label", `${account.name} 的更多操作`); summary.setAttribute("aria-expanded", "false");
  const menu = document.createElement("div"); menu.className = "account-card__manage";
  const closeMenu = () => { more.open = false; };
  const enter = document.createElement("a"); enter.className = "btn btn--ghost account-enter"; enter.href = `#/accounts/${encodeURIComponent(account.id)}/home`; enter.dataset.accountLink = "true"; enter.innerHTML = `进入管理${iconMarkup("i-chevron-right")}`;
  const menuEnter = enter.cloneNode(true); menuEnter.className = "row-action"; menuEnter.innerHTML = `${iconMarkup("i-arrow-right")}进入管理`; menuEnter.addEventListener("click", closeMenu); menu.append(menuEnter);
  const login = document.createElement("button"); login.type = "button"; login.className = "row-action account-login"; login.disabled = accountLocked("login", account);
  login.innerHTML = `${iconMarkup("i-scan")}<span>${account.credential?.present ? "重新扫码" : "扫码登录"}</span>`;
  login.setAttribute("aria-label", `${account.credential?.present ? "重新扫码登录" : "扫码登录"} ${account.name}`);
  login.addEventListener("click", () => { closeMenu(); startAccountLogin(account); });
  if (account.credential?.present || account.error) menu.append(login);
  const rename = document.createElement("button"); rename.type = "button"; rename.className = "row-action account-rename"; rename.disabled = accountLocked("rename", account);
  rename.innerHTML = `${iconMarkup("i-edit")}<span>改名</span>`; rename.setAttribute("aria-label", `修改 ${account.name} 的名称`);
  rename.addEventListener("click", () => { closeMenu(); openAccountDialog(account); }); menu.append(rename);
  if (account.id !== "main") {
    const remove = document.createElement("button"); remove.type = "button"; remove.className = "row-action delete account-remove"; remove.disabled = accountLocked("remove", account);
    remove.innerHTML = `${iconMarkup("i-trash")}<span>移除账户</span>`; remove.setAttribute("aria-label", `移除账户 ${account.name}`);
    remove.addEventListener("click", () => { closeMenu(); openRemoveAccount(account); }); menu.append(remove);
  }
  if (current) {
    const decoration = document.querySelector(".home-flame")?.cloneNode(true);
    if (decoration) { decoration.className = "account-decoration"; decoration.alt = ""; decoration.setAttribute("aria-hidden", "true"); head.append(decoration); }
    const clouds = document.querySelector(".home-clouds")?.cloneNode(true);
    if (clouds) { clouds.className = "account-decoration-clouds"; clouds.alt = ""; clouds.setAttribute("aria-hidden", "true"); head.append(clouds); }
  }
  more.append(summary, menu); head.append(more);
  more.addEventListener("toggle", () => { summary.setAttribute("aria-expanded", String(more.open)); if (more.open) document.querySelectorAll(".account-card__more[open]").forEach((other) => { if (other !== more) other.open = false; }); });
  more.addEventListener("keydown", (event) => {
    const options = [...menu.querySelectorAll("a,button:not(:disabled)")]; let index = options.indexOf(document.activeElement);
    if (event.key === "Escape") { event.preventDefault(); closeMenu(); summary.focus(); }
    else if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) { event.preventDefault(); more.open = true; index = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 : (index < 0 ? (event.key === "ArrowUp" ? options.length - 1 : 0) : (index + (event.key === "ArrowDown" ? 1 : -1) + options.length) % options.length); options[index]?.focus(); }
  });
  const details = document.createElement("div"); details.className = "account-card__details";
  const stats = document.createElement("dl"); stats.className = "account-card__stats";
  [["好友", "i-user", account.error ? "—" : account.friendCount ?? "—", "位"], ["消息", "i-message", account.error ? "—" : account.messageCount ?? "—", "项"], ["最近运行", "i-clock", account.error ? "未读取" : account.lastRun?.finishedAt ? formatWhen(account.lastRun.finishedAt) : "暂无记录", ""]].forEach(([label, icon, value, unit]) => {
    const item = document.createElement("div"), term = document.createElement("dt"), detail = document.createElement("dd");
    term.innerHTML = iconMarkup(icon); term.append(document.createTextNode(label)); detail.textContent = String(value);
    if (unit) { const suffix = document.createElement("i"); suffix.textContent = unit; detail.append(suffix); } else { detail.className = "is-date"; detail.title = account.lastRun?.finishedAt ? formatFull(account.lastRun.finishedAt) : value; }
    item.append(term, detail); stats.append(item);
  });
  details.append(stats);
  if (account.error) { const hint = document.createElement("p"); hint.className = "account-card__hint"; hint.textContent = "配置读取失败，请进入管理检查配置。"; details.append(hint); }
  const foot = document.createElement("div"); foot.className = "account-card__foot";
  const toggle = document.createElement("button"); toggle.type = "button"; toggle.className = "toggle"; toggle.setAttribute("role", "switch"); toggle.setAttribute("aria-checked", String(Boolean(account.enabled)));
  toggle.disabled = accountLocked("toggle", account) || (!account.credential?.present && !account.enabled);
  toggle.innerHTML = '<span class="toggle__track" aria-hidden="true"></span>'; const toggleText = document.createElement("span"); toggleText.textContent = accountToggleLabel(account); toggle.append(toggleText);
  toggle.setAttribute("aria-label", `${account.name} 的自动运行，当前${account.enabled ? "已开启" : "已关闭"}`); toggle.addEventListener("click", () => toggleAccount(account));
  foot.append(toggle);
  if (!account.credential?.present && !account.error) { login.className = "btn btn--primary account-login"; foot.append(login); } else foot.append(enter);
  card.append(head, details, foot); return card;
}

export function updateAccountControls() {
  el.addAccountBtn.disabled = store.accountBusy;
  el.refreshAccounts.disabled = store.accountBusy || store.overviewLoading || store.accountPageRefreshing;
  el.submitAccount.disabled = el.accountName.disabled = el.closeAccountDialog.disabled = el.cancelAccountDialog.disabled = store.accountBusy;
  $("confirmRemoveAccount").disabled = store.accountBusy || Boolean(store.overview?.running);
  $("cancelRemoveAccount").disabled = store.accountBusy;
}

export function renderAccounts() {
  if (store.activePage !== "accounts") return;
  const accounts = store.overview?.accounts || [];
  el.accountsTotal.textContent = store.overview ? String(accounts.length) : "—";
  el.accountsEnabled.textContent = store.overview ? String(accounts.filter((item) => item.enabled).length) : "—";
  el.accountsLogged.textContent = store.overview ? String(accounts.filter((item) => item.credential?.health === "valid").length) : "—";
  const batchFeedback = store.overview?.running && store.overview.running.accountId == null ? "批量任务正在运行，请等待结束后再调整账户。" : "";
  const feedback = store.overviewError ? (store.overview ? "账户信息更新失败，当前显示上次读取的结果，请重新读取后再操作。" : "账户列表读取失败，请重新读取。") : store.accountFeedback || store.accountStateError || batchFeedback;
  $("accountsFeedbackText").textContent = feedback;
  $("accountsFeedback").hidden = !feedback;
  $("retryAccountsLoad").hidden = !store.overviewError && !store.accountStateError;
  updateAccountControls();
  const key = JSON.stringify([store.overview, store.overviewError, store.accountBusy, store.activeAccountId, store.state?.schedule, store.state?.now?.slice(0, 10)]);
  if (key === store.accountsRenderKey) return;
  store.accountsRenderKey = key; el.accountsGrid.replaceChildren();
  if (!store.overview) {
    const empty = document.createElement("div"); empty.className = "accounts-empty card empty";
    empty.innerHTML = `${iconMarkup("i-accounts")}<p>${store.overviewError ? "账户列表暂时无法读取。" : "正在读取账户…"}</p>`; el.accountsGrid.append(empty); return;
  }
  if (!accounts.length) {
    const empty = document.createElement("div"); empty.className = "accounts-empty card empty";
    empty.innerHTML = `${iconMarkup("i-accounts")}<h2>还没有账户</h2><p>添加账户后，分别登录并配置好友与消息。</p>`;
    const add = document.createElement("button"); add.type = "button"; add.className = "btn btn--primary"; add.textContent = "添加账户"; add.disabled = store.accountBusy; add.addEventListener("click", () => openAccountDialog()); empty.append(add); el.accountsGrid.append(empty); return;
  }
  accounts.forEach((account) => el.accountsGrid.append(buildAccountCard(account, store.overview.running)));
}

export async function loadOverview({ silent = false } = {}) {
  if (store.overviewLoading || store.accountBusy) return;
  const request = ++store.overviewRequest; store.overviewLoading = true; updateAccountControls();
  try {
    const next = await api("/api/state");
    if (request !== store.overviewRequest) return;
    if (!Array.isArray(next.accounts)) throw new Error("账户列表格式无效");
    store.overview = next; store.overviewError = "";
  } catch { if (request === store.overviewRequest) store.overviewError = "账户读取失败"; }
  finally { if (request === store.overviewRequest) { store.overviewLoading = false; if (store.activePage === "accounts") { renderAccounts(); hooks.applyPageChrome(); } else updateAccountControls(); } }
}

export async function refreshAccountPage() {
  if (store.accountBusy || store.accountPageRefreshing || store.activePage !== "accounts") return;
  store.accountPageRefreshing = true; updateAccountControls();
  const accountId = store.activeAccountId, sequence = store.routeSequence;
  const scoped = (async () => {
    try {
      const next = await api(`/api/state?accountId=${encodeURIComponent(accountId)}`);
      if (sequence !== store.routeSequence || accountId !== store.activeAccountId || store.activePage !== "accounts") return;
      store.state = next; store.accountStateError = ""; paintAccountPage();
    } catch {
      if (sequence !== store.routeSequence || accountId !== store.activeAccountId || store.activePage !== "accounts") return;
      store.accountStateError = "当前账户的运行时间未载入，请刷新重试。";
      if (!store.state) el.sidebarRunStatus.textContent = "账户状态未载入";
    }
  })();
  try { await Promise.allSettled([loadOverview(), scoped]); }
  finally { store.accountPageRefreshing = false; if (store.activePage === "accounts") renderAccounts(); updateAccountControls(); }
}

export function paintAccountPage() {
  if (store.state) {
    hooks.render();
  } else {
    renderAccounts();
    hooks.applyPageChrome();
  }
}

export function beginAccountWork() {
  if (store.accountBusy) return false;
  store.overviewRequest++; store.overviewLoading = false; store.accountBusy = true; store.accountFeedback = "";
  paintAccountPage(); updateAccountControls(); return true;
}

export function endAccountWork() {
  store.accountBusy = false;
  paintAccountPage();
  updateAccountControls();
}

export async function startAccountLogin(account) {
  if (accountLocked("login", account) || !beginAccountWork()) return;
  try {
    await api("/api/action", { action: "login", accountId: account.id });
    if (store.overview) store.overview.running = { action: "login", accountId: account.id, startedAt: new Date().toISOString() };
    flash(`正在打开「${account.name}」的扫码窗口，请用对应的抖音 App 扫码`, "quiet", 7000);
    window.setTimeout(() => loadOverview({ silent: true }), 1500);
  } catch { store.accountFeedback = `「${account.name}」扫码未能开始，请稍后重试。`; }
  finally { endAccountWork(); }
}

export async function toggleAccount(account) {
  account = store.overview?.accounts?.find((item) => item.id === account.id);
  if (!account || accountLocked("toggle", account)) return;
  if (!account.enabled && !account.configured) { store.accountFeedback = `先进入「${account.name}」添加好友和消息，再开启自动任务。`; renderAccounts(); return; }
  if (!beginAccountWork()) return;
  try {
    store.overview = await api("/api/accounts/update", { accountId: account.id, enabled: !account.enabled }); store.overviewError = "";
    flash(`已${store.overview.accounts.find((item) => item.id === account.id)?.enabled ? "启用" : "停用"}「${account.name}」`, "quiet", 3000);
    if (account.id === store.activeAccountId) hooks.refreshState();
  } catch { store.accountFeedback = `「${account.name}」自动任务状态未保存，请稍后重试。`; }
  finally { endAccountWork(); }
}

export function openRemoveAccount(account) {
  if (account.id === "main" || accountLocked("remove", account)) return;
  store.removingAccount = account; store.accountReturnId = account.id;
  $("removeAccountName").textContent = `账户：${account.name}`; $("removeAccountError").hidden = true;
  updateAccountControls(); $("removeAccountDialog").showModal(); $("cancelRemoveAccount").focus();
}

export async function confirmRemoveAccount() {
  const account = store.removingAccount;
  if (!account || account.id === "main" || accountLocked("remove", account) || !$("removeAccountDialog").open || !beginAccountWork()) return;
  try {
    store.overview = await api("/api/accounts/remove", { accountId: account.id }); store.overviewError = "";
    $("removeAccountDialog").close();
    flash(`已移除「${account.name}」的本机入口，好友、消息和凭证文件仍保留`, "quiet", 4500);
    if (store.activeAccountId === account.id) { store.accountBusy = false; location.hash = "#/accounts/main/accounts"; }
  } catch { $("removeAccountError").textContent = "账户入口未移除，请稍后重试。"; $("removeAccountError").hidden = false; }
  finally { endAccountWork(); }
}

export function showAccountDialogHint(message, tone = "error") {
  el.accountDialogHint.hidden = !message;
  el.accountDialogHint.textContent = message || "";
  el.accountDialogHint.dataset.tone = tone;
}

export function openAccountDialog(account = null) {
  if (store.accountBusy || (account && accountLocked("rename", account))) return;
  store.editingAccount = account; store.accountReturnId = account?.id || null;
  el.accountDialogTitle.textContent = account ? "修改账户名称" : "添加账户";
  el.accountDialogLead.textContent = account ? "只修改显示名称，好友、消息、登录凭证和运行记录都不会改变。" : "每个账户都有独立的好友、消息、登录凭证和运行记录。添加后先扫码登录，再进入账户配置内容。";
  el.accountName.value = account?.name || ""; el.accountDialogSteps.hidden = Boolean(account);
  el.submitAccount.innerHTML = account ? `${iconMarkup("i-check")}保存名称` : `${iconMarkup("i-plus")}添加账户`;
  showAccountDialogHint(""); updateAccountControls(); el.accountDialog.showModal(); requestAnimationFrame(() => el.accountName.focus());
}

export async function submitAccountForm() {
  if (store.accountBusy || !el.accountDialog.open) return;
  const name = el.accountName.value.trim(), target = store.editingAccount;
  if (!name || name.length > 40) { showAccountDialogHint(!name ? "请先填写账户名称。" : "账户名称需为 1–40 个字符。"); el.accountName.focus(); return; }
  if (!beginAccountWork()) return;
  try {
    store.overview = await api(target ? "/api/accounts/update" : "/api/accounts", target ? { accountId: target.id, name } : { name }); store.overviewError = "";
    el.accountDialog.close();
    flash(target ? `已把账户名称改为「${name}」` : `已添加「${name}」，接下来扫码登录并配置好友与消息`, "quiet", 5000);
    if (target?.id === store.activeAccountId) hooks.refreshState();
  } catch { showAccountDialogHint(target ? "名称未保存，请稍后重试。" : "账户未添加，请稍后重试。"); }
  finally { endAccountWork(); }
}

export function restoreAccountFocus() {
  if (store.activePage !== "accounts") return;
  const summary = store.accountReturnId ? document.querySelector(`.account-card[data-account-id="${CSS.escape(store.accountReturnId)}"] summary`) : null;
  (summary || el.addAccountBtn).focus();
}

export function bindAccountsEvents() {
  document.addEventListener("click", (event) => {
    document.querySelectorAll(".account-card__more[open]").forEach((more) => { if (!more.contains(event.target)) more.open = false; });
  });
  $("retryAccountsLoad").addEventListener("click", refreshAccountPage);
  $("headerAccount").addEventListener("focus", async () => {
    const accountId = store.activeAccountId;
    try {
      const payload = await api("/api/state");
      if (store.activeAccountId !== accountId) return;
      const accounts = payload.accounts || [];
      if (accounts.length) $("headerAccount").replaceChildren(...accounts.map((account) => new Option(account.name || account.id, account.id)));
      $("headerAccount").value = store.activeAccountId;
    } catch (error) { flash(`读取账户失败：${error.message}`); }
  });
  $("headerAccount").addEventListener("change", (event) => {
    location.hash = `#/accounts/${encodeURIComponent(event.target.value)}/${store.activePage}`;
  });
  $("cancelRemoveAccount").addEventListener("click", () => $("removeAccountDialog").close());
  $("confirmRemoveAccount").addEventListener("click", confirmRemoveAccount);
  $("removeAccountDialog").addEventListener("cancel", (event) => { if (store.accountBusy) event.preventDefault(); });
  $("removeAccountDialog").addEventListener("close", () => { store.removingAccount = null; restoreAccountFocus(); });
  el.accountDialog.addEventListener("cancel", (event) => { if (store.accountBusy) event.preventDefault(); });

  el.addAccountBtn.addEventListener("click", () => openAccountDialog());
  el.refreshAccounts.addEventListener("click", refreshAccountPage);
  el.cancelAccountDialog.addEventListener("click", () => el.accountDialog.close());
  el.closeAccountDialog.addEventListener("click", () => el.accountDialog.close());
  el.accountDialog.addEventListener("click", (event) => {
    if (event.target === el.accountDialog && !store.accountBusy) el.accountDialog.close();
  });
  el.accountDialog.addEventListener("close", () => {
    store.editingAccount = null;
    el.accountName.value = "";
    showAccountDialogHint("");
    restoreAccountFocus();
  });
  el.submitAccount.addEventListener("click", submitAccountForm);
  el.accountName.addEventListener("input", () => { if (!store.accountBusy) showAccountDialogHint(""); });
  el.accountName.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    submitAccountForm();
  });
}
