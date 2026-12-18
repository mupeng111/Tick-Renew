import os
import re
import time
import datetime
import urllib.parse
import urllib.request
import subprocess
from seleniumbase import SB

# ============================================================
# 配置（环境变量 / GitHub Secrets）
# TICK_ACCOUNT: 邮箱,密码
# TICK_SERVER_ID: 服务器 ID（默认 272b5157 = renqi）
# TG_BOT: chat_id,bot_token（可选）
# ============================================================
_raw = os.environ.get("TICK_ACCOUNT", "").strip()
_parts = [p.strip() for p in _raw.split(",", 1)]
TICK_COOKIES_RAW = os.environ.get("TICK_COOKIES", "").strip()
if len(_parts) >= 2 and _parts[0] and _parts[1]:
    TICK_EMAIL, TICK_PASSWORD = _parts[0], _parts[1]
elif TICK_COOKIES_RAW:
    # 仅 Cookie 会话模式：邮箱仅用于日志掩码显示
    TICK_EMAIL, TICK_PASSWORD = os.environ.get("TICK_EMAIL", "cookie-session@tickhosting"), ""
else:
    raise SystemExit("未配置登录凭据：请在仓库 Secrets 设置 TICK_ACCOUNT（格式: 邮箱,密码）或 TICK_COOKIES（浏览器会话 Cookie JSON）")
SERVER_ID = os.environ.get("TICK_SERVER_ID", "272b5157").strip() or "272b5157"
SERVER_NAME = os.environ.get("TICK_SERVER_NAME", "renqi").strip() or "renqi"
RENEW_PROXY = os.environ.get("RENEW_PROXY", "").strip()

LOGIN_URL = "https://tickhosting.com/auth/login"
SERVER_URL = f"https://tickhosting.com/server/{SERVER_ID}"
INFO_URL = f"https://tickhosting.com/server/{SERVER_ID}/info"

_tg_raw = os.environ.get("TG_BOT", "").strip()
if _tg_raw and "," in _tg_raw:
    _tg = _tg_raw.split(",", 1)
    TG_CHAT_ID, TG_TOKEN = _tg[0].strip(), _tg[1].strip()
else:
    TG_CHAT_ID, TG_TOKEN = "", ""


def mask_email(e: str) -> str:
    if "@" not in e:
        return "***"
    local, domain = e.split("@", 1)
    if len(local) > 2:
        return local[0] + "*" * (len(local) - 2) + local[-1] + "@" + domain
    return local[0] + "***@" + domain


MASKED_EMAIL = mask_email(TICK_EMAIL)


def now_str():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def send_tg(result, expires=None, renewals=None, note=None):
    lines = [
        "🎮 TickHosting 服务器续期通知",
        f"🕐 运行时间: {now_str()}",
        f"📮 邮箱: {MASKED_EMAIL}",
        f"🖥 服务器: {SERVER_NAME} ({SERVER_ID})",
        f"📊 续期结果: {result}",
    ]
    if expires:
        lines.append(f"⏱️ EXPIRES ON: {expires}")
    if renewals:
        lines.append(f"🔁 RENEWALS TODAY: {renewals}")
    if note:
        lines.append(f"📝 {note}")
    msg = "\n".join(lines)
    print(msg)
    if not TG_TOKEN or not TG_CHAT_ID:
        print("⚠️ TG未配置，跳过推送")
        return
    data = urllib.parse.urlencode({"chat_id": TG_CHAT_ID, "text": msg}).encode()
    try:
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=data, method="POST"
        )
        with urllib.request.urlopen(req, timeout=15):
            print("📨 TG推送成功")
    except Exception as e:
        print(f"⚠️ TG推送失败：{e}")


def safe_type(sb, selector, text):
    sb.wait_for_element_visible(selector, timeout=20)
    sb.click(selector)
    sb.type(selector, text)
    cur = sb.execute_script(
        "var el=document.querySelector(arguments[0]); return el?el.value:'';", selector
    )
    if cur != text:
        sb.execute_script(
            """
            var el=document.querySelector(arguments[0]); var val=arguments[1];
            if(!el) return;
            var setter=Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
            setter.call(el,val);
            el.dispatchEvent(new Event('input',{bubbles:true}));
            el.dispatchEvent(new Event('change',{bubbles:true}));
            """,
            selector, text,
        )


