import {
  $,
  STATUS_LABELS,
  WEEKDAYS,
  asDate,
  el,
  formatDuration,
  formatFull,
  formatWhen,
  hooks,
  iconMarkup,
  live,
  nowDate,
  pad,
  sameDay,
  setIcon,
  store,
} from "./store.js";

export function friendStatus(index, stamped) {
  const alias = `好友${pad(index + 1)}`;
  const status = store.state?.friendStatuses?.[index];
  if (!store.state?.running && ["sent", "pending", "failed", "unknown", "paused"].includes(status)) return status;
  if (live.action !== "dry-run" && live.failed.has(alias)) return "failed";
  if (stamped.has(index) || live.stamped.has(alias)) return "sent";
  if (["sent", "pending", "failed", "unknown", "paused"].includes(status)) return status;
  const latest = (store.state?.runHistory || []).find((run) => !run.dryRun);
  const result = latest?.results?.find((item) => item.target === alias);
  if (result?.status === "failed") return "failed";
  return result?.status === "success" ? "sent" : "pending";
}

export function statusBadge(status) {
  const span = document.createElement("span");
  const key = status === "processing" ? "processing" : status;
  span.className = `status status--${key}`;
  span.textContent = STATUS_LABELS[key] || "状态未知";
  return span;
}

export function avatarClass(status) {
  if (status === "sent") return "avatar avatar--green";
  if (status === "failed") return "avatar avatar--red";
  if (status === "unknown") return "avatar avatar--amber";
  return "avatar avatar--gray";
}

export function renderRunBadge(running, counts, total) {
  const state = store.state;
  let tone = "warning";
  let title = "今日待发送";
  let detail = `${counts.sent} / ${total} 位已发送`;
  let iconId = "i-clock";
  const run = state.lastRun;
  const runStamp = asDate(run?.finishedAt);
  const runToday = Boolean(run && !run.dryRun && runStamp && sameDay(runStamp, nowDate()));
  const formalToday = (state.runHistory || []).find((item) => {
    const finished = asDate(item.finishedAt);
    return !item.dryRun && finished && sameDay(finished, nowDate());
  });
  const formalResults = Array.isArray(formalToday?.results) ? formalToday.results : [];
  const todayFailed = Array.isArray(state.friendStatuses) ? counts.failed : formalToday
    ? formalResults.filter((item) => item.status === "failed").length
    : runToday ? Number(run.failed || 0) : 0;
  const todayUnknown = Array.isArray(state.friendStatuses) ? counts.unknown : formalToday
    ? formalResults.filter((item) => item.status === "unknown").length
    : runToday ? Number(run.unknown || 0) : 0;

  if (running) {
    tone = "running";
    iconId = "i-refresh";
    title = running.action === "health-check" ? "正在检查登录" : running.action === "review-retry" ? "正在单条补发" : running.action === "sync-friends" ? "正在同步聊天列表" : running.action === "login" ? "等待扫码" : running.action === "dry-run" ? "正在检查" : "正在发送";
    detail = running.action === "sync-friends" ? "只读取会话名称，不会发送消息" : running.action === "login" ? "浏览器已打开，用抖音 App 扫码" : `已处理 ${live.done.size} / ${total} 位好友`;
  } else if (state.accountEnabled === false) {
    tone = "danger";
    iconId = "i-x";
    title = "账号已停用";
    detail = "检查本地账号配置后再运行";
  } else if (!state.credential?.present) {
    tone = "danger";
    iconId = "i-x";
    title = "需要登录";
    detail = "打开「登录与记录」扫码登录";
  } else if (!total) {
    title = counts.paused ? "好友已全部暂停" : "还没有好友";
    detail = counts.paused ? "在好友消息规则中恢复自动发送" : "添加好友后即可开始发送";
  } else if (counts.failed || todayFailed) {
    tone = "danger";
    iconId = "i-x";
    title = "任务有失败";
    detail = `${counts.sent} / ${total} 位已发送`;
  } else if (counts.unknown || todayUnknown) {
    tone = "warning";
    iconId = "i-alert";
    title = "有好友待核对";
    detail = `${counts.sent} / ${total} 位已发送`;
  } else if (counts.sent >= total) {
    tone = "success";
    iconId = "i-check";
    title = "今日消息已全部发送";
    detail = `今日已向 ${counts.sent} 位好友发送消息。`;
  } else if (counts.sent > 0) {
    tone = "running";
    iconId = "i-clock";
    title = "今日发送中";
    detail = `${counts.sent} / ${total} 位已发送`;
  } else if (!state.lastRun) {
    title = "等待首次运行";
    detail = "好友与消息就绪后即可发送";
  }

  el.runBadge.dataset.tone = tone;
  el.runBadgeTitle.textContent = title;
  el.runBadgeDetail.textContent = detail;
  setIcon(el.runBadge, iconId);
}

