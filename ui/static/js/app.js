import {
  $,
  ALIAS_RE,
  PAGE_KEYS,
  PAGE_TITLES,
  api,
  asDate,
  el,
  flash,
  formatClock,
  formatWhen,
  hideFlash,
  hooks,
  live,
  nowDate,
  sameDay,
  store,
} from "./store.js";
import {
  friendStatus,
  renderHomeFriends,
  renderHomeRecent,
  renderRunBadge,
  renderStatus,
  renderWeekStrip,
} from "./home.js";
import {
  bindFriendsEvents,
  closeAddFriend,
  openFriendRule,
  renderAlbum,
  requestRuleClose,
  ruleDialog,
  updateRuleControls,
} from "./friends.js";
import { bindReviewEvents, openReview } from "./review.js";
import {
  bindMessagesEvents,
  hasMessageChanges,
  confirmMessageDiscard,
  renderMessage,
  resetMessageDraft,
  updateMessageControls,
} from "./messages.js";
import {
  bindTasksEvents,
  confirmScheduleDiscard,
  fillTimeOptions,
  hasScheduleChanges,
  renderSchedule,
  renderTaskRecent,
  updateCountdown,
} from "./tasks.js";
import {
  bindSystemEvents,
  maybeShowWelcome,
  openRunDetail,
  renderCredential,
  renderHistory,
  resetCredentialDialog,
  updateCredentialControls,
} from "./system.js";
import {
  bindAccountsEvents,
  loadOverview,
  renderAccounts,
  updateIndicators,
} from "./accounts.js";

