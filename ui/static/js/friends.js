import {
  $,
  api,
  el,
  flash,
  formatFull,
  friendsPageSize,
  hooks,
  iconMarkup,
  imageUrl,
  live,
  pad,
  readImageBase64,
  store,
} from "./store.js";
import { compareFriendStreaks, friendStatus, latestFriendSendTime, statusBadge } from "./home.js";

export const ruleDialog = $("friendRuleDialog");
const ruleHome = document.createComment("friend rule modal home");
ruleDialog.before(ruleHome);

export const syncDialog = $("syncFriendsDialog");

export function closeAddFriend() {
  el.addForm.hidden = true;
  el.toggleAddFriend.setAttribute("aria-expanded", "false");
  el.newFriend.value = "";
}

export function renderFriendSummary(total, counts) {
  const filters = [
    ["all", "全部", total],
    ["sent", "已发送", counts.sent],
    ["pending", "待发送", counts.pending],
    ["unknown", "待核对", counts.unknown],
  ];
  $("friendFailedCount").textContent = String(counts.failed);
  $("friendPausedCount").textContent = String(counts.paused || 0);
  const extraLabel = store.friendFilter === "failed" ? `失败 ${counts.failed}` : store.friendFilter === "paused" ? `已暂停 ${counts.paused || 0}` : "更多状态";
  $("friendMoreFilter").replaceChildren(document.createTextNode(extraLabel + " "));
  $("friendMoreFilter").insertAdjacentHTML("beforeend", iconMarkup("i-chevron-down", "i i--sm"));
  $("friendMoreFilter").dataset.active = String(["failed", "paused"].includes(store.friendFilter));
  $("friendFilterMenu").querySelectorAll("button").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.friendFilter === store.friendFilter)));
  el.friendSummary.textContent = "";
  filters.forEach(([key, label, count]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.friendFilter = key;
    button.setAttribute("aria-pressed", String(store.friendFilter === key));
    button.append(document.createTextNode(label));
    const number = document.createElement("b");
    number.textContent = String(count);
    button.append(number);
    button.addEventListener("click", () => {
      store.friendFilter = key;
      el.friendStatusFilter.value = key;
      hooks.render();
    });
    el.friendSummary.append(button);
  });
}

