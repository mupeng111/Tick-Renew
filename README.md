# TickHosting-Renew

TickHosting 免费服自动续期（GitHub Actions + SeleniumBase UC），模式与 Kerit-Renew 一致。

## 账号与服务器（2026-12-07 登录核实）
- 登录页：https://tickhosting.com/auth/login （Email Address + Password，无邮箱验证码步骤）
- 账号：gwty68zq（邮箱 p***@gmail.com），Balance €0
- 服务器：**renqi**（ID `272b5157`），地址 renqi.mineserver.uno
- 配置：FREE SERVER，RAM 4 GB / CPU 200% / Disk 5 GB
- 状态：**Suspended** — 已于 2026-12-04 05:23 UTC 过期（核实时已过期约 3 天）
- 续期卡片（/server/272b5157/info）：`Renew Server (+4h)`，EXPIRES ON / RENEWALS TODAY 0/6（6 remaining）
- 节点地区未在页面直接证实；Transfer 对话框可选 Node-DE-Free-01 (DE)，倾向德国档（+4h、4GB Standard 冷却 60m、每日 6 次、宽限期 6 天）
- ⚠️ 宽限期提醒：若为德国档，Suspended 后 6 天删除，即约 **2026-12-10 05:23 UTC** 到期删除——须在此之前至少续期一次

## 续期流程（官方 + 实页核实）
Console/Info 页 Server Renewal 卡片：Turnstile 验证（按钮此前 disabled）→ 点击 `Renew Server (+4h)` → 看约 10 秒广告 → 到期时间即时 +4h、Suspended 自动恢复启动。被 Suspended 时可随时续期，无冷却/次数限制；运行中续期受冷却与每日上限约束，每日次数 00:00 UTC 重置。

## v3 补充（按续期规则完善）
- 单次运行循环续期后会**自动检查服务器状态并 Start**（恢复节点），结果并入 TG 通知。
- workflow 加了 concurrency 防并发（避免两轮同时抢 Turnstile/续期计数）。
- 节奏依据：+4h/次 × 每日 6 次 = 理论 +24h/天；冷却约 60m → 每 2 小时一轮、轮内可连打；00:17 UTC 后第一轮赶在每日重置后补满次数。

## 运行
- GitHub Actions 每 2 小时一轮（cron `17 */2 * * *`），脚本读 EXPIRES ON / RENEWALS TODAY 校验结果，截图存 artifact，TG 通知（配了 TG_BOT 才发）。
- 注意：tickhosting.com 会拦截 VPN/Proxy/部分数据中心 IP（403 "VPN/Proxy Blocked"）——脚本默认直连、不挂代理；若 runner IP 被拦，日志与 blocked.png 会明确显示，本轮中止不重试绕过。

## Secrets（仓库 Settings → Secrets → Actions）
- `TICK_ACCOUNT`（必填）：`邮箱,密码`
- `TG_BOT`（可选）：`chat_id,bot_token`

## 官方续期规则表（2026-12-07，tickhosting.com/portal/renewal-guide）
| 地区 | 档位 | RAM | 每次+ | 冷却 | 每日上限 | 宽限期 |
|---|---|---|---|---|---|---|
| Singapore | Asia | 4GB | +4h | 45m | 6 | 4d |
| Finland | Starter/Standard/Power/Ultra | 2/4/6/8GB | +12/+8/+6/+4h | 45/60/90/90m | 2/3/4/6 | 15d |
| Germany | Starter/Standard/Power | 2/4/6GB | +4h | 90/60/30m | 6 | 6d |
| Beauharnois | 同 Finland | | | | | 15d |

从未 Start 过的服：Germany/Singapore 到期后 36h 删除（先 Start 一次即豁免）。

## 实测记录（2026-12-08，用户 Chrome 环境）
- 云端环境 Turnstile 12 次全败；用户本人 Chrome 中 Turnstile 多次自动/单点通过——**该站验证只信任真实浏览器环境**，Actions/云端需有失败预期。
- 当日完成 5/6 次续期：到期从 2026-12-04 13:23 推至 **2026-12-09 04:46 (CST)**。首次续期的到期 = 点击时刻 +4h（非旧到期 +4h），之后每次在上次到期上 +4h。
- 教训：① 奖励广告必须完整播完，提前关闭 = 续期不生效；② Turnstile 通过后立刻点 Renew，耽搁数分钟 token 即过期（'Captcha verification failed'）；③ 未到冷却点 Renew 会被服务端拒并给出准确的下次时间；④ 续期后服务器为 Hibernating，Start 按钮禁用，需玩家连接唤醒（平台休眠机制）。
- 用户 Chrome 的广告拦截扩展会触发 'Ad blocker detected' 遮罩并可能干扰验证，续期前应为 tickhosting.com 关掉广告拦截。

## v5（2026-12-09）
- 新增 `TICK_COOKIES` 备选凭据：可只填浏览器会话 Cookie（JSON 数组），脚本优先 Cookie 登录、失效自动回退密码登录；`TICK_ACCOUNT` 与 `TICK_COOKIES` 二选一即可。
- 续期循环支持等冷却：遇到 45 分钟冷却未到时，脚本在同一次运行内等到可续期时间再续（工作流超时放宽到 120 分钟）。
- 定时加密：每 2 小时一轮 + 每日 00:03 UTC（北京 08:03，次数重置后）补一轮。
- 续期后状态口径修正：Hibernating 是平台正常态（面板 Start 对休眠服禁用），唤醒由 Monitor 工作流负责，不再误报失败。
