export const $ = (id) => document.getElementById(id);

export const el = {
  accountWorkspace: $("accountWorkspace"),
  pageTitle: $("pageTitle"), pageDate: $("pageDate"), pageCrumb: $("pageCrumb"),
  sidebarStatus: $("sidebarStatus"), sidebarRunStatus: $("sidebarRunStatus"),
  mobileStatus: $("mobileStatus"), mobileStatusText: $("mobileStatusText"),
  runBadge: $("runBadge"), runBadgeTitle: $("runBadgeTitle"), runBadgeDetail: $("runBadgeDetail"),
  accountHeading: $("accountHeading"),
  nextRunHint: $("nextRunHint"),
  todayCount: $("todayCount"), todayProgress: $("todayProgress"), todayProgressBar: $("todayProgressBar"),
  progressPercent: $("progressPercent"),
  lastRunStat: $("lastRunStat"), nextRunStat: $("nextRunStat"),
  homeFriendMeta: $("homeFriendMeta"), homeFriendList: $("homeFriendList"),
  homeRecentSummary: $("homeRecentSummary"),
  albumGrid: $("albumGrid"), addForm: $("addForm"),
  toggleAddFriend: $("toggleAddFriend"), cancelAddFriend: $("cancelAddFriend"), newFriend: $("newFriend"),
  friendSummary: $("friendSummary"), friendSearch: $("friendSearch"), friendStatusFilter: $("friendStatusFilter"),
  scheduleHour: $("scheduleHour"), scheduleMinute: $("scheduleMinute"), saveSchedule: $("saveSchedule"),
  scheduleEnabled: $("scheduleEnabled"), scheduleNextCard: $("scheduleNextCard"),
  scheduleCountdown: $("scheduleCountdown"), scheduleState: $("scheduleState"), scheduleHint: $("scheduleHint"),
  scheduleNote: $("scheduleNote"), scheduleNoteText: $("scheduleNoteText"),
  taskWeekStrip: $("taskWeekStrip"), taskWeekRange: $("taskWeekRange"),
  weekDelivered: $("weekDelivered"), weekComplete: $("weekComplete"), weekFailed: $("weekFailed"),
  taskRecentList: $("taskRecentList"),
  messageBox: $("messageBox"), messageSavedBadge: $("messageSavedBadge"),
  imageInput: $("imageInput"), messageImageCount: $("messageImageCount"),
  messageImageGallery: $("messageImageGallery"),
  saveMessageInline: $("saveMessageInline"), messageState: $("messageState"),
  credState: $("credState"), credStateText: $("credStateText"), credBadge: $("credBadge"), credentialFile: $("credentialFile"), credentialImport: $("credentialImport"),
  welcomeDialog: $("welcomeDialog"), closeWelcome: $("closeWelcome"), welcomeLater: $("welcomeLater"),
  welcomeLogin: $("welcomeLogin"), welcomeImport: $("welcomeImport"),
  credentialDialog: $("credentialDialog"), credentialText: $("credentialText"), credentialHint: $("credentialHint"),
  credentialPickFile: $("credentialPickFile"), submitCredential: $("submitCredential"),
  cancelCredentialDialog: $("cancelCredentialDialog"), closeCredentialDialog: $("closeCredentialDialog"),
  loginBtn: $("loginBtn"), clearCred: $("clearCred"),
  historyMeta: $("historyMeta"), historyList: $("historyList"), historyFilters: $("historyFilters"),
  historyContent: $("historyContent"),
  runDetailDialog: $("runDetailDialog"), runDetailTitle: $("runDetailTitle"),
  runDetailSummary: $("runDetailSummary"), runDetailList: $("runDetailList"),
  closeRunDetail: $("closeRunDetail"), closeRunDetailFoot: $("closeRunDetailFoot"),
  sendBtn: $("sendBtn"), taskSendBtn: $("taskSendBtn"), dryRunBtn: $("dryRunBtn"), stopBtn: $("stopBtn"),
  sendPreviewDialog: $("sendPreviewDialog"), closeSendPreview: $("closeSendPreview"),
  cancelSendPreview: $("cancelSendPreview"), confirmSend: $("confirmSend"),
  sendPreviewCount: $("sendPreviewCount"), sendPreviewRecipients: $("sendPreviewRecipients"),
  sendPreviewQueueNote: $("sendPreviewQueueNote"), sendPreviewMode: $("sendPreviewMode"),
  sendPreviewMessages: $("sendPreviewMessages"), sendPreviewImages: $("sendPreviewImages"),
  sendPreviewUnsupported: $("sendPreviewUnsupported"), sendPreviewUnsaved: $("sendPreviewUnsaved"),
  accountsTotal: $("accountsTotal"),
  accountsEnabled: $("accountsEnabled"), accountsLogged: $("accountsLogged"),
  accountsGrid: $("accountsGrid"),
  addAccountBtn: $("addAccountBtn"), refreshAccounts: $("refreshAccounts"),
  accountDialog: $("accountDialog"), accountDialogTitle: $("accountDialogTitle"),
  accountDialogLead: $("accountDialogLead"), accountName: $("accountName"),
  accountDialogHint: $("accountDialogHint"), accountDialogSteps: $("accountDialogSteps"),
  submitAccount: $("submitAccount"), cancelAccountDialog: $("cancelAccountDialog"),
  closeAccountDialog: $("closeAccountDialog"),
  flash: $("flash"),
};

