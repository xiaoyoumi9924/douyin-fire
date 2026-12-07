import {
  $,
  WEEKDAYS,
  api,
  asDate,
  el,
  flash,
  formatDuration,
  formatFull,
  formatWhen,
  hooks,
  iconMarkup,
  nowDate,
  pad,
  store,
} from "./store.js";

export function fillTimeOptions() {
  for (let hour = 0; hour < 24; hour += 1) el.scheduleHour.append(new Option(pad(hour), pad(hour)));
  for (let minute = 0; minute < 60; minute += 1) el.scheduleMinute.append(new Option(pad(minute), pad(minute)));
}

export function updateCountdown() {
  if (!store.state?.schedule) return;
  const schedule = store.state.schedule;
  if (!schedule.present) {
    el.scheduleCountdown.textContent = "尚未启用";
    return;
  }
  const now = new Date();
  const target = new Date(now);
  target.setHours(Number(schedule.hour), Number(schedule.minute), 0, 0);
  if (target.getTime() <= now.getTime()) target.setDate(target.getDate() + 1);
  const diff = Math.max(0, target.getTime() - now.getTime());
  const days = Math.floor(diff / 86400000);
  const hours = Math.floor((diff % 86400000) / 3600000);
  const minutes = Math.floor((diff % 3600000) / 60000);
  let text;
  if (diff < 60000) text = "即将开始";
  else if (days) text = `还有 ${days} 天 ${hours} 小时`;
  else if (hours) text = `还有 ${hours} 小时 ${minutes} 分`;
  else text = `还有 ${minutes} 分钟`;
  el.scheduleCountdown.textContent = text;
}

export function hasScheduleChanges() {
  return Boolean(
    store.scheduleDraft
    && store.scheduleDraft.accountId === store.activeAccountId
    && store.state
    && (store.scheduleDraft.hour !== Number(store.state.schedule?.hour) || store.scheduleDraft.minute !== Number(store.state.schedule?.minute))
  );
}

export function confirmScheduleDiscard() {
  if (store.scheduleDiscardResolve) return Promise.resolve(false);
  return new Promise((resolve) => {
    store.scheduleDiscardResolve = resolve;
    $("scheduleDiscardDialog").showModal();
    $("keepScheduleEditing").focus();
  });
}

export function finishScheduleDiscard(discard) {
  $("scheduleDiscardDialog").close();
  const resolve = store.scheduleDiscardResolve;
  store.scheduleDiscardResolve = null;
  if (!discard) el.scheduleHour.focus();
  resolve?.(discard);
}

export function changeScheduleDraft() {
  if (!store.state || store.scheduleSaving) return;
  store.scheduleDraft = { accountId: store.activeAccountId, hour: Number(el.scheduleHour.value), minute: Number(el.scheduleMinute.value) };
  store.scheduleError = "";
  renderSchedule();
}

