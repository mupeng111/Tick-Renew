# ============================================================
# 代理启动器：把 NODE_LINK（vless:// 链接 / 多行 / 订阅）转成本地代理
# （127.0.0.1:10808 HTTP），逐个候选、逐个引擎（sing-box 多种 WS 写法 → xray）
# 测出口，选第一个能出网的保持后台运行，供续期脚本走代理访问 TickHosting。
# ============================================================
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request

PORT = 10808
raw = os.environ.get("NODE_LINK", "").strip()
raw_backup = os.environ.get("NODE_LINK_BACKUP", "").strip()
raw_extra = os.environ.get("NODE_LINK_EXTRA", "").strip()
if not raw and not raw_backup and not raw_extra:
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
    if "vless://" not in text and "hysteria2://" not in text:
        try:
            text = base64.b64decode(text + "===").decode("utf-8", "ignore")
        except Exception:
            pass
    for line in text.replace("\r", "\n").split("\n"):
        line = line.strip()
        if line.startswith("vless://") or line.startswith("hysteria2://"):
            links.append(line)
    return links


def parse_vless(link):
    u = urllib.parse.urlparse(link)
    q = dict(urllib.parse.parse_qsl(u.query))
    return {
        "uuid": urllib.parse.unquote(u.username or ""),
        "server": u.hostname or "",
        "port": u.port or 443,
        "q": q,
        "path": urllib.parse.unquote(q.get("path", "/")),
        "host": q.get("host", ""),
        "sni": q.get("sni", ""),
        "security": q.get("security", ""),
        "type": q.get("type", "tcp"),
        "flow": q.get("flow", ""),
        "fp": q.get("fp", "chrome"),
        "pbk": q.get("pbk", ""),
        "sid": q.get("sid", ""),
        "serviceName": q.get("serviceName", ""),
    }


def parse_hy2(link):
    u = urllib.parse.urlparse(link)
    q = dict(urllib.parse.parse_qsl(u.query))
    return {"uuid": urllib.parse.unquote(u.username or ""),
            "server": u.hostname or "", "port": u.port or 443,
            "sni": q.get("sni", ""), "insecure": q.get("insecure", "") in ("1", "true"),
            "alpn": q.get("alpn", "h3")}


def singbox_hy2_config(p):
    ob = {"type": "hysteria2", "tag": "proxy", "server": p["server"],
          "server_port": p["port"], "password": p["uuid"],
          "tls": {"enabled": True, "server_name": p["sni"] or p["server"],
                  "insecure": p["insecure"], "alpn": [p["alpn"]]}}
    return {"log": {"level": "warn"},
            "inbounds": [{"type": "mixed", "listen": "127.0.0.1", "listen_port": PORT}],
            "outbounds": [ob, {"type": "direct", "tag": "direct"}],
            "route": {"final": "proxy"}}


def singbox_config(p, ws_mode):
    ob = {"type": "vless", "tag": "proxy", "server": p["server"],
          "server_port": p["port"], "uuid": p["uuid"]}
    if p["flow"]:
        ob["flow"] = p["flow"]
    if p["security"] in ("tls", "reality"):
        tls = {"enabled": True, "server_name": p["sni"] or p["server"],
               "utls": {"enabled": True, "fingerprint": p["fp"]}}
        if p["security"] == "reality":
            tls["reality"] = {"enabled": True, "public_key": p["pbk"], "short_id": p["sid"]}
        ob["tls"] = tls
    if p["type"] == "ws":
        path = p["path"]
        ws = {"type": "ws"}
        if ws_mode == "early" and "?ed=" in path:
            base, ed = path.split("?ed=", 1)
            ws["path"] = base
            ws["max_early_data"] = int(re.sub(r"\D", "", ed) or 2560)
            ws["early_data_header_name"] = "Sec-WebSocket-Protocol"
        else:
            ws["path"] = path
        if p["host"]:
            ws["headers"] = {"Host": p["host"]}
        ob["transport"] = ws
    elif p["type"] == "grpc":
        ob["transport"] = {"type": "grpc", "service_name": p["serviceName"]}
    return {"log": {"level": "warn"},
            "inbounds": [{"type": "mixed", "listen": "127.0.0.1", "listen_port": PORT}],
            "outbounds": [ob, {"type": "direct", "tag": "direct"}],
            "route": {"final": "proxy"}}


def xray_config(p):
    stream = {"network": p["type"], "security": p["security"] or "none"}
    if p["security"] == "tls":
        stream["tlsSettings"] = {"serverName": p["sni"] or p["server"],
                                 "fingerprint": p["fp"], "allowInsecure": False}
    elif p["security"] == "reality":
        stream["realitySettings"] = {"serverName": p["sni"], "fingerprint": p["fp"],
                                     "publicKey": p["pbk"], "shortId": p["sid"]}
    if p["type"] == "ws":
        ws = {"path": p["path"]}
        if p["host"]:
            ws["headers"] = {"Host": p["host"]}
        stream["wsSettings"] = ws
    elif p["type"] == "grpc":
        stream["grpcSettings"] = {"serviceName": p["serviceName"]}
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{"listen": "127.0.0.1", "port": PORT, "protocol": "http"}],
        "outbounds": [{
            "protocol": "vless",
            "settings": {"vnext": [{"address": p["server"], "port": p["port"],
                                    "users": [{"id": p["uuid"], "encryption": "none",
                                               "flow": p["flow"]}]}]},
            "streamSettings": stream,
        }],
    }


