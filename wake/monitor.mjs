// 节点保活监控：查公开状态 API；休眠则用 wake-bot 触发唤醒登录；在线则记录玩家数。
import { spawnSync } from 'node:child_process';

const API = 'https://api.mcsrvstat.us/3/renqi.mineserver.uno';
const res = await fetch(API, { headers: { 'User-Agent': 'tickhosting-monitor' } });
const d = await res.json();
const motd = ((d.motd || {}).clean || []).join(' ');
const players = d.players || {};
console.log(`📊 online=${d.online} version=${d.version} players=${players.online}/${players.max} motd="${motd}"`);

if (!d.online) {
  console.log('❌ 状态 API 显示离线（可能已 Suspended/过期，需面板续期流程处理）');
  process.exit(0);
}
if (/HIBERNATING/i.test(motd)) {
  console.log('😴 服务器休眠中，运行 wake-bot 触发唤醒（登录尝试会让休眠代理拉起后端，约需数分钟）...');
  const r = spawnSync('node', ['wake-bot.mjs'], { stdio: 'inherit', timeout: 13 * 60 * 1000 });
  console.log(`ℹ️ wake-bot 退出码 ${r.status}`);
} else {
  console.log(`🟢 服务器在线，假人/玩家数=${players.online}，无需唤醒`);
}