export function renderStatus(running) {
  const state = store.state;
  const disabledAccount = state.accountEnabled === false;
  const canRun = !running && !disabledAccount && state.credential?.present !== false;
  el.stopBtn.hidden = !running;
  el.sendBtn.hidden = Boolean(running);
  el.sendBtn.disabled = !canRun;
  if (el.taskSendBtn) el.taskSendBtn.disabled = !canRun;
  el.dryRunBtn.disabled = !canRun || state.sendQueueReady === false;
  // 新账户在启用前也要能先扫码登录，登录不受 enabled 限制。
  el.loginBtn.disabled = Boolean(running);
  $("checkLoginBtn").disabled = Boolean(running);
  el.toggleAddFriend.disabled = Boolean(running);
  $("syncFriendsBtn").disabled = Boolean(running);
  $("friendsLoadError").hidden = true;
  el.addForm.querySelectorAll("input, button").forEach((control) => { control.disabled = Boolean(running); });
  const sendTitle = disabledAccount ? "账号已停用" : state.credential?.present === false ? "请先在「登录与记录」中扫码登录" : "核对本次发送的好友与消息";
  el.sendBtn.title = sendTitle;
  if (el.taskSendBtn) el.taskSendBtn.title = sendTitle;
  el.dryRunBtn.title = state.sendQueueReady === false ? "请先配置每日消息" : "打开浏览器检查好友定位与输入框，不会发送消息";
}

export function setWeekStat(node, value, unit) {
  if (!node) return;
  node.textContent = String(value);
  const suffix = document.createElement("i");
  suffix.textContent = unit;
  node.append(suffix);
}

export function renderWeekStrip(totals) {
  const state = store.state;
  const base = new Date(nowDate());
  base.setHours(0, 0, 0, 0);
  const monday = new Date(base);
  monday.setDate(base.getDate() - (base.getDay() + 6) % 7);
  const days = Array.from({ length: 7 }, (_, index) => { const day = new Date(monday); day.setDate(monday.getDate() + index); return day; });
  el.taskWeekStrip.replaceChildren();
  let delivered = 0, completeDays = 0, failedFriends = 0, unknownFriends = 0;
  days.forEach((day) => {
    const today = sameDay(day, base);
    const future = day > base;
    const runs = (state.runHistory || []).filter((run) => {
      const finished = asDate(run.finishedAt);
      return finished && sameDay(finished, day) && !run.messageScoped;
    });
    const realRun = runs.find((run) => !run.dryRun);
    const results = realRun?.results || [];
    let ok = results.filter((result) => result.status === "success").length;
    let failed = results.filter((result) => result.status === "failed").length;
    let unknown = results.filter((result) => result.status === "unknown").length;
    let total = results.length;
    if (today && (totals.sent || totals.failed || totals.unknown)) {
      ok = totals.sent; failed = totals.failed; unknown = totals.unknown;
      total = (state.friends || []).length - (totals.paused || 0);
    }
    const hasResults = !future && Boolean(realRun || (today && (ok || failed || unknown)));
    const complete = hasResults && total > 0 && ok === total && !failed && !unknown;
    const running = today && ["send", "review-retry"].includes(state.running?.action);
    const dry = !hasResults && !future && runs.some((run) => run.dryRun);
    const tone = running ? "running" : complete ? "complete" : unknown ? "unknown" : failed ? "failed" : hasResults ? "partial" : dry ? "dry" : "none";
    const value = running || hasResults ? `${ok} / ${total}` : dry ? "试运行" : future ? "待运行" : "未运行";
    const detail = `${day.getMonth() + 1}月${day.getDate()}日 · ${value}${failed ? ` · 失败 ${failed}` : ""}${unknown ? ` · 待核对 ${unknown}` : ""}${running ? " · 正在运行" : ""}`;
    const item = document.createElement("li");
    item.className = `week-day${today ? " is-today" : ""}`;
    item.dataset.state = tone;
    item.title = detail;
    item.setAttribute("aria-label", detail);
    const label = document.createElement("span");
    label.className = "week-day__label";
    const weekday = document.createElement("b"); weekday.textContent = `周${WEEKDAYS[day.getDay()]}`;
    const date = document.createElement("span"); date.textContent = String(day.getDate());
    const todayTag = document.createElement("small"); todayTag.textContent = today ? "今天" : "";
    label.append(weekday, date, todayTag);
    const card = document.createElement("span"); card.className = "week-day__card";
    const symbol = document.createElement("span"); symbol.className = "week-day__symbol";
    if (tone !== "none") symbol.innerHTML = iconMarkup(running ? "i-refresh" : complete ? "i-check" : dry ? "i-flask" : unknown ? "i-alert" : failed ? "i-x" : "i-clock");
    else symbol.append(document.createElement("i"));
    const valueEl = document.createElement("b"); valueEl.className = "week-day__value"; valueEl.textContent = value;
    const bar = document.createElement("span"); bar.className = "week-day__bar"; bar.setAttribute("aria-hidden", "true");
    bar.style.setProperty("--progress", `${hasResults && total ? Math.min(100, ok / total * 100) : 0}%`);
    card.append(symbol, bar, valueEl); item.append(label, card); el.taskWeekStrip.append(item);
    if (hasResults) { delivered += ok; failedFriends += failed; unknownFriends += unknown; if (complete) completeDays++; }
  });
  const first = days[0], last = days[6];
  el.taskWeekRange.textContent = `${first.getMonth() + 1}月${first.getDate()}日 — ${last.getMonth() + 1}月${last.getDate()}日`;
  setWeekStat(el.weekDelivered, delivered, "条");
  setWeekStat(el.weekComplete, completeDays, "/ 7 天");
  setWeekStat(el.weekFailed, totals.failed || 0, "位");
  $("weekUnknown").hidden = !unknownFriends;
  $("weekUnknown").textContent = `另有 ${unknownFriends} 位待核对`;
}

