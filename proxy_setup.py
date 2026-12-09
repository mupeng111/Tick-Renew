# ============================================================
# 代理启动器：把 NODE_LINK（vless:// 链接 / 多行链接 / 订阅地址）
# 转成 sing-box 本地 mixed 代理（127.0.0.1:1080），逐个候选测出口，
# 选第一个能出网的保持后台运行，供续期脚本走代理访问 TickHosting。
# NODE_LINK 里可能含多个节点（每行一个），任一可用即可。
# ============================================================
import base64
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

PORT = 10808
raw = os.environ.get("NODE_LINK", "").strip()
if not raw:
    print("⚠️ NODE_LINK 未配置，跳过代理（直连）")
    sys.exit(0)


def extract_links(text):
    links = []
    if text.startswith("http://") or text.startswith("https://"):
        try:
            req = urllib.request.Request(text, headers={"User-Agent": "clash-verge/1.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                text = r.read().decode("utf-8", "ignore")
        except Exception as e:
            print(f"⚠️ 订阅拉取失败: {e}")
            return links
    # 订阅可能是 base64
    if "vless://" not in text:
        try:
            text = base64.b64decode(text + "===").decode("utf-8", "ignore")
        except Exception:
            pass
    for line in text.replace("\r", "\n").split("\n"):
        line = line.strip()
        if line.startswith("vless://"):
            links.append(line)
    return links


def parse_vless(link):
    u = urllib.parse.urlparse(link)
    q = dict(urllib.parse.parse_qsl(u.query))
    uuid = urllib.parse.unquote(u.username or "")
    server = u.hostname or ""
    port = u.port or 443
    if not uuid or not server:
        return None
    ob = {
        "type": "vless",
        "tag": "proxy",
        "server": server,
        "server_port": port,
        "uuid": uuid,
        "flow": q.get("flow", ""),
    }
    if q.get("security", "") in ("tls", "reality"):
        tls = {"enabled": True, "server_name": q.get("sni", server), "insecure": False}
        if q.get("security") == "reality":
            tls["reality"] = {"enabled": True, "public_key": q.get("pbk", ""), "short_id": q.get("sid", "")}
            tls["utls"] = {"enabled": True, "fingerprint": q.get("fp", "chrome")}
        ob["tls"] = tls
    if q.get("type", "") == "ws":
        ws = {"type": "ws", "path": urllib.parse.unquote(q.get("path", "/"))}
        host = q.get("host", "")
        if host:
            ws["headers"] = {"Host": host}
        ob["transport"] = ws
    elif q.get("type", "") == "grpc":
        ob["transport"] = {"type": "grpc", "service_name": q.get("serviceName", "")}
    return ob


def test_exit():
    try:
        out = subprocess.run(
            ["curl", "-s", "--max-time", "15", "-x", f"http://127.0.0.1:{PORT}",
             "https://api.ipify.org"],
            capture_output=True, text=True, timeout=20)
        ip = out.stdout.strip()
        return ip if ip and ip.count(".") == 3 else ""
    except Exception:
        return ""


links = extract_links(raw)
print(f"🔗 NODE_LINK 解析出 {len(links)} 个 vless 候选")
chosen = None
for i, link in enumerate(links):
    ob = parse_vless(link)
    if not ob:
        print(f"  候选{i+1}: 解析失败，跳过")
        continue
    cfg = {
        "log": {"level": "warn"},
        "inbounds": [{"type": "mixed", "listen": "127.0.0.1", "listen_port": PORT}],
        "outbounds": [ob, {"type": "direct", "tag": "direct"}],
        "route": {"final": "proxy"},
    }
    with open("singbox.json", "w") as f:
        json.dump(cfg, f)
    proc = subprocess.Popen(["sing-box", "run", "-c", "singbox.json"],
                            stdout=open("singbox.log", "w"), stderr=subprocess.STDOUT,
                            start_new_session=True)
    time.sleep(4)
    ip = test_exit()
    if ip:
        print(f"✅ 候选{i+1} 可用，出口 IP: {ip}（{ob['server']}:{ob['server_port']}）")
        chosen = ip
        break
    print(f"  候选{i+1} 出口测试失败，sing-box 日志尾部:")
    try:
        tail = open("singbox.log").read().strip().split("\n")[-8:]
        for ln in tail:
            print("    |", ln[:300])
    except Exception as e:
        print("    | 日志读取失败", e)
    try:
        proc.terminate()
    except Exception:
        pass
    time.sleep(1)

if not chosen:
    print("❌ NODE_LINK 里没有可用节点，代理未启动")
    sys.exit(1)
print(f"🚀 代理就绪 http://127.0.0.1:{PORT} 出口 {chosen}")