export function renderSchedule() {
  const state = store.state;
  const schedule = state.schedule || {};
  const draft = store.scheduleDraft?.accountId === store.activeAccountId ? store.scheduleDraft : schedule;
  el.scheduleHour.value = Number.isInteger(Number(draft.hour)) && draft.hour != null ? pad(draft.hour) : "";
  el.scheduleMinute.value = Number.isInteger(Number(draft.minute)) && draft.minute != null ? pad(draft.minute) : "";
  const dirty = hasScheduleChanges();
  const busy = store.scheduleSaving || Boolean(state.running);
  el.scheduleHour.disabled = el.scheduleMinute.disabled = busy;
  el.saveSchedule.disabled = busy || !el.scheduleHour.value || !el.scheduleMinute.value;
  el.saveSchedule.textContent = store.scheduleSaving ? "正在保存…" : "保存设置";
  const tone = store.scheduleError ? "error" : store.scheduleSaving ? "pending" : dirty ? "warning" : schedule.present && schedule.commandMatches === false ? "warning" : schedule.present ? "saved" : "pending";
  const label = store.scheduleError ? "保存失败，请重试" : store.scheduleSaving ? "正在保存时间" : dirty ? "时间已修改，尚未保存" : schedule.present && schedule.commandMatches === false ? "计划任务需要修复" : schedule.present ? "当前设置已保存" : "尚未配置自动任务";
  el.scheduleEnabled.replaceChildren();
  el.scheduleEnabled.insertAdjacentHTML("beforeend", iconMarkup(tone === "saved" ? "i-check-circle" : tone === "warning" || tone === "error" ? "i-alert" : "i-clock"));
  el.scheduleEnabled.append(document.createTextNode(label));
  el.scheduleEnabled.dataset.tone = tone;
  const savedAt = asDate(schedule.savedAt);
  el.scheduleHint.textContent = savedAt ? `上次保存 ${formatWhen(schedule.savedAt)}` : "";
  el.scheduleHint.title = savedAt ? formatFull(schedule.savedAt) : "";
  el.scheduleHint.hidden = !store.scheduleError && !dirty;
  el.scheduleNextCard.textContent = state.accountEnabled === false ? "账户已停用" : schedule.present ? schedule.next || "—" : "未启用";
  const enabled = state.accountEnabled !== false && Boolean(schedule.present);
  $("scheduleToggle").disabled = busy;
  $("scheduleToggle").setAttribute("aria-checked", String(enabled));
  $("scheduleActiveBadge").dataset.enabled = String(enabled);
  $("scheduleActiveBadge").innerHTML = `${iconMarkup(enabled ? "i-check" : "i-clock")}<span>${enabled ? "已开启" : "未开启"}</span>`;
  const nextDate = new Date(nowDate());
  nextDate.setHours(Number(schedule.hour), Number(schedule.minute), 0, 0);
  if (nextDate <= nowDate()) nextDate.setDate(nextDate.getDate() + 1);
  $("scheduleNextDate").textContent = enabled && Number.isFinite(nextDate.getTime()) ? `${nextDate.getMonth() + 1}月${nextDate.getDate()}日 · 周${WEEKDAYS[nextDate.getDay()]}` : "";
  el.scheduleState.textContent = schedule.present ? "已启用" : "未启用";
  el.nextRunHint.textContent = schedule.present && state.accountEnabled !== false ? "每日自动运行" : "自动任务未启用";
  $("taskAccountFooter").textContent = `当前账户：${state.accountName || store.activeAccountId}`;
  let warning = store.scheduleError;
  if (!warning && schedule.present && schedule.unstableLocation) warning = "应用位于临时位置，退出后计划可能失效。请移到固定位置，再保存时间。";
  else if (!warning && schedule.present && schedule.commandMatches === false) warning = "系统计划指向旧位置，请保存时间修复。登记成功不代表未来一定执行。";
  el.scheduleNote.hidden = !warning;
  el.scheduleNote.dataset.tone = store.scheduleError ? "error" : "warning";
  el.scheduleNoteText.textContent = warning;
  $("retryTasksLoad").hidden = true;
  updateCountdown();
}

export function renderTaskRecent() {
  el.taskRecentList.textContent = "";
  const history = (store.state.runHistory || []).filter((run) => !run.dryRun && !run.messageScoped).slice(0, 4);
  if (!history.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "history-empty-cell";
    cell.textContent = "还没有正式运行记录。";
    row.append(cell);
    el.taskRecentList.append(row);
    return;
  }
  history.forEach((run) => {
    const results = Array.isArray(run.results) ? run.results : [];
    const succeeded = results.filter((item) => item.status === "success").length;
    const failed = results.filter((item) => item.status === "failed").length;
    const unknown = results.filter((item) => item.status === "unknown").length;

    const row = document.createElement("tr");
    const time = document.createElement("td");
    const detailButton = document.createElement("button");
    detailButton.type = "button"; detailButton.className = "task-run-detail";
    detailButton.textContent = formatWhen(run.finishedAt);
    detailButton.setAttribute("aria-label", `查看 ${formatWhen(run.finishedAt)} 的运行详情`);
    detailButton.addEventListener("click", () => hooks.openRunDetail(run));
    time.append(detailButton);
    time.title = formatFull(run.finishedAt);

    const resultCell = document.createElement("td");
    const result = document.createElement("div");
    result.className = "run-result";
    if (results.length > 0 && succeeded === results.length) {
      const all = document.createElement("span");
      all.className = "is-ok";
      all.innerHTML = `${iconMarkup("i-check")}全部送达`;
      result.append(all);
    } else {
      if (failed) {
        const bad = document.createElement("span"); bad.className = "is-bad";
        bad.innerHTML = `${iconMarkup("i-x")}<span>${succeeded} 成功 · ${failed} 失败</span>`;
        result.append(bad);
      } else {
        const good = document.createElement("span"); good.className = "is-ok";
        good.textContent = results.length ? `成功 ${succeeded}` : "无结果"; result.append(good);
      }
      if (unknown) {
        const warn = document.createElement("span"); warn.className = "is-muted";
        warn.textContent = `待核对 ${unknown}`; result.append(warn);
      }
    }
    resultCell.append(result);

    const friends = document.createElement("td");
    friends.className = "run-friends";
    friends.textContent = `${results.length} 位`;

    const duration = document.createElement("td");
    duration.className = "run-duration";
    duration.textContent = formatDuration(run.durationSeconds);

    row.append(time, resultCell, friends, duration);
    el.taskRecentList.append(row);
  });
}