export function renderAlbum(friends, stamped, running) {
  const state = store.state;
  el.albumGrid.textContent = "";
  const counts = { sent: 0, pending: 0, failed: 0, unknown: 0, paused: 0 };
  friends.forEach((name, index) => { counts[friendStatus(index, stamped)] += 1; });
  renderFriendSummary(friends.length, counts);
  const query = el.friendSearch.value.trim().toLocaleLowerCase();
  const filter = el.friendStatusFilter.value;
  const visible = friends
    .map((name, index) => ({ name, index, status: friendStatus(index, stamped) }))
    .filter((item) => (!query || item.name.toLocaleLowerCase().includes(query)) && (filter === "all" || filter === item.status)).sort(compareFriendStreaks);

  const pageKey = JSON.stringify([store.activeAccountId, query, filter]);
  if (pageKey !== store.friendPageKey) { store.friendPage = 1; store.friendPageKey = pageKey; }
  const pageCount = Math.max(1, Math.ceil(visible.length / friendsPageSize));
  store.friendPage = Math.max(1, Math.min(store.friendPage, pageCount));
  document.querySelector(".friends-pagination").hidden = !visible.length;
  $("friendsPrevPage").disabled = store.friendPage <= 1;
  $("friendsNextPage").disabled = store.friendPage >= pageCount;
  $("friendsPageInfo").textContent = `${store.friendPage} / ${pageCount}`;
  $("friendsListMeta").textContent = query || filter !== "all" ? `显示 ${visible.length} / ${friends.length} 位好友` : `共 ${friends.length} 位好友`;
  if (!visible.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 5;
    cell.className = "history-empty-cell";
    cell.textContent = friends.length ? "没有符合条件的好友。" : "还没有好友，点击「同步聊天列表」勾选添加，也可以手动添加。";
    row.append(cell);
    el.albumGrid.append(row);
    return;
  }

  visible.slice((store.friendPage - 1) * friendsPageSize, store.friendPage * friendsPageSize).forEach(({ name, index, status }) => {
    const alias = `好友${pad(index + 1)}`;
    const processing = running && live.current === alias;
    const row = document.createElement("tr");
    row.dataset.friendName = name;
    row.dataset.selected = String(ruleDialog.open && store.ruleAccount === store.activeAccountId && store.ruleName === name);
    row.addEventListener("click", (event) => {
      if (!event.target.closest("button, a, input, details, [role=button], [contenteditable=true], [popover]")) openFriendRule(name);
    });

    const friendCell = document.createElement("td");
    friendCell.dataset.label = "好友";
    const cellWrap = document.createElement("div");
    cellWrap.className = "friend-cell";
    const avatar = document.createElement("span");
    avatar.className = `avatar friend-avatar friend-avatar--${index % 6}`;
    avatar.textContent = Array.from(name)[0] || "友";
    avatar.setAttribute("aria-hidden", "true");
    const copy = document.createElement("div");
    copy.className = "friend-copy";
    const title = document.createElement("b");
    title.textContent = name;
    title.title = "双击改名";
    title.tabIndex = 0;
    title.setAttribute("role", "button");
    title.setAttribute("aria-label", `${name}，按 Enter 改名`);
    title.addEventListener("dblclick", () => startRename(row, title, index));
    title.addEventListener("keydown", (event) => {
      if (store.editIndex === null && (event.key === "Enter" || event.key === "F2")) {
        event.preventDefault();
        startRename(row, title, index);
      }
    });
    const small = document.createElement("small");
    small.textContent = state.friendRules?.[name]?.enabled === false ? "已暂停自动发送" : state.friendRules?.[name]?.mode === "custom" ? "使用专属消息" : "沿用默认消息";
    const sparkDetails = document.createElement("details");
    sparkDetails.className = "friend-spark-details";
    const spark = document.createElement("summary");
    spark.className = "friend-spark";
    const observation = state.friendStreaks?.[name];
    spark.dataset.status = observation?.status || "unknown";

    spark.textContent = ["observed", "local"].includes(observation?.status) ? `${observation.days} 天` : observation?.status === "stale" ? "待更新" : "未知";
    spark.setAttribute("aria-label", `火花${spark.textContent}`);
    spark.title = observation?.observedAt ? `本地累计 · 基准读取于 ${formatFull(observation.observedAt)}` : "页面尚未读取到可确认的火花天数，可同步聊天列表更新；未知不代表没有火花";
    const sparkInfo = document.createElement("p");
    sparkInfo.textContent = observation?.observedAt ? `抖音页面读取基准于 ${formatFull(observation.observedAt)}。${observation.countedDays ? `已累计 ${observation.countedDays} 个成功发送日。` : ""}之后每天确认发送成功加 1，同一天只加一次。这是本地累计值。` : "尚未读取到可确认的火花天数，请同步聊天列表更新。未知不代表没有火花。";
    sparkDetails.append(spark, sparkInfo);
    const metadata = document.createElement("div");
    metadata.className = "friend-metadata";
    metadata.append(small);
    spark.prepend(document.createRange().createContextualFragment(iconMarkup("i-flame", "i i--xs")));
    copy.append(title, sparkDetails);

    cellWrap.append(avatar, copy);
    friendCell.append(cellWrap);

    const statusCell = document.createElement("td");
    statusCell.dataset.label = "状态";
    statusCell.append(statusBadge(processing ? "processing" : status));

    const timeCell = document.createElement("td");
    timeCell.dataset.label = "最近发送";
    timeCell.className = `friend-time${status === "pending" ? " is-empty" : ""}`;
    timeCell.textContent = latestFriendSendTime(index, "success") || "—";

    const actionCell = document.createElement("td");
    actionCell.dataset.label = "操作";
    const actions = document.createElement("div");
    actions.className = "row-actions";
    const ruleButton = document.createElement("button");
    ruleButton.type = "button";
    ruleButton.className = "friend-rule-link";
    ruleButton.textContent = state.friendRules?.[name]?.mode === "custom" ? "专属消息" : "默认消息";
    ruleButton.setAttribute("aria-label", `设置 ${name} 的消息规则`);
    ruleButton.addEventListener("click", () => openFriendRule(name));
    const ruleCell = document.createElement("td");
    ruleCell.dataset.label = "消息规则";
    ruleCell.append(ruleButton);
    if (status === "unknown") {
      const review = document.createElement("button");
      review.type = "button";
      review.className = "row-action";
      review.textContent = "核对结果";
      review.addEventListener("click", () => hooks.openReview());
      actions.append(review);
    }
    const edit = document.createElement("button");
    edit.type = "button";
    edit.className = "row-action";
    edit.innerHTML = `${iconMarkup("i-edit", "i i--xs")}<span>改名</span>`;
    edit.title = `修改 ${name} 的昵称`;
    edit.setAttribute("aria-label", `修改 ${name} 的昵称`);
    edit.addEventListener("click", () => startRename(row, title, index));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "row-action delete";
    remove.innerHTML = `${iconMarkup("i-trash", "i i--xs")}<span>删除</span>`;
    remove.title = `删除好友 ${name}`;
    remove.setAttribute("aria-label", `删除好友 ${name}`);
    remove.addEventListener("click", () => removeFriend(index, remove));
    const more = document.createElement("button");
    more.type = "button";
    more.className = "friend-more";
    more.innerHTML = iconMarkup("i-more");
    more.setAttribute("aria-label", `${name}的更多操作`);
    more.setAttribute("aria-expanded", "false");
    const menu = document.createElement("div");
    menu.className = "friend-row-menu";
    menu.popover = "auto";
    menu.setAttribute("aria-label", `${name}的操作`);
    menu.append(edit, remove);
    more.addEventListener("click", () => {
      if (menu.matches(":popover-open")) { menu.hidePopover(); return; }
      menu.showPopover();
      positionFriendMenu(menu, more);
    });
    menu.addEventListener("toggle", (event) => more.setAttribute("aria-expanded", String(event.newState === "open")));
    edit.addEventListener("click", () => menu.hidePopover());
    edit.disabled = Boolean(running);
    remove.disabled = Boolean(running);
    actions.append(more, menu);
    actionCell.append(actions);

    row.append(friendCell, statusCell, timeCell, ruleCell, actionCell);
    el.albumGrid.append(row);
  });
}