export function latestFriendSendTime(index, wantedStatus) {
  const alias = `好友${pad(index + 1)}`;
  const run = (store.state.runHistory || []).find((item) => !item.dryRun && (item.results || []).some((result) => result.target === alias && (!wantedStatus || result.status === wantedStatus)));
  return run?.finishedAt ? formatWhen(run.finishedAt) : "";
}

export function friendTimeText(index, status) {
  if (status === "sent") return latestFriendSendTime(index, "success") || "今天已发送";
  if (status === "failed") {
    const failedAt = latestFriendSendTime(index, "failed");
    return failedAt ? `失败于 ${failedAt}` : "发送失败";
  }
  if (status === "unknown") return "结果待核对";
  return "今天尚未发送";
}

export function friendStreakDays(name) {
  const streak = store.state?.friendStreaks?.[name];
  return ["observed", "local"].includes(streak?.status) && Number.isInteger(streak.days) && streak.days >= 0 ? streak.days : -1;
}

export function compareFriendStreaks(a, b) {
  return friendStreakDays(b.name) - friendStreakDays(a.name) || a.index - b.index;
}

export function renderHomeFriends(friends, stamped, running, counts) {
  const state = store.state;
  el.homeFriendList.textContent = "";
  el.homeFriendMeta.textContent = `共 ${friends.length} 位，当前显示 ${Math.min(friends.length, 6)} 位`;
  $("homeAllFriends").textContent = `全部好友 (${friends.length})`;
  if (!friends.length) {
    const empty = document.createElement("li");
    empty.className = "empty";
    empty.innerHTML = `${iconMarkup("i-users")}<p>还没有好友。先添加好友，每天就会自动出现在发送名单里。</p><a class="btn btn--ghost" href="#/accounts/main/friends">添加好友</a>`;
    el.homeFriendList.append(empty);
    return;
  }

  friends.map((name, index) => ({ name, index })).sort(compareFriendStreaks).slice(0, 6).forEach(({ name, index }) => {
    const alias = `好友${pad(index + 1)}`;
    const status = friendStatus(index, stamped);
    const processing = running && live.current === alias;
    const item = document.createElement("li");
    item.className = "friend-mini-item";
    item.dataset.friendName = name;

    const chip = document.createElement("span");
    chip.className = "friend-index";
    chip.textContent = Array.from(name)[0] || "友";
    chip.setAttribute("aria-hidden", "true");

    const copy = document.createElement("span");
    copy.className = "friend-mini-copy";
    const title = document.createElement("b");
    title.textContent = name;
    title.title = name;
    const spark = document.createElement("span"); spark.className = "home-friend-spark";
    const days = friendStreakDays(name), observation = state.friendStreaks?.[name];
    spark.dataset.known = String(days >= 0);
    const value = days >= 0 ? `${days} 天` : observation?.status === "stale" ? "待更新" : "未知";
    spark.setAttribute("aria-label", `火花 ${value}`);
    spark.title = observation?.observedAt ? `本地累计 · 基准读取于 ${formatFull(observation.observedAt)}` : "尚未读取到火花天数，可同步聊天列表更新";
    spark.innerHTML = iconMarkup("i-flame", "i"); spark.append(document.createTextNode(value));
    copy.append(title, spark);

    const lastSent = latestFriendSendTime(index, "success");
    const stateText = processing
      ? "正在处理…"
      : status === "sent"
        ? `已发送${lastSent ? ` · ${lastSent}` : ""}`
        : status === "failed"
          ? friendTimeText(index, status)
          : status === "unknown"
            ? "结果待核对"
            : "今天尚未发送";
    item.title = `${name} · ${stateText}`;
    const identity = document.createElement("span");
    identity.className = "friend-mini-identity";
    identity.append(chip, copy);
    const time = document.createElement("span");
    time.className = "home-friend-time";
    time.textContent = lastSent || "—";
    const rule = document.createElement("span");
    rule.className = "home-friend-rule";
    rule.textContent = state.friendRules?.[name]?.mode === "custom" ? "专属消息" : "默认消息";
    const more = document.createElement("button");
    more.className = "home-friend-more";
    more.type = "button";
    more.textContent = "⋯";
    more.setAttribute("aria-label", `编辑${name}的消息规则`);
    more.addEventListener("click", () => hooks.openFriendRule(name));
    item.append(identity, statusBadge(processing ? "processing" : status), time, rule, more);
    el.homeFriendList.append(item);
  });
}