export function bindTasksEvents() {
  $("scheduleToggle").addEventListener("click", async () => {
    if (!store.state || store.scheduleSaving || $("scheduleToggle").disabled) return;
    const accountId = store.activeAccountId;
    const enable = !(store.state.accountEnabled !== false && store.state.schedule?.present);
    store.scheduleSaving = true; store.scheduleError = ""; renderSchedule();
    try {
      if (enable && !store.state.schedule?.present) {
        // Install the last saved time; preserve any unsaved time draft.
        store.state = await api("/api/schedule", { accountId, hour: Number(store.state.schedule?.hour ?? 7), minute: Number(store.state.schedule?.minute ?? 0) });
      }
      if (enable !== (store.state.accountEnabled !== false)) await api("/api/accounts/update", { accountId, enabled: enable });
      const next = await api(`/api/state?accountId=${encodeURIComponent(accountId)}`);
      if (accountId === store.activeAccountId) { store.state = next; store.overview = null; }
      flash(enable ? "当前账户自动运行已开启" : "当前账户自动运行已暂停", "quiet");
    } catch (error) {
      if (accountId === store.activeAccountId) store.scheduleError = error.message;
    } finally {
      store.scheduleSaving = false;
      if (accountId === store.activeAccountId && store.state) hooks.render();
    }
  });
  el.scheduleHour.addEventListener("change", changeScheduleDraft);
  el.scheduleMinute.addEventListener("change", changeScheduleDraft);
  $("keepScheduleEditing").addEventListener("click", () => finishScheduleDiscard(false));
  $("discardScheduleChanges").addEventListener("click", () => finishScheduleDiscard(true));
  $("scheduleDiscardDialog").addEventListener("cancel", (event) => { event.preventDefault(); finishScheduleDiscard(false); });
  $("retryTasksLoad").addEventListener("click", () => hooks.showRoute());
  window.addEventListener("beforeunload", (event) => { if (hasScheduleChanges() || store.scheduleSaving) { event.preventDefault(); event.returnValue = ""; } });
  el.saveSchedule.addEventListener("click", async () => {
    if (store.scheduleSaving || !store.state || el.saveSchedule.disabled) return;
    const accountId = store.activeAccountId;
    const hour = Number(el.scheduleHour.value), minute = Number(el.scheduleMinute.value);
    if (!Number.isInteger(hour) || !Number.isInteger(minute) || hour < 0 || hour > 23 || minute < 0 || minute > 59) return;
    store.scheduleSaving = true; store.scheduleError = ""; renderSchedule();
    try {
      const next = await api("/api/schedule", { accountId, hour, minute });
      if (accountId !== store.activeAccountId) return;
      store.state = next; store.scheduleDraft = null;
      flash(`每日运行时间已保存为 ${pad(hour)}:${pad(minute)}`, "quiet", 3200);
    } catch (error) {
      if (accountId === store.activeAccountId) store.scheduleError = error.message;
    } finally {
      store.scheduleSaving = false;
      if (accountId === store.activeAccountId && store.state) hooks.render();
    }
  });
}