export async function startRename(row, title, index) {
  if (store.editIndex !== null) return;
  const accountId = store.activeAccountId;
  if (!await requestRuleClose(false) || accountId !== store.activeAccountId || !row.isConnected) return;
  store.editIndex = index;
  title.contentEditable = "true";
  title.setAttribute("role", "textbox");
  title.setAttribute("aria-label", "编辑好友昵称，按 Enter 保存，按 Escape 取消");
  title.setAttribute("aria-multiline", "false");
  title.focus();
  const range = document.createRange();
  range.selectNodeContents(title);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);

  let finished = false;
  const finish = async (commit) => {
    if (finished) return;
    finished = true;
    title.contentEditable = "false";
    store.editIndex = null;
    const next = title.textContent.trim();
    const friends = store.state.friends.slice();
    title.setAttribute("role", "button");
    title.setAttribute("aria-label", `${commit && next ? next : friends[index]}，按 Enter 改名`);
    title.removeAttribute("aria-multiline");
    if (commit && next && next !== friends[index]) {
      if (next.length > 32) {
        flash("好友昵称需为 1–32 个字符");
        title.textContent = friends[index];
        return;
      }
      if (friends.some((name, nameIndex) => nameIndex !== index && name === next)) {
        flash("已经有同名好友，请换一个昵称");
        title.textContent = friends[index];
        return;
      }
      friends[index] = next;
      const saved = await saveFriends(friends, `已把昵称改为「${next}」`, { renamedFrom: store.state.friends[index], renamedTo: next });
      if (!saved) title.textContent = store.state.friends[index];
    } else {
      title.textContent = friends[index];
    }
  };

  title.addEventListener("keydown", (event) => {
    if (event.key === "Enter") { event.preventDefault(); finish(true); }
    if (event.key === "Escape") { event.preventDefault(); finish(false); }
  }, { once: true });
  title.addEventListener("blur", () => { if (store.editIndex === index) finish(true); }, { once: true });
}

export function removeFriend(index, button) {
  const name = store.state.friends[index];
  if (store.armedDelete !== button) {
    if (store.armedDelete) {
      store.armedDelete.dataset.armed = "false";
      store.armedDelete.innerHTML = `${iconMarkup("i-trash", "i i--xs")}<span>删除</span>`;
    }
    store.armedDelete = button;
    button.dataset.armed = "true";
    button.innerHTML = `<span>确认删除</span>`;
    setTimeout(() => {
      if (store.armedDelete === button) {
        store.armedDelete = null;
        button.dataset.armed = "false";
        button.innerHTML = `${iconMarkup("i-trash", "i i--xs")}<span>删除</span>`;
      }
    }, 4000);
    return;
  }
  store.armedDelete = null;
  saveFriends(store.state.friends.filter((_, i) => i !== index), `已移除「${name}」`);
}

export async function saveFriends(friends, successMessage, extra = {}) {
  const accountId = store.activeAccountId;
  if (store.friendListSaving) return false;
  store.friendListSaving = true;
  el.addForm.querySelector('button[type="submit"]').disabled = true;
  try {
    const next = await api("/api/friends", { accountId, friends, ...extra });
    if (store.activeAccountId !== accountId) return false;
    store.state = next;
    if (ruleDialog.open && !friends.includes(store.ruleName)) finishRuleClose(false);
    hooks.render();
    if (successMessage) flash(successMessage, "quiet", 2600);
    return true;
  } catch (error) {
    if (store.activeAccountId === accountId) flash(error.message);
    return false;
  } finally {
    store.friendListSaving = false;
    el.addForm.querySelector('button[type="submit"]').disabled = Boolean(store.state?.running);
  }
}

export function holidayGreetings() {
  return {
    ...(store.state?.friendRules?.[store.ruleName]?.holidayGreetings || {}),
    ...Object.fromEntries([...$("friendHolidayCalendar").querySelectorAll("input")].map((input) => [input.dataset.holidayDate, input.value])),
  };
}