export function resultPill(text, tone) {
  const pill = document.createElement("span");
  pill.className = `result-pill${tone ? ` result-pill--${tone}` : ""}`;
  pill.textContent = text;
  return pill;
}

export function renderHomeRecent(history) {
  const container = el.homeRecentSummary;
  container.textContent = "";
  const latest = history[0];
  $("homeRecentDetail").disabled = !latest;
  if (!latest) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.innerHTML = `${iconMarkup("i-clock")}<p>还没有运行记录。完成一次任务后，结果会显示在这里。</p>`;
    container.append(empty);
    return;
  }

  const results = Array.isArray(latest.results) ? latest.results : [];
  const succeeded = results.filter((item) => item.status === "success").length;
  const failed = results.filter((item) => item.status === "failed").length;
  const unknown = results.filter((item) => item.status === "unknown").length;

  const main = document.createElement("div");
  main.className = "recent-main";
  const when = document.createElement("div");
  when.className = "recent-date";
  const title = document.createElement("b");
  title.textContent = formatWhen(latest.finishedAt);
  when.append(title);
  const badge = document.createElement("span");
  badge.className = "recent-badge";
  badge.textContent = latest.messageScoped ? "单条补发" : latest.dryRun ? "Dry Run" : "正式发送";
  main.append(when, badge);

  const counts = document.createElement("div");
  counts.className = "recent-counts";
  const ok = document.createElement("span");
  ok.className = "recent-count is-ok";
  ok.textContent = `${latest.dryRun ? "通过" : "成功"} ${succeeded}`;
  counts.append(ok);
  {
    const bad = document.createElement("span");
    bad.className = failed ? "recent-count is-bad" : "recent-count";
    bad.textContent = `${latest.dryRun ? "未通过" : "失败"} ${failed}`;
    counts.append(bad);
  }
  if (unknown) {
    const warn = document.createElement("span");
    warn.className = "recent-count is-warn";
    warn.textContent = `待核对 ${unknown}`;
    counts.append(warn);
  }

  const duration = document.createElement("span");
  duration.className = "recent-count";
  duration.textContent = `耗时 ${formatDuration(latest.durationSeconds)}`;
  counts.append(duration);
  container.append(main, counts);
}