def page_text(sb):
    try:
        return sb.execute_script("(function(){ return document.body ? document.body.innerText : ''; })()") or ""
    except Exception:
        return ""


def is_blocked(sb):
    t = page_text(sb)
    return "VPN/Proxy Blocked" in t or "VPN/Proxy Detected" in t


def dismiss_overlays(sb):
    """关掉广告/同意浮层：Sponsored Content 优先 Minimize；Cookie 同意点 Accept"""
    try:
        sb.execute_script(
            """
            (function(){
              var btns = Array.from(document.querySelectorAll('button, a, div[role="button"]'));
              var acc = btns.find(function(b){ return (b.innerText||'').trim().toLowerCase() === 'accept cookies'; });
              if (acc) { acc.click(); }
              var m = btns.find(function(b){ return (b.innerText||'').trim().toLowerCase() === 'minimize'; });
              if (m) { m.click(); return 'minimized'; }
              var c = btns.find(function(b){ var t=(b.innerText||'').trim().toLowerCase(); return (t === 'close' || /close\s*$/.test(t) && t.length <= 8) && !b.disabled; });
              if (c) { c.click(); return 'closed'; }
              return '';
            })()
            """
        )
    except Exception:
        pass


def dismiss_support_modal(sb, max_wait=40):
    """Support Tick Hosting 弹窗带倒计时（Close available in Ns），Close 按钮要等倒计时结束才出现；
    弹窗在场时整页毛玻璃遮挡，验证框点不到（v6.15 第2轮实测）。等到能关为止。"""
    try:
        if "Support Tick Hosting" not in page_text(sb):
            return
    except Exception:
        return
    print("🧱 检测到 Support 弹窗，等待其 Close 按钮可用...")
    waited = 0
    while waited < max_wait:
        dismiss_overlays(sb)
        time.sleep(2)
        waited += 2
        try:
            if "Support Tick Hosting" not in page_text(sb):
                print(f"✅ Support 弹窗已关闭（等待 {waited}s）")
                return
        except Exception:
            return
    print("⚠️ Support 弹窗在时限内未关掉")


def parse_renewal_state(sb):
    """解析 Server Renewal 卡片：EXPIRES ON / RENEWALS TODAY / NEXT RENEWAL / Renew 按钮状态"""
    text = page_text(sb)
    exp = re.search(r"EXPIRES ON[:\s]*([^\n]+)", text, re.IGNORECASE)
    ren = re.search(r"RENEWALS TODAY[:\s]*([^\n]+)", text, re.IGNORECASE)
    nxt = re.search(r"NEXT RENEWAL AVAILABLE[:\s]*([^\n]+)", text, re.IGNORECASE)
    btn = sb.execute_script(
        """
        (function(){
          var btns = Array.from(document.querySelectorAll('button, a'));
          var b = btns.find(function(x){ return (x.innerText||'').indexOf('Renew Server') !== -1; });
          if (!b) return {exists:false, disabled:true, text:''};
          var dis = !!b.disabled || b.getAttribute('aria-disabled')==='true' || (b.className||'').indexOf('disabled')!==-1;
          return {exists:true, disabled:dis, text:(b.innerText||'').trim()};
        })();
        """
    ) or {"exists": False, "disabled": True, "text": ""}
    return {
        "expires_on": exp.group(1).strip() if exp else "",
        "renewals_today": ren.group(1).strip() if ren else "",
        "next_renewal": nxt.group(1).strip() if nxt else "",
        "btn_exists": btn["exists"],
        "btn_disabled": btn["disabled"],
        "btn_text": btn["text"],
        "suspended": "Server Suspended" in text or "has expired" in text,
    }