export function ruleDraft() {
  return JSON.stringify({
    enabled: $("friendRuleEnabled").checked,
    mode: $("friendRuleMode").value,
    texts: $("friendRuleTexts").value,
    strategy: $("friendRuleStrategy").value,
    holiday: $("friendHolidayEnabled").checked,
    holidayGreetings: holidayGreetings(),
    pictures: store.rulePictures.map((picture) => picture.path || picture.url),
  });
}

export function hasRuleChanges() {
  return ruleDialog.open && ruleDraft() !== store.ruleInitialDraft;
}

export function confirmRuleDiscard() {
  if (store.ruleDiscardPromise) return store.ruleDiscardPromise;
  const dialog = $("ruleDiscardDialog");
  store.ruleDiscardPromise = new Promise((resolve) => {
    store.ruleDiscardResolve = resolve;
    dialog.showModal();
    $("keepRuleEditing").focus();
  });
  return store.ruleDiscardPromise;
}

export function completeRuleDiscard(discard) {
  $("ruleDiscardDialog").close(discard ? "discard" : "keep");
  const resolve = store.ruleDiscardResolve;
  store.ruleDiscardResolve = null;
  store.ruleDiscardPromise = null;
  if (!discard && ruleDialog.open) ($("friendRuleCustom").hidden || $("friendRuleTexts").disabled ? $("friendRuleTitle") : $("friendRuleTexts")).focus({ preventScroll: true });
  if (resolve) resolve(discard);
}

export function updateRuleSelection() {
  document.querySelector(".friends-page").dataset.editorOpen = String(ruleDialog.open && ruleDialog.parentElement?.classList.contains("friends-page"));
  el.albumGrid.querySelectorAll("tr[data-friend-name]").forEach((row) => {
    row.dataset.selected = String(ruleDialog.open && store.ruleAccount === store.activeAccountId && row.dataset.friendName === store.ruleName);
  });
}

export function finishRuleClose(restoreFocus = true) {
  const name = store.ruleName;
  store.ruleEpoch += 1;
  store.rulePictures.forEach((picture) => { if (picture.url) URL.revokeObjectURL(picture.url); });
  store.rulePictures = [];
  $("friendRuleFiles").value = "";
  ruleDialog.close();
  updateRuleSelection();
  if (restoreFocus) restoreRuleFocus(name);
}

export function restoreRuleFocus(name) {
  const row = [...el.albumGrid.querySelectorAll("tr")].find((item) => item.dataset.friendName === name);
  const home = [...el.homeFriendList.querySelectorAll(".home-friend-more")].find((button) => button.getAttribute("aria-label") === `编辑${name}的消息规则`);
  const target = store.ruleOpener?.isConnected ? store.ruleOpener : row?.querySelector(".friend-rule-link") || home || el.friendSearch;
  target.focus({ preventScroll: true });
}

export async function requestRuleClose(restoreFocus = true) {
  if (!ruleDialog.open) return true;
  if (store.ruleSaving) { flash("正在保存好友设置，请稍候", "quiet"); return false; }
  if (hasRuleChanges() && !await confirmRuleDiscard()) return false;
  finishRuleClose(restoreFocus);
  return true;
}

export function updateRuleControls() {
  const busy = store.ruleSaving || Boolean(store.state?.running);
  ruleDialog.setAttribute("aria-busy", String(store.ruleSaving));
  ruleDialog.querySelectorAll(".dialog-body input, .dialog-body textarea, .dialog-body select, .dialog-body button, #saveFriendRule").forEach((control) => { control.disabled = busy; });
  ["friendRuleTexts", "friendRuleStrategy", "friendRuleFiles"].forEach((id) => { $(id).disabled = busy || store.ruleUnsupported; });
  ruleDialog.querySelectorAll(".rule-gallery button").forEach((button) => { button.disabled = busy || store.ruleUnsupported; });
  $("friendRuleUpload").setAttribute("aria-disabled", String(busy || store.ruleUnsupported));
  $("friendRuleUpload").tabIndex = busy || store.ruleUnsupported ? -1 : 0;
  $("friendRuleLocked").hidden = !store.state?.running;
}

export function syncRuleSource() {
  const custom = $("friendRuleMode").value === "custom";
  $("friendRuleCustom").hidden = !custom;
  $("friendRuleSubtitle").textContent = custom ? "专属消息设置" : "每日消息设置";
  ruleDialog.querySelectorAll("[data-rule-source]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.ruleSource === $("friendRuleMode").value)));
}

export function positionFriendMenu(menu, trigger) {
  const rect = trigger.getBoundingClientRect();
  menu.style.left = `${Math.max(12, Math.min(innerWidth - menu.offsetWidth - 12, rect.right - menu.offsetWidth))}px`;
  menu.style.top = `${Math.max(12, Math.min(innerHeight - menu.offsetHeight - 12, rect.bottom + 6))}px`;
}

export function renderRulePictures() {
  $("friendRuleGallery").replaceChildren();
  $("friendRuleImageCount").textContent = `${store.rulePictures.length} / 10 张`;
  store.rulePictures.forEach((picture, index) => {
    const tile = document.createElement("div");
    tile.className = "image-tile";
    const img = document.createElement("img");
    img.src = picture.url || imageUrl(picture.path);
    img.alt = `专属图片 ${index + 1}`;
    const remove = document.createElement("button");
    remove.className = "image-remove";
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `移除专属图片 ${index + 1}`);
    remove.addEventListener("click", () => {
      if (picture.url) URL.revokeObjectURL(picture.url);
      store.rulePictures.splice(index, 1);
      renderRulePictures();
    });
    tile.append(img, remove);
    $("friendRuleGallery").append(tile);
  });
}

