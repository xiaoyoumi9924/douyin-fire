---
name: 续火花 · 本地任务控制台
description: 以今日发送进度为中心的本地控制台，暖白橙色视觉体系，顶部导航 + 六大工作区 + 响应式移动端底部导航。
colors:
  canvas: "#FAF6F2"
  surface: "#FFFFFF"
  surface-soft: "#FFF8F3"
  ink: "#261B16"
  secondary: "#5C4B42"
  faint: "#8E7C72"
  border: "#EADFD6"
  accent: "#F06424"
  accent-soft: "#FFF0E6"
  success: "#16804B"
  success-soft: "#EAF8F0"
  warning: "#A16207"
  warning-soft: "#FEF5E7"
  danger: "#C83E3B"
  danger-soft: "#FDECEC"
  brand: "#F06424"
typography:
  base:
    fontFamily: '"PingFang SC", "HarmonyOS Sans SC", "MiSans", "Source Han Sans SC", "Noto Sans SC", -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif'
    fontSize: 15px
    fontWeight: 400
    lineHeight: 1.65
  page-title:
    fontSize: 'clamp(28px, 2.4vw, 36px)'
    fontWeight: 700
    letterSpacing: -0.5px
  card-title:
    fontSize: 18px
    fontWeight: 700
    letterSpacing: -0.2px
  data:
    fontFamily: 'ui-monospace, SFMono-Regular, "SF Mono", Menlo, monospace'
    fontSize: 12px
rounded:
  control: 11px
  surface: 18px
  dialog: 20px
  navigation: 12px
---

# 续火花 · 设计规范（当前单一权威版）

> 本文件已收敛 2026-11 暖白橙色六页定稿、后续局部精简以及 2026-12 模块化拆分后的当前实现规格。旧版深蓝侧栏方案已完全废止。

## 1. 视觉体系与架构

- **主题方向**：暖白纸感画布（`#FAF6F2`）+ 纯白卡片（`#FFFFFF`）+ 暖橙火苗主操作（`#F06424`）；状态语义统一为绿（成功/可用）、琥珀（待核对/警告）、红（失败/危险）、淡紫（试运行）。颜色绝不单独表达状态，所有状态标签必须附带文字。
- **零外部构建依赖**：不加载外部字体、图标库或 CDN；图标全部以内联 SVG `<symbol>` 提供。
- **前端模块化目录**：
  - 入口模板：[ui/static/index.html](ui/static/index.html)
  - 样式表（按层叠顺序加载）：[ui/static/styles/base.css](ui/static/styles/base.css) → [ui/static/styles/workspaces.css](ui/static/styles/workspaces.css) → [ui/static/styles/refinements.css](ui/static/styles/refinements.css)
  - 交互模块（原生 ES Modules）：`ui/static/js/{store,home,friends,review,messages,tasks,system,accounts,app}.js`
- **响应式断点**：
  - 宽桌面（≥1600px）、常规桌面（1200–1599px）、紧凑桌面（901–1199px）：顶部导航栏（品牌火苗 + 6 工作区 + 账户切换器）。
  - 移动端 / 窄窗（≤900px / ≤680px）：底部固定导航栏，多列卡片纵向排布，历史与好友表格自适应无横向溢出。

## 2. 六大工作区规范

| 工作区 | 路由 | 核心布局与交互约束 |
| --- | --- | --- |
| **今日概览 (`home`)** | `#/accounts/:id/home` | 仅首页展示日期与本机服务状态横条；主体为 `.9:1` 两列（今日概览卡 + 好友进度卡）+ 底部最近运行条；完成态显示 84px 绿色实心勾选，下方保留「试运行检查」「立即发送」「核对结果」真实动作。 |
| **好友管理 (`friends`)** | `#/accounts/:id/friends` | 标题旁提供可展开的「发送保护」说明；筛选胶囊保留「全部 / 已发送 / 待发送 / 待核对」四项；每页 10 人带底部分页；火花天数与昵称同行显示（点击查看本地累计来源）；从聊天列表导入时自动记录稳定会话 ID，用于同名好友消歧与发送前校验；好友规则弹窗包含专属文字/图片、发送策略与未来一年内可编辑的内置节日祝福。 |
| **自动任务 (`tasks`)** | `#/accounts/:id/tasks` | 顶部每日设置卡（时钟时间选择 + 右侧下次执行预览与「保存设置」+ 账户级自动运行开关）；支持多账户独立运行时间（系统级计划任务按所有启用账户的最早时间触发，各账户在执行时按各自时间门禁触发）；下排为 7 天周历送达卡与近期自动运行记录卡。 |
| **消息管理 (`messages`)** | `#/accounts/:id/messages` | 文字候选与图片候选（最多 10 张，五列网格 + 预览弹层）两列并排；下方默认发送规则卡支持「随机发送一项 / 优先文字 / 优先图片」radio 组与统一保存；底部提供默认折叠的「原生表情配置」面板，支持增删 `douyin_sticker` 表情并阻止删除正在被引用的表情。 |
| **登录与记录 (`system`)** | `#/accounts/:id/system` | 顶部账户凭证卡（检查登录 / 扫码登录 / 导入 Cookie JSON / 清除凭证，均带确认与隐私保护）；下方可展开/收起的运行历史卡，摘要条展示正式发送 / 试运行 / 全部真实计数，工具栏包含「导出诊断」（一键下载不含 Cookie、密钥与好友姓名的脱敏 JSON）与日期/结果筛选，每页 10 条。 |
| **多账户管理 (`accounts`)** | `#/accounts/:id/accounts` | 账户卡片网格，展示登录状态、好友与消息统计、最近运行、扫码登录、自动运行开关、改名与移除；新账户默认停用且数据完全隔离，主账号不可移除。 |

## 3. 交互、隐私与无障碍红线

- **路由与未保存保护**：切换 `#/accounts/:id/:page` 时关闭当前对话框并刷新状态流；消息、定时时间与好友规则存在未保存草稿时弹窗二次确认。
- **运行中互斥**：任务运行期间锁定写操作，防止并发修改配置。
- **隐私红线**：Cookie JSON 与 Webhook 密钥仅写本机权限受限文件，绝不回显到页面、错误提示或诊断包中；日志、历史与诊断导出均经好友别名脱敏。
- **键盘与语义**：所有对话框支持 `Esc` 关闭与焦点回归；支持 `prefers-reduced-motion`；所有状态徽标与按钮均提供清晰可访问名称。
