// TickHosting 休眠唤醒：对 node-sg-free-01.tickhosting.com:50217 发起一次真实登录。
// 休眠代理在玩家 Join 时唤醒后端服；即使离线登录最终被拒，唤醒通常已触发，
// 服内自身的假人插件随后接管保活。本脚本记录每一步结果供核对。
import mc from 'minecraft-protocol';

const HOST = process.env.MC_HOST || 'node-sg-free-01.tickhosting.com';
const PORT = parseInt(process.env.MC_PORT || '50217', 10);
const USERNAME = process.env.MC_USERNAME || 'WakeRenqi';
const STAY_MS = parseInt(process.env.STAY_MS || '600000', 10); // 登录成功后停留 10 分钟

const VERSION = process.env.MC_VERSION || '1.21.4';
try {
  const pong = await mc.ping({ host: HOST, port: PORT, version: VERSION });
  console.log('🏓 状态 ping:', JSON.stringify(pong).slice(0, 600));
} catch (e) {
  console.log('🏓 状态 ping 失败:', e && e.message ? e.message : e);
}

console.log(`▶️ 尝试登录 ${HOST}:${PORT} as ${USERNAME} (offline mode, version=${VERSION})`);
const client = mc.createClient({
  host: HOST,
  port: PORT,
  username: USERNAME,
  auth: 'offline',
  version: VERSION,
});

let done = false;
function finish(code, msg) {
  if (done) return;
  done = true;
  console.log(msg);
  try { client.end(); } catch {}
  setTimeout(() => process.exit(code), 500);
}

client.on('session', () => console.log('📡 session 建立'));
client.on('login', () => {
  console.log('✅ 登录成功，服务器已被唤醒且接受了离线登录');
  console.log(`⏳ 保持在线 ${Math.round(STAY_MS / 1000)}s，让服内插件/假人接管...`);
  setTimeout(() => finish(0, '✅ 停留完成，正常下线'), STAY_MS);
});
client.on('chat', (packet) => {
  try {
    const msg = JSON.parse(packet.message);
    console.log('💬 chat:', JSON.stringify(msg).slice(0, 300));
  } catch {}
});
client.on('player_list', (packet) => {
  console.log('👥 player_list 更新');
});
client.on('kick_disconnect', (packet) => {
  console.log('⚠️ 被踢出:', JSON.stringify(packet).slice(0, 500));
  finish(0, 'ℹ️ 已被踢出（唤醒可能已触发，稍后用状态 API 核对）');
});
client.on('error', (err) => {
  console.log('❌ 连接错误:', err && err.message ? err.message : err);
  finish(0, 'ℹ️ 连接出错（唤醒可能已触发，稍后用状态 API 核对）');
});
client.on('end', (reason) => {
  console.log('🔚 连接结束:', reason);
  finish(0, 'ℹ️ 连接已结束');
});
setTimeout(() => finish(0, '⏰ 总超时 12 分钟，结束'), 12 * 60 * 1000);