export async function openFriendRule(name) {
  if (!store.state || !store.state.friends?.includes(name)) return;
  if (ruleDialog.open && store.ruleName === name && store.ruleAccount === store.activeAccountId) return;
  const accountId = store.activeAccountId;
  const request = ++store.ruleOpenRequest;
  const opener = document.activeElement;
  if (!await requestRuleClose(false) || request !== store.ruleOpenRequest || accountId !== store.activeAccountId || !store.state?.friends?.includes(name)) return;
  store.ruleOpener = opener;
  store.ruleEpoch += 1;
  store.ruleName = name;
  store.ruleAccount = store.activeAccountId;
  const rule = store.state.friendRules?.[name] || { mode: "inherit", enabled: true, message: {} };
  const message = rule.message || {};
  const actual = (store.state.dispatchPreview || []).find((row) => row.name === name)?.message;
  const actualParts = [...(actual?.texts || []), ...(actual?.images || []).map(() => "[图片]")];
  $("friendRuleToday").textContent = rule.enabled === false ? "当前已暂停，恢复后才会发送。" : `今天已保存的发送内容${actual?.mode === "random" ? "（随机候选）" : ""}：\n${actualParts.join("\n") || "请先配置可发送的消息"}`;
  $("friendRuleTitle").textContent = name;
  $("friendRuleAccount").textContent = `当前账户：${store.state.accountName || store.activeAccountId}`;
  $("friendHolidayEnabled").checked = rule.holidayEnabled !== false;
  $("friendHolidayDetails").open = false;
  $("friendTodayDetails").open = false;
  $("friendHolidayCalendar").replaceChildren();
  (rule.upcoming || []).forEach((row) => {
    const item = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = `${row.date} · ${row.name}`;
    const greeting = document.createElement("input");
    greeting.type = "text";
    greeting.className = "holiday-greeting-input";
    greeting.dataset.holidayDate = row.date;
    greeting.value = row.text;
    greeting.maxLength = 500;
    greeting.setAttribute("aria-label", `${row.name}祝福语`);
    item.append(label, greeting);
    $("friendHolidayCalendar").append(item);
  });
  if (!rule.upcoming?.length) {
    const empty = document.createElement("li");
    empty.textContent = "暂无可编辑的节日";
    $("friendHolidayCalendar").append(empty);
  }
  $("friendRuleEnabled").checked = rule.enabled !== false;
  $("friendRuleMode").value = rule.mode;
  $("friendRuleTexts").value = (message.texts || []).join("\n");
  $("friendRuleStrategy").value = ["single", "random", "rotation", "sequence"].includes(message.mode) ? message.mode : "random";
  store.rulePictures = (message.images || []).map((path) => ({ path }));
  store.ruleUnsupported = rule.mode === "custom" && (rule.editable === false || (!(message.texts || []).length && !(message.images || []).length));
  $("friendRuleTexts").disabled = store.ruleUnsupported;
  $("friendRuleStrategy").disabled = store.ruleUnsupported;
  $("friendRuleFiles").disabled = store.ruleUnsupported;
  $("friendRuleStatus").hidden = !(rule.deferred || store.ruleUnsupported);
  $("friendRuleStatus").textContent = store.ruleUnsupported ? "这份消息含当前编辑器暂不支持的表情或组合，将保留原设置；仍可暂停、恢复或改为沿用默认消息。" : "今日已尝试发送，消息修改从明天生效";
  store.ruleDefaultNotice = $("friendRuleStatus").hidden ? "" : $("friendRuleStatus").textContent;
  syncRuleSource();
  renderRulePictures();
  updateRuleControls();
  store.ruleInitialDraft = ruleDraft();
  if (store.activePage === "friends" && innerWidth > 900) {
    document.querySelector(".friends-page").append(ruleDialog);
    ruleDialog.show();
  } else {
    ruleHome.after(ruleDialog);
    ruleDialog.showModal();
  }
  updateRuleSelection();
  $("friendRuleTitle").focus({ preventScroll: true });
}

export function syncStatus(text, error = false) {
  $("syncFriendsStatus").textContent = text;
  $("syncFriendsStatus").dataset.tone = error ? "error" : "";
}