# ---------- Turnstile（复用 Kerit 项目的定位/点击逻辑） ----------
def xdotool_click(x, y):
    x, y = int(x), int(y)
    try:
        r = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", "chrome"],
                           capture_output=True, text=True, timeout=3)
        wids = [w for w in r.stdout.strip().split("\n") if w]
        if wids:
            subprocess.run(["xdotool", "windowactivate", wids[-1]], timeout=2, stderr=subprocess.DEVNULL)
            time.sleep(0.2)
        subprocess.run(["xdotool", "mousemove", str(x), str(y)], timeout=2, check=True)
        time.sleep(0.15)
        subprocess.run(["xdotool", "click", "1"], timeout=2, check=True)
        return True
    except Exception as e:
        print(f"⚠️ xdotool点击失败：{e}")
        return False


def get_window_offset(sb):
    try:
        r = subprocess.run(["xdotool", "search", "--onlyvisible", "--class", "chrome"],
                           capture_output=True, text=True, timeout=3)
        wids = [w for w in r.stdout.strip().split("\n") if w]
        if wids:
            geo = subprocess.run(["xdotool", "getwindowgeometry", "--shell", wids[-1]],
                                 capture_output=True, text=True, timeout=3).stdout
            d = {}
            for line in geo.strip().split("\n"):
                if "=" in line:
                    k, v = line.split("=", 1)
                    d[k.strip()] = int(v.strip())
            info = sb.execute_script("(function(){ return {outer: window.outerHeight, inner: window.innerHeight}; })()")
            toolbar = info["outer"] - info["inner"]
            if not (30 <= toolbar <= 200):
                toolbar = 87
            return d.get("X", 0), d.get("Y", 0), toolbar
    except Exception:
        pass
    return 0, 0, 87


def get_turnstile_token(sb):
    try:
        return sb.execute_script(
            """
            (function(){
              var els = document.querySelectorAll('input[name="cf-turnstile-response"], textarea[name="cf-turnstile-response"]');
              for (var i=0;i<els.length;i++){ if (els[i].value && els[i].value.length>20) return els[i].value; }
              return '';
            })();
            """
        ) or ""
    except Exception:
        return ""


def locate_turnstile_checkbox(sb):
    try:
        return sb.execute_script(
            """
            (function(){
              var btns = Array.from(document.querySelectorAll('button, a'));
              var rb = btns.find(function(x){ return (x.innerText||'').indexOf('Renew Server') !== -1; });
              var rbRect = null;
              if (rb) { rb.scrollIntoView({block: 'center', inline: 'center'}); rbRect = rb.getBoundingClientRect(); }
              var iframes = document.querySelectorAll('iframe');
              var inv = [];
              for (var i=0;i<iframes.length;i++){
                var f = iframes[i];
                var s = window.getComputedStyle(f);
                var r = f.getBoundingClientRect();
                inv.push((f.src||'').slice(0,60) + '|' + Math.round(r.width) + 'x' + Math.round(r.height) + '|y=' + Math.round(r.y));
                if (s.display==='none'||s.visibility==='hidden') continue;
                var src = (f.src||'').toLowerCase();
                var nearBtn = rbRect ? Math.abs(r.y - rbRect.y) < 500 : true;
                if ((src.indexOf('turnstile')!==-1 || src.indexOf('challenges.cloudflare')!==-1 || src.indexOf('cloudflare')!==-1)
                    && r.width>=150 && r.height>=30 && r.height<=200 && nearBtn){
                  return {click_x: Math.round(r.x+28), click_y: Math.round(r.y+r.height/2), via: 'iframe'};
                }
              }
              var box = document.querySelector('.cf-turnstile, [data-sitekey], div[id*="turnstile" i], div[class*="turnstile" i]');
              if (box) {
                var br = box.getBoundingClientRect();
                if (br.width > 50 && br.height > 20) {
                  return {click_x: Math.round(br.x+28), click_y: Math.round(br.y+br.height/2), via: 'container', inv: inv};
                }
              }
              return {click_x: -1, click_y: -1, via: 'none', inv: inv};
            })()
            """
        )
    except Exception:
        return None


