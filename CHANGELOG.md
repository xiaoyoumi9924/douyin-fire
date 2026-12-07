# 变更日志（CHANGELOG）

本文档记录 Douyin Fire（抖音自动续火花）各版本的主要变更。

## [0.3.0] - 2026-12-07

### 新增功能
- **稳定会话 ID（`conversation_id`）**：从抖音聊天列表抓取并持久化稳定会话标识，好友改昵称后仍可准确匹配会话与续火记录。
- **2026–2030 节日与节气表**：扩展未来数年的法定节假日、传统节日与节气文案触发支持。
- **跨平台系统通知**：在 macOS、Windows、Linux 统一提供任务结果与异常提醒通知。
- **脱敏诊断信息导出**：在「登录与记录」中一键导出诊断 JSON，自动剔除 Cookie、密钥与好友真实姓名等敏感信息，便于排查问题。
- **多账户独立定时**：支持为不同抖音账户配置独立定时发送策略。
- **原生表情管理**：在控制面板中支持原生表情（Stickers）的查看与管理。

### 架构重构与安全加固
- **UI 服务端与前端模块化拆分**：将 `ui/server.py` 拆分为 `ui/routes.py`、`ui/config_store.py`、`ui/history_view.py`、`ui/runner.py`、`ui/schedule.py`，将 `ui/static/index.html` 拆分为模块化 `js/` 与 `styles/` 资源，提升可维护性。
- **核心模块加固**：重构产物管理（`app/artifacts.py`）、运行锁与安全校验，并补充回归与加固测试（累计 587 项 Python + 8 项 Node 自动化测试）。

### 桌面端与发布工程
- 新增 macOS（`.icns`）、Windows（`.ico`）、Linux（`.png`）自定义桌面应用图标。
- 在 `.github/workflows/desktop.yml` 中新增三端 PyInstaller 后端产物冒烟校验，确保拆分后的 `ui/` 包与静态资源完整打包。

## [0.2.0] - 2025-11-15

### 主要变更
- 重构控制面板仪表盘并扩展连续续火管理、好友分组、复核中心与运行历史中心。
- 修复图片发送确认逻辑并优化复核重试流程。
- 支持 macOS / Windows / Linux 三端 Electron 桌面安装包自动构建与发布。