export function renderSyncChoices() {
  const query = $("syncFriendsSearch").value.trim().toLocaleLowerCase();
  const existing = new Set(store.state?.friends || []);
  const rows = (store.syncResult?.contacts || []).filter((row) => row.name.toLocaleLowerCase().includes(query));
  const list = $("syncFriendsList");
  list.replaceChildren();
  rows.forEach((row) => {
    const saved = existing.has(row.name);
    const li = document.createElement("li");
    const label = document.createElement("label");
    label.className = "sync-choice";
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = saved || store.syncSelection.has(row.name);
    check.disabled = saved || !row.selectable || store.syncBusy;
    check.setAttribute("aria-label", row.name);
    check.addEventListener("change", () => {
      if (check.checked) store.syncSelection.add(row.name);
      else store.syncSelection.delete(row.name);
      updateSyncCount();
    });
    const avatar = document.createElement("span");
    avatar.className = "sync-avatar";
    avatar.textContent = Array.from(row.name)[0];
    avatar.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "sync-name";
    const title = document.createElement("strong");
    title.textContent = row.name;
    const hint = document.createElement("small");
    hint.textContent = saved ? "已在好友名单中" : row.reason || "可添加 · 聊天会话";
    if (row.selectable && Number.isInteger(row.streakDays) && row.streakSource === "chat-list-dom-v1") hint.textContent += ` · 火花 ${row.streakDays} 天（页面读取）`;
    name.append(title, hint);
    label.append(check, avatar, name);
    li.append(label);
    list.append(li);
  });
  if (store.syncResult && !rows.length) {
    const empty = document.createElement("li");
    empty.className = "dialog-empty";
    empty.textContent = query ? "没有匹配的聊天名称，试试其他关键词。" : "未读取到聊天会话，可重新同步或手动添加好友。";
    list.append(empty);
  }
  $("syncFriendsTools").hidden = !store.syncResult?.contacts?.length;
  list.hidden = !store.syncResult;
  updateSyncCount();
}

export function updateSyncCount() {
  const count = store.syncSelection.size;
  $("syncFriendsCount").textContent = `已选 ${count} 位 · 现有 ${store.state?.friends?.length || 0} 位`;
  $("importSyncFriends").textContent = count ? `添加 ${count} 位好友` : "添加所选好友";
  $("importSyncFriends").disabled = store.syncBusy || count === 0;
  $("retrySyncFriends").disabled = store.syncBusy;
  syncDialog.setAttribute("aria-busy", String(store.syncBusy));
  const query = $("syncFriendsSearch").value.trim().toLocaleLowerCase();
  const eligible = (store.syncResult?.contacts || []).filter((row) => row.selectable && !(store.state?.friends || []).includes(row.name) && row.name.toLocaleLowerCase().includes(query));
  $("syncFriendsSelectAll").disabled = store.syncBusy || !eligible.length;
  $("syncFriendsSelectAll").textContent = eligible.length && eligible.every((row) => store.syncSelection.has(row.name)) ? "取消选择结果" : "选择本页结果";
}

export async function startSyncFriends() {
  const epoch = ++store.syncEpoch;
  const accountId = store.syncAccount;
  clearTimeout(store.syncTimer);
  store.syncResult = null;
  store.syncSelection.clear();
  store.syncBusy = true;
  $("syncFriendsSearch").value = "";
  $("syncFriendsLogin").hidden = true;
  syncStatus("正在读取，可关闭窗口稍后查看。");
  renderSyncChoices();
  if (!store.state?.credential?.present) {
    store.syncBusy = false;
    syncStatus("请先登录当前抖音账户，再回来同步聊天列表。", true);
    $("syncFriendsLogin").hidden = false;
    updateSyncCount();
    return;
  }
  try {
    const alreadyRunning = store.state?.running?.action === "sync-friends";
    const started = alreadyRunning ? null : await api("/api/action", { action: "sync-friends", accountId });
    if (epoch !== store.syncEpoch) return;
    const scanId = started?.scanId;
    const deadline = Date.now() + 150000;
    const poll = async () => {
      if (epoch !== store.syncEpoch || accountId !== store.activeAccountId || !syncDialog.open) return;
      try {
        const response = await api(`/api/friends/sync?accountId=${encodeURIComponent(accountId)}`);
        if (epoch !== store.syncEpoch) return;
        const result = response.result;
        if (!response.running && result && (!scanId || result.scanId === scanId)) {
          if (result.error) throw new Error(result.error);
          store.syncBusy = false;
          store.syncResult = result;
          syncStatus(`已读取 ${result.contacts.length} 个会话${result.complete ? "。" : "，列表可能不完整。"}`);
          renderSyncChoices();
          hooks.refreshState();
          return;
        }
        if (!response.running || Date.now() > deadline) throw new Error("本次同步未完成，请检查登录状态或网络后重新同步。");
        store.syncTimer = setTimeout(poll, 1000);
      } catch (error) {
        if (epoch !== store.syncEpoch) return;
        store.syncBusy = false;
        syncStatus(error.message, true);
        $("syncFriendsLogin").hidden = false;
        updateSyncCount();
        hooks.refreshState();
      }
    };
    poll();
  } catch (error) {
    if (epoch !== store.syncEpoch) return;
    store.syncBusy = false;
    syncStatus(error.message, true);
    updateSyncCount();
  }
}