def renew_btn_rect(sb):
    try:
        return sb.execute_script(
            """
            (function(){
              var b = Array.from(document.querySelectorAll('button, a'))
                .find(function(x){ return (x.innerText||'').indexOf('Renew Server') !== -1; });
              if (!b) return null;
              b.scrollIntoView({block: 'center', inline: 'center'});
              var r = b.getBoundingClientRect();
              return {x: r.x, y: r.y, w: r.width, h: r.height};
            })()
            """
        )
    except Exception:
        return None


def solve_turnstile(sb, max_attempts=3):
    if len(get_turnstile_token(sb)) > 20:
        print("✅ Turnstile Token 已就绪")
        return True
    for attempt in range(1, max_attempts + 1):
        dismiss_support_modal(sb)
        dismiss_overlays(sb)
        time.sleep(1)
        rect = renew_btn_rect(sb)
        if not rect:
            print(f"⚠️ 第{attempt}次未找到 Renew 按钮")
            time.sleep(3)
            continue
        try:
            vw = sb.execute_script("(function(){ return window.innerWidth; })()")
        except Exception:
            vw = "?"
        time.sleep(15)  # 静置等小组件完全渲染（实测教训：渲染不足时点击必失败）
        wx, wy, toolbar = get_window_offset(sb)
        btn_cx = rect["x"] + rect["w"] / 2
        btn_cy = rect["y"] + rect["h"] / 2
        print(f"🧭 第{attempt}次: viewport={vw} Renew按钮中心=({btn_cx:.0f},{btn_cy:.0f}) 开始横向扫描验证框")
        # 验证框在按钮同行左侧；相对偏移随布局变体漂移（实测 dx -200..-390、dy 约 0，旧版 dy=+13 偏出框外）。
        # 以 dx=-362、dy=0 为中心做二维网格扫描，命中即停。
        hit = False
        dxs = [-362, -337, -387, -312, -412, -287, -437, -262, -462, -237, -487, -212]
        for dy in (0, -10, 10):
            if hit:
                break
            for off in dxs:
                tx = btn_cx + off + wx
                if tx < 5:
                    continue
                xdotool_click(tx, btn_cy + dy + wy + toolbar)
                time.sleep(1.2)
                if len(get_turnstile_token(sb)) > 20:
                    print(f"✅ Turnstile 验证通过（偏移 {off},{dy}）")
                    hit = True
                    break
        if hit:
            return True
        try:
            print("🖱️ 备选 uc_gui_click_captcha")
            sb.uc_gui_click_captcha()
        except Exception as e:
            print(f"⚠️ uc_gui_click_captcha 异常: {e}")
        for _ in range(20):
            time.sleep(0.5)
            if len(get_turnstile_token(sb)) > 20:
                print("✅ Turnstile 验证通过（uc_gui）")
                return True
        time.sleep(2)
    sb.save_screenshot("turnstile_fail.png")
    return False