function applyPageChrome() {
  const title = PAGE_TITLES[store.activePage] || "首页";
  el.pageTitle.textContent = title;
  document.querySelector(".page-shell").dataset.page = store.activePage;
  document.title = `${title} · 续火花`;
  if (store.activePage === "tasks") document.querySelector(".task-send-slot").append(el.taskSendBtn);
  else document.querySelector('[data-page-actions="tasks"]').append(el.taskSendBtn);
  syncAccountLinks();
  const now = nowDate();
  $("headerDate").textContent = `${now.getMonth() + 1}月${now.getDate()}日（周${"日一二三四五六"[now.getDay()]}）`;
  el.pageDate.hidden = store.activePage !== "home";
  el.pageDate.textContent = `${now.getMonth() + 1}月${now.getDate()}日`;
  el.pageCrumb.hidden = store.activePage !== "system";
  document.querySelectorAll("[data-page-actions]").forEach((group) => {
    group.hidden = group.dataset.pageActions !== store.activePage;
  });
  document.querySelectorAll("[data-page-view]").forEach((view) => {
    view.hidden = view.dataset.pageView !== store.activePage;
  });
  document.querySelectorAll("[data-page-link]").forEach((link) => {
    if (link.dataset.pageLink === store.activePage) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

function syncAccountLinks() {
  const prefix = `#/accounts/${encodeURIComponent(store.activeAccountId)}/`;
  document.querySelectorAll('a[href^="#/accounts/"]').forEach((link) => {
    if (link.dataset.accountLink === "true") return;
    const match = /^#\/accounts\/[^/]+\/(.+)$/.exec(link.getAttribute("href") || "");
    if (match) link.setAttribute("href", `${prefix}${match[1]}`);
  });
}

async function showRoute() {
  const requested = location.hash;
  const current = `#/accounts/${encodeURIComponent(store.activeAccountId)}/${store.activePage}`;
  if (ruleDialog.open && requested !== current) {
    history.replaceState(null, "", `${location.pathname}${location.search}${current}`);
    if (!await requestRuleClose(false)) { $("headerAccount").value = store.activeAccountId; return; }
    history.replaceState(null, "", `${location.pathname}${location.search}${requested}`);
  }
  if (requested !== current && (hasScheduleChanges() || store.scheduleSaving)) {
    history.replaceState(null, "", `${location.pathname}${location.search}${current}`);
    if (store.scheduleSaving) { flash("正在保存运行时间，请稍候", "quiet"); return; }
    if (!await confirmScheduleDiscard()) { $("headerAccount").value = store.activeAccountId; return; }
    store.scheduleDraft = null;
    store.scheduleError = "";
    history.replaceState(null, "", `${location.pathname}${location.search}${requested}`);
  }
  if (requested !== current && (hasMessageChanges() || store.messageSaving)) {
    history.replaceState(null, "", `${location.pathname}${location.search}${current}`);
    if (store.messageSaving) { flash("正在保存消息，请稍候", "quiet"); return; }
    if (!await confirmMessageDiscard()) { $("headerAccount").value = store.activeAccountId; return; }
    resetMessageDraft();
    history.replaceState(null, "", `${location.pathname}${location.search}${requested}`);
  }
  if (requested !== current && (store.credentialBusy || store.accountBusy)) {
    history.replaceState(null, "", `${location.pathname}${location.search}${current}`);
    $("headerAccount").value = store.activeAccountId;
    flash(store.accountBusy ? "正在处理账户操作，请稍候" : "正在处理凭证，请稍候", "quiet"); return;
  }
  const sequence = ++store.routeSequence;
  let route = /^#\/accounts\/([^/]+)(?:\/([^/?#]+))?$/.exec(location.hash);
  if (!route) {
    history.replaceState(null, "", `${location.pathname}${location.search}#/accounts/main/home`);
    route = ["", "main", "home"];
  }
  const accountId = decodeURIComponent(route[1] || "main");
  let page = route[2] || "home";
  if (!PAGE_KEYS.has(page)) page = "home";
  const canonicalHash = `#/accounts/${encodeURIComponent(accountId)}/${page}`;
  if (location.hash !== canonicalHash) history.replaceState(null, "", `${location.pathname}${location.search}${canonicalHash}`);

  if (store.activePage !== page || store.activeAccountId !== accountId) {
    document.querySelectorAll(".page-view").forEach((view) => view.classList.remove("is-entering"));
    closeAddFriend();
    hideFlash();
    if (el.sendPreviewDialog.open) el.sendPreviewDialog.close();
    if (el.runDetailDialog.open) el.runDetailDialog.close();
    if (el.accountDialog.open) el.accountDialog.close();
    if ($("removeAccountDialog").open) $("removeAccountDialog").close();
    if ($("syncFriendsDialog").open) $("syncFriendsDialog").close();
    if ($("reviewDialog").open) $("reviewDialog").close();
    if ($("friendRuleDialog").open) $("friendRuleDialog").close();
  }
  $("historyPanel").open = true;
  if (store.activeAccountId !== accountId) {
    store.historyQuery = { start: "", end: "", status: "all" }; store.historyFilter = "all"; store.historyPageNumber = 1;
    clearTimeout(store.healthTimer); store.healthCheckingAccount = null; store.healthRequest++;
  }
  store.credentialEpoch++;
  store.credentialError = "";
  if (el.credentialDialog.open) el.credentialDialog.close();
  if ($("clearCredentialDialog").open) $("clearCredentialDialog").close();
  resetCredentialDialog();
  store.historyRequest++; store.historyKey = ""; store.historyData = null; store.historyError = ""; store.historyBusy = false;
  $("historyStart").value = store.historyQuery.start; $("historyEnd").value = store.historyQuery.end; $("historyStatus").value = store.historyQuery.status;
  $("historyQueryError").hidden = true;
  resetMessageDraft();
  store.activePage = page;
  store.activeAccountId = accountId;
  store.state = null;
  if (page === "accounts") store.accountStateError = "";
  if (page === "messages") {
    updateMessageControls();
    el.messageSavedBadge.textContent = "正在读取…";
    el.messageSavedBadge.dataset.unsaved = "false";
    $("messageTextCount").textContent = "— 条";
    el.messageImageCount.textContent = "— / 10 张";
    $("messageRuleSummary").textContent = "正在读取发送规则…";
    $("messageAccountFooter").textContent = "正在读取当前账户…";
  }
  store.scheduleDraft = null;
  store.scheduleError = "";
  if (page === "system") {
    el.credBadge.textContent = "正在读取…"; el.credBadge.dataset.health = "unknown";
    el.credState.dataset.health = "unknown"; el.credStateText.textContent = "最近检查：尚未读取";
    $("credentialCardTitle").textContent = "正在读取账户…";
    $("systemAccountFooter").textContent = "正在读取当前账户…";
    $("credentialFeedback").hidden = $("retrySystemLoad").hidden = true;
    updateCredentialControls();
  }
  if (page === "tasks") {
    el.scheduleHour.value = "";
    el.scheduleMinute.value = "";
    el.scheduleHour.disabled = el.scheduleMinute.disabled = el.saveSchedule.disabled = true;
    $("scheduleToggle").disabled = true;
    $("scheduleToggle").setAttribute("aria-checked", "false");
    $("scheduleActiveBadge").textContent = "正在读取";
    $("scheduleActiveBadge").dataset.enabled = "false";
    $("scheduleNextDate").textContent = "";
    el.scheduleEnabled.textContent = "正在读取设置…";
    el.scheduleEnabled.dataset.tone = "pending";
    el.scheduleNextCard.textContent = "—";
    el.taskRecentList.innerHTML = '<tr><td colspan="4" class="history-empty-cell">正在读取运行记录…</td></tr>';
    el.taskWeekStrip.replaceChildren();
    el.taskWeekRange.textContent = "正在读取…";
    el.weekDelivered.textContent = el.weekComplete.textContent = el.weekFailed.textContent = "—";
    $("weekUnknown").hidden = true;
    $("weekUnknown").textContent = "";
    el.scheduleHint.hidden = true;
    el.scheduleHint.textContent = "";
    el.scheduleCountdown.textContent = "尚未读取";
    el.scheduleState.textContent = "状态未知";
    el.taskSendBtn.disabled = true;
    $("taskAccountFooter").textContent = "正在读取当前账户…";
    el.scheduleNote.hidden = true;
  }
  live.stamped.clear(); live.failed.clear(); live.done.clear(); live.current = null; live.action = null;
  store.editIndex = null; store.armedDelete = null; store.editingAccount = null;

  applyPageChrome();
  el.accountWorkspace.hidden = false;
  if (page === "friends") {
    el.albumGrid.replaceChildren();
    $("friendsLoadError").hidden = true;
    $("friendsListMeta").textContent = "正在读取好友…";
    document.querySelector(".friends-pagination").hidden = true;
    el.toggleAddFriend.disabled = true;
    $("syncFriendsBtn").disabled = true;
  }
  el.todayCount.textContent = "—";
  el.runBadgeTitle.textContent = "正在读取今日进度…";
  el.runBadgeDetail.textContent = "正在读取当前账户的数据";
  el.runBadge.dataset.tone = "idle";
  el.homeFriendList.replaceChildren();
  el.homeRecentSummary.replaceChildren();
  $("homeFriendMeta").textContent = "正在读取好友…";
  $("headerSchedule").textContent = "正在读取任务…";
  el.sendBtn.disabled = true;
  el.dryRunBtn.disabled = true;
  $("homeRecentDetail").disabled = true;
  if (!$("headerAccount").querySelector("option[value]")) $("headerAccount").replaceChildren();
  if (![...$("headerAccount").options].some((option) => option.value === accountId)) $("headerAccount").add(new Option(accountId, accountId));
  $("headerAccount").value = accountId;
  const activeView = document.querySelector(`[data-page-view="${page}"]`);
  if (activeView) {
    void activeView.offsetWidth;
    activeView.classList.add("is-entering");
  }
  window.scrollTo({ top: 0, behavior: "auto" });
  if (page === "accounts") loadOverview();
  if (page === "system") renderHistory();

  api(`/api/state?accountId=${encodeURIComponent(accountId)}`).then((payload) => {
    if (sequence !== store.routeSequence || store.activeAccountId !== accountId) return;
    store.state = payload;
    if (page === "accounts") store.accountStateError = "";
    render();
  }).catch((error) => {
    if (sequence !== store.routeSequence) return;
    if (page === "accounts") {
      store.state = null;
      store.accountStateError = "当前账户的运行时间未载入，请刷新重试。";
      el.sidebarRunStatus.textContent = "账户状态未载入";
      renderAccounts();
      applyPageChrome();
    } else {
      el.runBadgeTitle.textContent = "账户读取失败";
      el.runBadgeDetail.textContent = "请刷新页面重试，或切换其他账户。";
      el.runBadge.dataset.tone = "danger";
      $("homeFriendMeta").textContent = "好友数据未载入";
      $("headerSchedule").textContent = "任务状态未知";
      if (page === "system") {
        store.credentialError = "账户状态读取失败，请重新读取。";
        $("credentialCardTitle").textContent = accountId;
        el.credBadge.textContent = "状态未知"; el.credBadge.dataset.health = "unknown";
        el.credStateText.textContent = "最近检查：无法读取";
        $("credentialFeedback").textContent = store.credentialError; $("credentialFeedback").hidden = false;
        $("retrySystemLoad").hidden = false;
        $("systemAccountFooter").textContent = `当前账户：${accountId}（状态未载入）`;
        updateCredentialControls();
      }
      if (page === "messages") {
        store.messageSaveError = `消息读取失败：${error.message}`;
        updateMessageControls();
        el.messageSavedBadge.textContent = "读取失败";
        el.messageSavedBadge.dataset.tone = "error";
        $("messageRuleSummary").textContent = "发送规则未载入";
        $("retryMessagesLoad").hidden = false;
        $("messageAccountFooter").textContent = `当前账户：${accountId}（数据未载入）`;
      }
      if (page === "tasks") {
        $("scheduleActiveBadge").textContent = "读取失败";
        el.scheduleEnabled.textContent = "读取失败";
        el.scheduleEnabled.dataset.tone = "error";
        el.taskSendBtn.disabled = true;
        el.taskWeekRange.textContent = "本周数据未载入";
        el.taskRecentList.innerHTML = '<tr><td colspan="4" class="history-empty-cell">运行记录读取失败，请重新读取。</td></tr>';
        $("taskAccountFooter").textContent = `当前账户：${accountId}（数据未载入）`;
        el.scheduleNote.hidden = false;
        el.scheduleNote.dataset.tone = "error";
        el.scheduleNoteText.textContent = `运行数据读取失败：${error.message}。`;
        $("retryTasksLoad").hidden = false;
      }
      if (page === "friends") {
        $("friendsLoadError").hidden = false;
        $("friendsLoadErrorText").textContent = `好友数据读取失败：${error.message}`;
        $("friendsListMeta").textContent = "好友数据未载入";
      }
      flash(`读取账号失败：${error.message}`);
    }
  });
  connect();
}

function render() {
  if (!store.state) return;
  const state = store.state;
  const friends = state.friends || [];
  const running = state.running;
  const sending = running ? running.action === "send" : Boolean(state.lastRun && !state.lastRun.dryRun);
  const stamped = new Set(state.stamped || []);
  if (sending) {
    live.stamped.forEach((alias) => {
      const match = ALIAS_RE.exec(alias);
      if (match) stamped.add(Number(match[1]) - 1);
    });
  }

  const counts = { sent: 0, pending: 0, failed: 0, unknown: 0, paused: 0 };
  friends.forEach((_, index) => { counts[friendStatus(index, stamped)] += 1; });
  const total = friends.length - (counts.paused || 0);
  const progress = total ? Math.round((counts.sent / total) * 100) : 0;

  applyPageChrome();
  el.todayCount.textContent = `${counts.sent} / ${total}`;
  el.progressPercent.textContent = `${progress}%`;
  el.todayProgressBar.style.width = `${progress}%`;
  el.todayProgress.dataset.complete = String(total > 0 && counts.sent >= total);
  el.todayProgress.setAttribute("aria-valuemax", String(total));
  el.todayProgress.setAttribute("aria-valuenow", String(counts.sent));
  const lastStamp = asDate(state.lastRun?.finishedAt);
  el.lastRunStat.textContent = running
    ? "正在运行"
    : lastStamp
      ? sameDay(lastStamp, nowDate()) ? formatClock(lastStamp) : formatWhen(state.lastRun.finishedAt)
      : "暂无记录";
  el.nextRunStat.textContent = state.accountEnabled !== false && state.schedule?.present ? state.schedule.next || "—" : "未启用";

  renderRunBadge(running, counts, total);
  renderStatus(running);
  renderWeekStrip(counts);
  renderHomeFriends(friends, stamped, running, counts);
  renderHomeRecent(state.runHistory || []);
  renderAlbum(friends, stamped, running);
  if (ruleDialog.open) updateRuleControls();
  renderMessage();
  renderSchedule();
  renderCredential();
  renderHistory();
  renderTaskRecent();
  renderAccounts();
  updateIndicators(running);
  syncAccountLinks();
  maybeShowWelcome();
}

async function run(action) {
  live.stamped.clear();
  live.failed.clear();
  live.done.clear();
  live.current = null;
  live.action = action;
  flash("");
  try {
    await api("/api/action", { action });
    if (action === "login") flash("浏览器已打开，请用抖音 App 扫码登录", "quiet", 6000);
  } catch (error) {
    live.action = null;
    flash(error.message);
  }
}

function connect() {
  if (store.source) store.source.close();
  const subscribedAccount = store.activeAccountId;
  store.source = new EventSource(subscribedAccount ? `/api/stream?accountId=${encodeURIComponent(subscribedAccount)}` : "/api/stream");
  store.source.onmessage = (event) => {
    if (subscribedAccount !== store.activeAccountId) return;
    let payload;
    try { payload = JSON.parse(event.data); } catch { return; }
    if (subscribedAccount && ((payload.accountId && payload.accountId !== subscribedAccount) || (payload.type === "done" && payload.action === "send-all"))) return;
    handle(payload);
  };
  store.source.onerror = () => { /* EventSource reconnects automatically. */ };
}

function handle(payload) {
  switch (payload.type) {
    case "state":
      if (payload.accountId !== store.activeAccountId || !payload.state) return;
      store.state = payload.state;
      render();
      break;
    case "started":
      live.stamped.clear();
      live.failed.clear();
      live.done.clear();
      live.current = null;
      live.action = payload.action;
      if (store.state) store.state.running = { action: payload.action, startedAt: payload.startedAt };
      render();
      if (store.activePage === "accounts") loadOverview({ silent: true });
      break;
    case "target":
      live.current = payload.alias;
      render();
      break;
    case "stamp":
      live.done.add(payload.alias);
      if (payload.ok) {
        if (store.state?.running?.action === "send") live.stamped.add(payload.alias);
        live.failed.delete(payload.alias);
      } else {
        live.failed.add(payload.alias);
      }
      live.current = null;
      render();
      break;
    case "done": {
      const { code, summary, error, action } = payload;
      if (action === "health-check") {
        flash(code === 0 ? "本次登录检查可用，检查过程没有发送消息" : "登录检查未通过，请查看上方登录状态中的原因", code === 0 ? "quiet" : "error", 5000);
      }
      else if (code !== 0 && error) flash(`${action === "login" ? "扫码" : "运行"}没有完成：${error}`);
      else if (action === "login" && code === 0) flash("扫码登录完成，登录凭证已更新", "quiet", 5000);
      else if (summary && action === "send") flash(`投递结束：${summary.ok} 位已确认送达${summary.failed ? `，${summary.failed} 位失败` : ""}${summary.unknown ? `，${summary.unknown} 位待核对` : ""}`, summary.failed || summary.unknown ? "error" : "quiet", 6000);
      else if (code !== 0) flash("任务已停下，可展开运行历史查看结果");
      else if (summary) flash(action === "dry-run"
        ? `检查完成：好友定位与消息输入框通过 ${summary.ok} 位${summary.failed ? `，未通过 ${summary.failed} 位` : ""}`
        : `投递完成：${summary.ok} 位已发${summary.failed ? `，${summary.failed} 位没成功` : ""}`, "quiet", 6000);
      if (store.state) store.state.running = null;
      live.action = null;
      render();
      api(`/api/state?accountId=${encodeURIComponent(store.activeAccountId)}`).then((nextState) => {
        if (store.activeAccountId === nextState.accountId) { store.state = nextState; render(); }
      }).catch(() => {});
      if (store.activePage === "accounts") loadOverview({ silent: true });
      break;
    }
  }
}

function refreshState() {
  if (!store.state) return;
  api(`/api/state?accountId=${encodeURIComponent(store.activeAccountId)}`).then((nextState) => {
    if (nextState.accountId === store.activeAccountId) { store.state = nextState; render(); }
  }).catch(() => {});
}

function paintClock() {
  if (!store.state) return;
  if (store.activePage === "home") applyPageChrome();
  updateCountdown();
}

// 注册跨模块回调
hooks.render = render;
hooks.refreshState = refreshState;
hooks.loadOverview = loadOverview;
hooks.showRoute = showRoute;
hooks.applyPageChrome = applyPageChrome;
hooks.run = run;
hooks.openFriendRule = openFriendRule;
hooks.openReview = openReview;
hooks.openRunDetail = openRunDetail;
hooks.renderCredential = renderCredential;

// ---------------------------------------------------------------- wiring
fillTimeOptions();
bindFriendsEvents();
bindReviewEvents();
bindMessagesEvents();
bindTasksEvents();
bindSystemEvents();
bindAccountsEvents();

el.flash.addEventListener("click", () => flash(""));
el.dryRunBtn.addEventListener("click", () => run("dry-run"));
el.stopBtn.addEventListener("click", () => {
  api("/api/action/stop", {}).catch((error) => flash(error.message));
});

window.addEventListener("hashchange", showRoute);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  refreshState();
  if (store.activePage === "accounts") loadOverview({ silent: true });
});
setInterval(paintClock, 30_000);
setInterval(() => {
  if (store.activePage === "accounts") loadOverview({ silent: true });
}, 6000);
showRoute();