export const uploadDrop = document.querySelector(".upload-drop");

export const live = { stamped: new Set(), failed: new Set(), done: new Set(), current: null, action: null };

export const store = {
  state: null,
  scheduleDraft: null,
  scheduleSaving: false,
  scheduleError: "",
  scheduleDiscardResolve: null,
  source: null,
  routeSequence: 0,
  activePage: "home",
  activeAccountId: "main",
  editIndex: null,
  armedDelete: null,
  friendFilter: "all",
  friendPage: 1,
  friendPageKey: "",
  historyFilter: "all",
  historyPageNumber: 1,
  historyData: null,
  historyKey: "",
  historyRequest: 0,
  historyBusy: false,
  historyError: "",
  historyQuery: { start: "", end: "", status: "all" },
  imageItems: [],
  imageTouched: false,
  messageDirty: false,
  messagePreferenceDraft: null,
  messageOwner: null,
  messageSaving: false,
  messageReady: false,
  messageSaveError: "",
  messageUploadError: "",
  messageDiscardResolve: null,
  messageEpoch: 0,
  flashTimer: 0,
  welcomeChecked: false,
  overview: null,
  overviewLoading: false,
  overviewError: "",
  overviewRequest: 0,
  accountsRenderKey: "",
  accountBusy: false,
  accountPageRefreshing: false,
  accountStateError: "",
  accountFeedback: "",
  removingAccount: null,
  accountReturnId: null,
  editingAccount: null,
  ruleName: null,
  ruleAccount: null,
  ruleEpoch: 0,
  rulePictures: [],
  ruleUnsupported: false,
  ruleSaving: false,
  friendListSaving: false,
  ruleInitialDraft: "",
  ruleDefaultNotice: "",
  ruleOpener: null,
  ruleDiscardPromise: null,
  ruleDiscardResolve: null,
  ruleOpenRequest: 0,
  healthTimer: null,
  healthRequest: 0,
  healthCheckingAccount: null,
  credentialBusy: false,
  credentialAccount: null,
  credentialEpoch: 0,
  credentialError: "",
  reviewData: null,
  reviewAccount: null,
  reviewEpoch: 0,
  reviewBusy: false,
  reviewNotice: "",
  reviewNoticeTone: "",
  reviewRetryTimer: null,
  syncEpoch: 0,
  syncTimer: null,
  syncAccount: null,
  syncResult: null,
  syncSelection: new Set(),
  syncBusy: false,
};