export function bindFriendsEvents() {
  $("keepRuleEditing").addEventListener("click", () => completeRuleDiscard(false));
  $("discardRuleChanges").addEventListener("click", () => completeRuleDiscard(true));
  $("ruleDiscardDialog").addEventListener("cancel", (event) => { event.preventDefault(); completeRuleDiscard(false); });
  $("friendMoreFilter").addEventListener("click", () => requestAnimationFrame(() => { if ($("friendFilterMenu").matches(":popover-open")) positionFriendMenu($("friendFilterMenu"), $("friendMoreFilter")); }));
  $("friendFilterMenu").addEventListener("click", (event) => {
    const button = event.target.closest("[data-friend-filter]");
    if (!button) return;
    store.friendFilter = button.dataset.friendFilter;
    el.friendStatusFilter.value = store.friendFilter;
    $("friendFilterMenu").hidePopover();
    hooks.render();
    $("friendMoreFilter").focus();
  });
  window.addEventListener("beforeunload", (event) => { if (hasRuleChanges() || store.ruleSaving) { event.preventDefault(); event.returnValue = ""; } });

  $("friendRuleMode").addEventListener("change", syncRuleSource);
  ruleDialog.querySelectorAll("[data-rule-source]").forEach((button) => button.addEventListener("click", () => { $("friendRuleMode").value = button.dataset.ruleSource; syncRuleSource(); }));
  $("closeFriendRule").addEventListener("click", () => requestRuleClose());
  $("cancelFriendRule").addEventListener("click", () => requestRuleClose());
  ruleDialog.addEventListener("cancel", (event) => { event.preventDefault(); requestRuleClose(); });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && ruleDialog.open && !ruleDialog.matches(":modal") && !document.querySelector("dialog:modal, :popover-open")) {
      event.preventDefault(); requestRuleClose();
    }
  });
  $("friendRuleUpload").addEventListener("keydown", (event) => { if ((event.key === "Enter" || event.key === " ") && !$("friendRuleFiles").disabled) { event.preventDefault(); $("friendRuleFiles").click(); } });
  $("friendRuleFiles").addEventListener("change", () => {
    const files = Array.from($("friendRuleFiles").files || []);
    if (store.rulePictures.length + files.length > 10 || files.some((file) => file.size > 8 * 1024 * 1024 || !["image/png", "image/jpeg", "image/gif", "image/webp"].includes(file.type))) {
      $("friendRuleStatus").hidden = false;
      $("friendRuleStatus").textContent = "最多 10 张图片，每张不超过 8 MB，支持 PNG、JPG、GIF 和 WebP。";
    } else {
      files.forEach((file) => store.rulePictures.push({ file, url: URL.createObjectURL(file) }));
      $("friendRuleStatus").textContent = store.ruleDefaultNotice;
      $("friendRuleStatus").hidden = !store.ruleDefaultNotice;
      renderRulePictures();
    }
    $("friendRuleFiles").value = "";
  });
  $("saveFriendRule").addEventListener("click", async () => {
    if ($("saveFriendRule").disabled) return;
    const accountId = store.ruleAccount;
    const epoch = store.ruleEpoch;
    store.ruleSaving = true;
    updateRuleControls();
    try {
      const mode = $("friendRuleMode").value;
      const enabled = $("friendRuleEnabled").checked;
      const texts = $("friendRuleTexts").value.split("\n").map((text) => text.trim()).filter(Boolean);
      const strategy = $("friendRuleStrategy").value;
      if (mode === "custom" && !store.ruleUnsupported && strategy === "single" && texts.length + store.rulePictures.length !== 1) throw new Error("固定发送只能保留一条文字或一张图片，请减少候选或切换发送规则");
      if (mode === "custom" && !store.ruleUnsupported && !texts.length && !store.rulePictures.length) throw new Error("请填写专属文字或添加一张图片");
      for (const picture of store.rulePictures) {
        if (!picture.file || mode !== "custom") continue;
        const uploaded = await api("/api/image", { accountId, name: picture.file.name, data: await readImageBase64(picture.file) });
        if (epoch !== store.ruleEpoch || accountId !== store.activeAccountId) return;
        picture.path = uploaded.path;
        delete picture.file;
      }
      const next = await api("/api/friends/rule", {
        accountId,
        name: store.ruleName,
        mode,
        enabled,
        texts,
        images: store.rulePictures.map((picture) => picture.path),
        strategy,
        preserveMessages: store.ruleUnsupported,
        holidayEnabled: $("friendHolidayEnabled").checked,
        holidayGreetings: holidayGreetings(),
      });
      if (epoch !== store.ruleEpoch || accountId !== store.activeAccountId) return;
      store.state = next;
      store.ruleSaving = false;
      const savedName = store.ruleName;
      finishRuleClose(false);
      hooks.render();
      restoreRuleFocus(savedName);
      flash("好友规则已保存，其他好友的设置已保留", "quiet", 3500);
    } catch (error) {
      if (epoch !== store.ruleEpoch) return;
      $("friendRuleStatus").hidden = false;
      $("friendRuleStatus").textContent = error.message;
    } finally {
      store.ruleSaving = false;
      if (epoch === store.ruleEpoch) updateRuleControls();
    }
  });

  $("syncFriendsBtn").addEventListener("click", () => {
    if (!store.state) return;
    store.syncAccount = store.activeAccountId;
    syncDialog.showModal();
    startSyncFriends();
  });
  $("closeSyncFriends").addEventListener("click", () => syncDialog.close());
  syncDialog.addEventListener("close", () => { ++store.syncEpoch; clearTimeout(store.syncTimer); });
  $("syncFriendsSearch").addEventListener("input", renderSyncChoices);
  $("retrySyncFriends").addEventListener("click", startSyncFriends);
  $("syncFriendsSelectAll").addEventListener("click", () => {
    const query = $("syncFriendsSearch").value.trim().toLocaleLowerCase();
    const eligible = (store.syncResult?.contacts || []).filter((row) => row.selectable && !(store.state?.friends || []).includes(row.name) && row.name.toLocaleLowerCase().includes(query));
    const clear = eligible.every((row) => store.syncSelection.has(row.name));
    eligible.forEach((row) => clear ? store.syncSelection.delete(row.name) : store.syncSelection.add(row.name));
    renderSyncChoices();
  });
  $("importSyncFriends").addEventListener("click", async () => {
    if (store.syncBusy || !store.syncSelection.size || !store.syncResult || store.syncAccount !== store.activeAccountId) return;
    const accountId = store.syncAccount;
    const epoch = store.syncEpoch;
    store.syncBusy = true;
    renderSyncChoices();
    try {
      const imported = await api("/api/friends/import", { accountId, scanId: store.syncResult.scanId, names: [...store.syncSelection] });
      if (epoch !== store.syncEpoch || accountId !== store.activeAccountId) return;
      store.state = imported.state;
      syncDialog.close();
      hooks.render();
      flash(`已添加 ${imported.added} 位好友，原有名单已保留`, "quiet", 4000);
    } catch (error) {
      if (epoch !== store.syncEpoch || accountId !== store.activeAccountId) return;
      syncStatus(error.message, true);
    } finally {
      if (epoch === store.syncEpoch && accountId === store.activeAccountId) {
        store.syncBusy = false;
        if (syncDialog.open) renderSyncChoices();
      }
    }
  });

  el.toggleAddFriend.addEventListener("click", () => {
    const opening = el.addForm.hidden;
    el.addForm.hidden = !opening;
    el.toggleAddFriend.setAttribute("aria-expanded", String(opening));
    if (opening) {
      requestAnimationFrame(() => {
        el.addForm.scrollIntoView({ block: "nearest", behavior: "smooth" });
        el.newFriend.focus();
      });
    } else {
      el.newFriend.value = "";
    }
  });
  el.cancelAddFriend.addEventListener("click", () => {
    closeAddFriend();
    el.toggleAddFriend.focus();
  });
  el.newFriend.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    closeAddFriend();
    el.toggleAddFriend.focus();
  });
  el.addForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = el.newFriend.value.trim();
    if (!name) return;
    if (name.length > 32) { flash("好友昵称需为 1–32 个字符"); return; }
    if (store.state.friends.includes(name)) { flash("这位好友已经在列表中了"); return; }
    const saved = await saveFriends(store.state.friends.concat(name), `已添加「${name}」`);
    if (saved) closeAddFriend();
  });

  $("friendsPrevPage").addEventListener("click", () => { store.friendPage -= 1; if (store.state) hooks.render(); });
  $("friendsNextPage").addEventListener("click", () => { store.friendPage += 1; if (store.state) hooks.render(); });
  $("retryFriendsLoad").addEventListener("click", () => hooks.showRoute());
  el.friendSearch.addEventListener("input", () => { if (store.state) hooks.render(); });
  el.friendStatusFilter.addEventListener("change", () => {
    store.friendFilter = el.friendStatusFilter.value;
    if (store.state) hooks.render();
  });

  document.addEventListener("click", (event) => {
    document.querySelectorAll(".friend-spark-details[open]").forEach((details) => {
      if (!details.contains(event.target)) details.open = false;
    });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") document.querySelectorAll(".friend-spark-details[open]").forEach((details) => { details.open = false; details.querySelector("summary").focus(); });
  });
}