def parse_next_renewal_minutes(state_text_next: str):
    """NEXT RENEWAL AVAILABLE 为绝对时间字符串时，返回距今分钟数（解析失败返回 None）。
    面板英文格式如 'Dec 09, 2026, 03:31:52 AM' 为 UTC 时间。"""
    if not state_text_next:
        return None
    s = state_text_next.strip()
    for fmt in ("%b %d, %Y, %I:%M:%S %p", "%b %d, %Y, %I:%M %p"):
        try:
            dt = datetime.datetime.strptime(s, fmt).replace(tzinfo=datetime.timezone.utc)
            return (dt - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 60.0
        except Exception:
            continue
    for fmt in ("%Y年%m月%d日 %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.datetime.strptime(s, fmt)
            return (dt - datetime.datetime.now()).total_seconds() / 60.0
        except Exception:
            continue
    return None


def try_start_server(sb):
    """续期后若服务器仍未 Running，尝试在 Console 页点 Start"""
    try:
        sb.open(SERVER_URL)
        time.sleep(4)
        dismiss_overlays(sb)
        text = page_text(sb)
        if "Running" in text or "Online" in text:
            print("🟢 服务器已是 Running/Online")
            return True
        clicked = sb.execute_script(
            """
            (function(){
              var b = Array.from(document.querySelectorAll('button, a'))
                .find(function(x){ var t=(x.innerText||'').trim(); return t === 'Start' && !x.disabled; });
              if (b) { b.click(); return true; }
              return false;
            })();
            """
        )
        if clicked:
            print("▶️ 已点击 Start，等待启动...")
            time.sleep(20)
            text = page_text(sb)
            ok = ("Running" in text or "Online" in text)
            print("🟢 启动成功" if ok else "⚠️ 点了 Start 但状态未确认 Running，见截图")
            if not ok:
                sb.save_screenshot("start_unconfirmed.png")
            return ok
        print("⚠️ 未找到可点击的 Start 按钮")
        sb.save_screenshot("no_start_btn.png")
        return False
    except Exception as e:
        print(f"⚠️ Start 尝试异常: {e}")
        return False


def try_cookie_login(sb):
    """用 TICK_COOKIES（JSON 数组 [{name, value, domain}]）恢复会话，成功则跳过密码登录"""
    if not TICK_COOKIES_RAW:
        return False
    import json as _json
    try:
        cookies = _json.loads(TICK_COOKIES_RAW)
    except Exception as e:
        print(f"⚠️ TICK_COOKIES 解析失败: {e}")
        return False
    sb.open("https://tickhosting.com/")
    time.sleep(2)
    for c in cookies:
        try:
            sb.driver.add_cookie({
                "name": c.get("name", ""), "value": c.get("value", ""),
                "domain": c.get("domain", "tickhosting.com"), "path": c.get("path", "/"),
            })
        except Exception:
            pass
    sb.open(INFO_URL)
    time.sleep(4)
    if "/auth/login" not in sb.get_current_url() and not is_blocked(sb):
        print("✅ Cookie 会话登录成功")
        return True
    print("⚠️ Cookie 会话已失效，回退密码登录")
    return False


def fill_by_js(sb, kind, text):
    """按语义定位输入框并填值（不依赖具体 id/name）：kind=email|password。
    返回 True 表示已填入且回读长度一致。"""
    import json as _json
    js = """
    (function(){
      var kind = %s, val = %s;
      var inputs = Array.from(document.querySelectorAll('input'));
      var el = null;
      if (kind === 'password') {
        el = inputs.find(function(i){ return i.type === 'password'; });
      } else {
        el = inputs.find(function(i){ return i.type === 'email'; })
          || inputs.find(function(i){ return ((i.name||'') + ' ' + (i.id|| '')).toLowerCase().indexOf('email') !== -1; })
          || inputs.find(function(i){ return (i.type === 'text' || i.type === '') && (i.placeholder||'').indexOf('@') !== -1; })
          || inputs.find(function(i){ return i.type === 'text' && i.offsetParent !== null; });
      }
      if (!el) return 'notfound';
      el.scrollIntoView({block: 'center'});
      el.focus();
      var setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;
      setter.call(el, val);
      el.dispatchEvent(new Event('input', {bubbles: true}));
      el.dispatchEvent(new Event('change', {bubbles: true}));
      return el.value.length === val.length ? 'ok' : ('len:' + el.value.length);
    })()
    """ % (_json.dumps(kind), _json.dumps(text))
    try:
        return sb.execute_script(js) == "ok"
    except Exception as e:
        print(f"⚠️ JS 填{kind}异常: {e}")
        return False


def do_login(sb):
    if try_cookie_login(sb):
        return
    # 2026-12-19 04:31/04:53 两连败：同一出口 02:00 能登、其余时刻卡登录页，
    # 截图报错 "This recaptcha instance did not render yet"——提交时 reCAPTCHA
    # 还没渲染好就被拒。提交前等 reCAPTCHA 就绪，仍卡登录页则整轮重试，
    # 不要一次失败就整轮报废。
    last_err = ""
    for attempt in range(1, 5):
        sb.open(LOGIN_URL)
        time.sleep(5)
        if is_blocked(sb):
            sb.save_screenshot("blocked.png")
            last_err = "站点返回 VPN/Proxy Blocked 拦截页"
            print(f"⚠️ 登录第{attempt}次被拦截，30 秒后重试")
            time.sleep(30)
            continue
        # 等表单渲染（走代理时首屏可能较慢，最多等 30 秒）
        for _ in range(15):
            if sb.execute_script("(function(){ return document.querySelectorAll('input').length; })()") or 0:
                break
            time.sleep(2)
        if not fill_by_js(sb, "email", TICK_EMAIL):
            sb.save_screenshot("login_email_fail.png")
            raise RuntimeError("邮箱输入框定位/填写失败（页面结构见截图）")
        if not fill_by_js(sb, "password", TICK_PASSWORD):
            sb.save_screenshot("login_pw_fail.png")
            raise RuntimeError("密码输入框定位/填写失败（页面结构见截图）")
        # 等 reCAPTCHA 渲染就绪再提交（最多 40 秒；页面无 reCAPTCHA 时
        # grecaptcha 不存在则不等，避免无谓拖延）
        for _ in range(20):
            ready = sb.execute_script(
                "(function(){"
                " if (!window.grecaptcha) return 'none';"
                " var f = document.querySelector('iframe[src*=\"recaptcha\"]');"
                " var t = document.querySelector('textarea[name=\"g-recaptcha-response\"]');"
                " return (f || t) ? 'ready' : 'waiting';"
                "})()"
            )
            if ready != "waiting":
                break
            time.sleep(2)
        else:
            print("⚠️ reCAPTCHA 40 秒未渲染，仍尝试提交")
        time.sleep(1)
        clicked = sb.execute_script(
            """
            (function(){
              var b = Array.from(document.querySelectorAll('button, input[type="submit"]'))
                .find(function(x){ return ((x.innerText||x.value||'').trim().toLowerCase() === 'sign in'); });
              if (b) { b.click(); return true; }
              return false;
            })();
            """
        )
        if not clicked:
            sb.click("button[type='submit']")
        # 走慢出口时登录请求可能挂几十秒（2026-12-19 01:56 候选1 出口登录卡在
        # Signing In...，只等 6 秒就误判失败）；轮询等跳转，最长 60 秒。
        for _ in range(30):
            time.sleep(2)
            if "/auth/login" not in sb.get_current_url():
                break
        if "/auth/login" not in sb.get_current_url():
            print(f"✅ 登录成功（第{attempt}次）: {sb.get_current_url()}")
            return
        sb.save_screenshot("login_fail.png")
        banner = sb.execute_script(
            "(function(){ var e = document.body ? document.body.innerText : '';"
            " var m = e.match(/ERROR[^\\n]*/); return m ? m[0].slice(0, 120) : ''; })()"
        ) or ""
        last_err = f"登录后仍停留在登录页 {banner}".strip()
        print(f"⚠️ 登录第{attempt}次失败: {last_err}，15 秒后重试")
        time.sleep(15)
    raise RuntimeError(f"登录重试 4 次仍失败: {last_err}，当前 URL: {sb.get_current_url()}")


def reload_renewal_page(sb):
    """打开续期页并轮询等卡片渲染（走代理慢、长等待后会话可能过期）。
    2026-12-15 实测：冷却等 45 分钟后只 sleep 4 秒解析，Renew 按钮找不到，
    每轮只续 1 次就退出。轮询 40 秒，落到登录页则重新登录后重试一次。"""
    st = {"btn_exists": False, "expires_on": "", "renewals_today": "",
          "next_renewal": "", "btn_disabled": True, "btn_text": "", "suspended": False}
    # 2026-12-16 实测：冷却等待后重载被拦，8 次 x 60 秒仍未解封整轮失败
    # （当时已续 1/6、到期 07:33 UTC）。拦截窗口可达数十分钟（候选阶段
    # 实测 >40 分钟），被拦重试放宽到 30 次 x 90 秒；非拦截的未渲染仍 8 次。
    _try = 0
    _blocked_tries = 0
    while _try < 8 and _blocked_tries < 30:
        _try += 1
        sb.open(INFO_URL)
        for _ in range(20):
            time.sleep(2)
            dismiss_overlays(sb)
            if is_blocked(sb):
                # 自身出口拦截是间歇性的（2026-12-15 冷却后重载被拦，整轮失败）：
                # 等 90 秒重载重试，不要直接抛错退出；被拦不计入未渲染次数
                _blocked_tries += 1
                _try -= 1
                print(f"⚠️ 续期页被 VPN/Proxy Blocked 拦截（第{_blocked_tries}次），等 90 秒重试")
                time.sleep(90)
                break
            if "/auth/login" in sb.get_current_url():
                print("⚠️ 会话已过期（落到登录页），重新登录")
                do_login(sb)
                break
            st = parse_renewal_state(sb)
            if st["btn_exists"] or st["expires_on"]:
                return st
        print(f"⚠️ 第{_try}次打开续期页未渲染出卡片（页面文本 {len(page_text(sb))} 字，URL={sb.get_current_url()}），重载重试")
    if is_blocked(sb):
        raise RuntimeError(f"进入服务器页时被 VPN/Proxy Blocked 拦截（重试 {_blocked_tries} 次仍被拦）")
    return st


def main():
    result, expires, renewals, note = "未知", "", "", ""
    sb_kwargs = {"uc": True, "headless": False}
    if RENEW_PROXY:
        sb_kwargs["proxy"] = RENEW_PROXY
        print(f"🌐 浏览器走代理: {RENEW_PROXY}")
    with SB(**sb_kwargs) as sb:
        try:
            do_login(sb)
            st = reload_renewal_page(sb)
            print(f"📄 续期页文本长度: {len(page_text(sb))}")
            expires, renewals = st["expires_on"], st["renewals_today"]
            print(f"📊 状态: expires={expires} renewals={renewals} next={st['next_renewal']} "
                  f"btn_exists={st['btn_exists']} btn_disabled={st['btn_disabled']} suspended={st['suspended']}")
            _m = re.match(r"(\d+)\s*/\s*(\d+)", renewals or "")
            if _m and int(_m.group(1)) >= int(_m.group(2)):
                print("🎉 今日续期次数已用满（6/6），任务完成，无需续期")
                send_tg("今日续期已完成（次数用满）", expires, renewals, "工作流巡检：已满额")
                return
            if not st["btn_exists"]:
                sb.save_screenshot("no_renew_btn.png")
                result, note = "未找到 Renew 按钮", "页面结构可能已变化，见截图"
                send_tg(result, expires, renewals, note)
                return
            # 冷却未结束时先等（验证 token 几分钟过期，提前过验证+点击是无效空转，v6.12 实测）
            _w = parse_next_renewal_minutes(st.get("next_renewal", ""))
            if _w is not None and _w > 2:
                nap = int(_w * 60) + 75
                print(f"⏳ 冷却中，{_w:.0f} 分钟后可续；本轮内先等待 {nap//60} 分钟")
                while nap > 0:
                    chunk = min(nap, 600)
                    time.sleep(chunk)
                    nap -= chunk
                st = reload_renewal_page(sb)
                expires, renewals = st["expires_on"], st["renewals_today"]
            # 先过 Turnstile，按钮才会启用
            if st["btn_disabled"]:
                if not solve_turnstile(sb):
                    result, note = "Turnstile 未通过", "Renew 按钮仍禁用"
                    sb.save_screenshot("renew_disabled.png")
                    send_tg(result, expires, renewals, note)
                    return
                time.sleep(2)
                st = parse_renewal_state(sb)
            # 循环续期：每轮 Turnstile -> Renew -> 等广告 -> 校验到期时间
            successes = 0
            last_note = ""
            for round_no in range(1, 13):
                if round_no > 1:
                    st = reload_renewal_page(sb)
                else:
                    st = parse_renewal_state(sb)
                old_expires = st["expires_on"]
                _w = parse_next_renewal_minutes(st.get("next_renewal", ""))
                if _w is not None and _w > 2:
                    nap = int(_w * 60) + 75
                    print(f"⏳ 第{round_no}轮冷却中，{_w:.0f} 分钟后可续；本轮内等待 {nap//60} 分钟")
                    while nap > 0:
                        chunk = min(nap, 600)
                        time.sleep(chunk)
                        nap -= chunk
                    st = reload_renewal_page(sb)
                    old_expires = st["expires_on"]
                if st["btn_disabled"]:
                    if not solve_turnstile(sb):
                        last_note = f"第{round_no}轮 Turnstile 未通过"
                        break
                    # 实测：Turnstile token 几分钟内过期，通过后必须立刻点 Renew（曾因耽搁 8 分钟被服务端拒 Captcha verification failed）
                    st = parse_renewal_state(sb)
                clicked = sb.execute_script(
                    """
                    (function(){
                      var b = Array.from(document.querySelectorAll('button, a'))
                        .find(function(x){ return (x.innerText||'').indexOf('Renew Server') !== -1 && !x.disabled; });
                      if (b) { b.click(); return true; }
                      return false;
                    })();
                    """
                )
                if not clicked:
                    last_note = f"第{round_no}轮 Renew 按钮不可点击 (btn_text={st['btn_text']})"
                    break
                print(f"▶️ 第{round_no}轮已点击 Renew Server，等待奖励广告完整播完（切勿提前关闭 rewarded 广告，曾因此续期失败）...")
                deadline = time.time() + 90
                new_state = st
                while time.time() < deadline:
                    time.sleep(5)
                    dismiss_overlays(sb)
                    new_state = parse_renewal_state(sb)
                    if new_state["expires_on"] and new_state["expires_on"] != old_expires:
                        break
                expires, renewals = new_state["expires_on"], new_state["renewals_today"]
                if expires and expires != old_expires:
                    successes += 1
                    last_note = f"第{round_no}轮 +4h: {old_expires} → {expires}"
                    print(f"✅ {last_note}")
                else:
                    # 可能是 45 分钟冷却未到：NEXT RENEWAL 在 50 分钟内就等到点重试本轮
                    wait_min = parse_next_renewal_minutes(new_state.get("next_renewal", ""))
                    if wait_min is not None and 0 < wait_min <= 50:
                        print(f"⏳ 冷却中，等待 {wait_min:.0f} 分钟到下一次可续期时间...")
                        time.sleep(min(wait_min * 60 + 30, 50 * 60))
                        sb.open(INFO_URL)
                        time.sleep(4)
                        dismiss_overlays(sb)
                        continue
                    sb.save_screenshot(f"renew_unconfirmed_{round_no}.png")
                    last_note = f"第{round_no}轮已点击但到期时间未变化，停止循环"
                    print(f"⚠️ {last_note}")
                    break
                # 当日次数用完（x/6 且分子>=6）则停
                m = re.match(r"(\d+)\s*/\s*(\d+)", renewals or "")
                if m and int(m.group(1)) >= int(m.group(2)):
                    last_note += "；当日续期次数已用完"
                    break
                # 已推到未来足够远（到期字符串含今天之后日期的粗判由下一轮状态决定），短歇后继续下一轮
                time.sleep(10)
            if successes:
                result = f"续期成功 x{successes} (+{4*successes}h)"
                note = last_note
                # 恢复节点：面板 Start 对休眠服是禁用状态（平台机制），唤醒由 Monitor 工作流的协议登录触发；
                # 这里只做一次状态确认，不把 Hibernating 记为失败
                if try_start_server(sb):
                    note += "；服务器已 Running"
                else:
                    note += "；服务器休眠中，Monitor 将自动唤醒"
            else:
                result, note = "续期未成功", last_note
            send_tg(result, expires, renewals, note)
        except Exception as e:
            try:
                sb.save_screenshot("error.png")
            except Exception:
                pass
            send_tg(f"续期失败: {e}", expires, renewals)
            raise


if __name__ == "__main__":
    main()