def test_exit():
    try:
        out = subprocess.run(
            ["curl", "-s", "--max-time", "15", "-x", f"http://127.0.0.1:{PORT}",
             "https://api.ipify.org"],
            capture_output=True, text=True, timeout=20)
        ip = out.stdout.strip()
        if not ip or (ip.count(".") != 3 and ":" not in ip):
            return ("", "")
        # 出口能出网不等于能用：TickHosting 会拦截 VPN/数据中心 IP（403 拦截页），
        # 必须确认登录页能正常打开，否则换下一个候选（2026-12-10 reqni 出口被拦教训）
        page = subprocess.run(
            ["curl", "-s", "--max-time", "20", "-x", f"http://127.0.0.1:{PORT}",
             "https://tickhosting.com/auth/login"],
            capture_output=True, text=True, timeout=25)
        if "VPN/Proxy" in page.stdout:
            print(f"    出口 {ip} 被 TickHosting 拦截（VPN/Proxy Blocked），跳过")
            return ("", ip)  # 能出网但被拦：拦截是间歇性的，值得隔一会儿重试
        return (ip, "")
    except Exception:
        return ("", "")


def try_engine(cmd, cfg_file, cfg, log_name):
    with open(cfg_file, "w") as f:
        json.dump(cfg, f)
    proc = subprocess.Popen(cmd, stdout=open(log_name, "w"),
                            stderr=subprocess.STDOUT, start_new_session=True)
    time.sleep(4)
    ip, blocked_ip = test_exit()
    if ip:
        return ip, proc, ""
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        tail = open(log_name).read().strip().split("\n")[-5:]
        for ln in tail:
            print("    |", ln[:280])
    except Exception:
        pass
    time.sleep(1)
    return "", None, blocked_ip


links = extract_links(raw) + extract_links(raw_backup) + extract_links(raw_extra)
print(f"🔗 NODE_LINK(+备用) 解析出 {len(links)} 个候选")
chosen = ""
# TickHosting 对数据中心出口的拦截是间歇性的（2026-12-11 01:53/04:53 自身
# 节点出口通过、03:45 与 08:13-08:33 连续被拦，8 轮重试仍未等到窗口）。
# 第一轮全试；之后只重试"能出网但被拦"的候选，隔 90 秒一轮、最多 60 轮
# （约 90 分钟；2026-12-14 16 轮×150 秒全被拦、拦截窗口超 40 分钟，故加密
# 采样并延长窗口；2026-12-18 23:04 的运行 40 轮×90 秒全被拦、窗口超
# 60 分钟，再延长到 60 轮），给拦截窗口过去的机会，而不是直接失败。
# 工作流超时 350 分钟，代理搜索 90 分钟 + 6 次续期冷却 225 分钟仍在其内。
retryable = None  # None=第一轮全试；之后是被拦候选的下标集合
for round_no in range(1, 61):
    if round_no > 1:
        if not retryable:
            break
        print(f"🔁 第 {round_no} 轮：等 90 秒后重试被拦候选 {sorted(i + 1 for i in retryable)}")
        time.sleep(90)
    blocked_this_round = set()
    for i, link in enumerate(links):
        if retryable is not None and i not in retryable:
            continue
        if link.startswith("hysteria2://"):
            p = parse_hy2(link)
            if not p["uuid"] or not p["server"]:
                print(f"  候选{i+1}: 解析失败，跳过")
                continue
            print(f"  候选{i+1}: {p['server']}:{p['port']} type=hysteria2")
            print("  → sing-box(hy2) 尝试中...")
            ip, _, blocked_ip = try_engine(
                ["sing-box", "run", "-c", "singbox.json"],
                "singbox.json", singbox_hy2_config(p), "singbox.log")
            if blocked_ip:
                blocked_this_round.add(i)
            if ip:
                chosen = ip
                print(f"✅ 候选{i+1} 可用，出口 IP: {chosen}")
                break
            continue
        p = parse_vless(link)
        if not p["uuid"] or not p["server"]:
            print(f"  候选{i+1}: 解析失败，跳过")
            continue
        print(f"  候选{i+1}: {p['server']}:{p['port']} type={p['type']} security={p['security']} path={p['path']}")
        for mode in ("raw", "early"):
            print(f"  → sing-box(ws={mode}) 尝试中...")
            ip, _, blocked_ip = try_engine(
                ["sing-box", "run", "-c", "singbox.json"],
                "singbox.json", singbox_config(p, mode), "singbox.log")
            if blocked_ip:
                blocked_this_round.add(i)
            if ip:
                chosen = ip
                break
        if not chosen and i not in blocked_this_round:
            print("  → xray 尝试中...")
            ip, _, blocked_ip = try_engine(["xray", "run", "-c", "xray.json"],
                                           "xray.json", xray_config(p), "xray.log")
            if blocked_ip:
                blocked_this_round.add(i)
            if ip:
                chosen = ip
        if chosen:
            print(f"✅ 候选{i+1} 可用，出口 IP: {chosen}")
            break
    if chosen:
        break
    retryable = blocked_this_round

if not chosen:
    print("❌ NODE_LINK 里没有可用节点，代理未启动")
    sys.exit(1)
print(f"🚀 代理就绪 http://127.0.0.1:{PORT} 出口 {chosen}")