export const ALIAS_RE = /^好友(\d+)$/;
export const PAGE_TITLES = { home: "首页", friends: "好友管理", tasks: "自动任务", messages: "消息管理", system: "登录与记录", accounts: "多账户管理" };
export const PAGE_KEYS = new Set(Object.keys(PAGE_TITLES));
export const WEEKDAYS = ["日", "一", "二", "三", "四", "五", "六"];
export const STATUS_LABELS = { sent: "已发送", pending: "待发送", failed: "失败", unknown: "待核对", paused: "已暂停", processing: "处理中" };
export const SCOPED_PATHS = new Set(["/api/friends/rule", "/api/review/resolve", "/api/review/retry", "/api/friends", "/api/friends/import", "/api/message", "/api/image", "/api/action", "/api/credential/import", "/api/credential/clear", "/api/schedule"]);
export const WELCOME_KEY = "douyin-fire:login-welcome-dismissed";
export const friendsPageSize = 10;

export const hooks = {
  render: () => {},
  refreshState: () => {},
  loadOverview: () => {},
  showRoute: () => Promise.resolve(),
  applyPageChrome: () => {},
  run: () => Promise.resolve(),
  openFriendRule: () => Promise.resolve(),
  openReview: () => {},
  openRunDetail: () => {},
  renderCredential: () => {},
};

export function pad(value) { return String(value).padStart(2, "0"); }

export function asDate(value) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function sameDay(a, b) {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

export function dayKey(date) {
  return `${date.getFullYear()}-${date.getMonth() + 1}-${date.getDate()}`;
}

export function nowDate() {
  return asDate(store.state?.now) || new Date();
}

export function formatClock(date) {
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function formatWhen(value) {
  const date = asDate(value);
  if (!date) return "时间未知";
  const now = nowDate();
  if (sameDay(date, now)) return `今天 ${formatClock(date)}`;
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  if (sameDay(date, yesterday)) return `昨天 ${formatClock(date)}`;
  const prefix = date.getFullYear() === now.getFullYear() ? "" : `${date.getFullYear()}年`;
  return `${prefix}${date.getMonth() + 1}月${date.getDate()}日 ${formatClock(date)}`;
}

export function formatFull(value) {
  const date = asDate(value);
  if (!date) return String(value || "时间未知");
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日 ${formatClock(date)}`;
}

export function timeText(schedule) {
  const hour = Number(schedule?.hour ?? 7);
  const minute = Number(schedule?.minute ?? 0);
  return `${pad(hour)}:${pad(minute)}`;
}

export function targetName(target) {
  const match = ALIAS_RE.exec(target || "");
  const index = match ? Number(match[1]) - 1 : -1;
  return index >= 0 && store.state?.friends?.[index] ? store.state.friends[index] : (target || "未知好友");
}

export function iconMarkup(id, cls = "i") {
  return `<svg class="${cls}" aria-hidden="true"><use href="#${id}"/></svg>`;
}

export function setIcon(container, id) {
  const use = container?.querySelector("use");
  if (use) use.setAttribute("href", `#${id}`);
}

export function api(path, body) {
  let payload = body;
  if (payload && store.activeAccountId && SCOPED_PATHS.has(path) && payload.accountId === undefined) {
    payload = { ...payload, accountId: store.activeAccountId };
  }
  const options = payload === undefined
    ? { method: "GET" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) };
  return fetch(path, options).then(async (response) => {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "请求失败");
    return data;
  });
}

export function hideFlash() {
  el.flash.hidden = true;
  el.flash.textContent = "";
}

export function flash(message, tone = "error", duration = 5000) {
  window.clearTimeout(store.flashTimer);
  if (!message) { hideFlash(); return; }
  el.flash.hidden = false;
  el.flash.textContent = message;
  el.flash.dataset.tone = tone === "quiet" ? "quiet" : "error";
  el.flash.setAttribute("role", tone === "quiet" ? "status" : "alert");
  store.flashTimer = window.setTimeout(hideFlash, duration);
}

export function imageUrl(path) {
  return `/api/images/${String(path).split("/").map(encodeURIComponent).join("/")}`;
}

export function formatDuration(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value) || value <= 0) return "—";
  const total = Math.max(1, Math.round(value));
  const minutes = Math.floor(total / 60);
  const rest = total % 60;
  if (minutes) return `${minutes} 分 ${pad(rest)} 秒`;
  return `${rest} 秒`;
}

export function readImageBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] || "");
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.readAsDataURL(file);
  });
}
