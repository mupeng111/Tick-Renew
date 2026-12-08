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
if len(_parts) < 2 or not _parts[0] or not _parts[1]:
    raise SystemExit("TICK_ACCOUNT 未配置或格式错误，应为: 邮箱,密码")

TICK_EMAIL = _parts[0]
TICK_PASSWORD = _parts[1]
SERVER_ID = os.environ.get("TICK_SERVER_ID", "272b5157").strip() or "272b5157"
SERVER_NAME = os.environ.get("TICK_SERVER_NAME", "renqi").strip() or "renqi"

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
        return sb.execute_script("return document.body ? document.body.innerText : '';") or ""
    except Exception:
        return ""


def is_blocked(sb):
    t = page_text(sb)
    return "VPN/Proxy Blocked" in t or "VPN/Proxy Detected" in t


def dismiss_overlays(sb):
    """关掉右下角 Sponsored Content 浮层（优先 Minimize，避免倒计时未结束时 Close 禁用）"""
    try:
        sb.execute_script(
            """
            return (function(){
              var btns = Array.from(document.querySelectorAll('button, a, div[role="button"]'));
              var m = btns.find(function(b){ return (b.innerText||'').trim().toLowerCase() === 'minimize'; });
              if (m) { m.click(); return 'minimized'; }
              var c = btns.find(function(b){ return (b.innerText||'').trim().toLowerCase() === 'close' && !b.disabled; });
              if (c) { c.click(); return 'closed'; }
              return '';
            })();
            """
        )
    except Exception:
        pass


def parse_renewal_state(sb):
    """解析 Server Renewal 卡片：EXPIRES ON / RENEWALS TODAY / NEXT RENEWAL / Renew 按钮状态"""
    text = page_text(sb)
    exp = re.search(r"EXPIRES ON[:\s]*([^\n]+)", text, re.IGNORECASE)
    ren = re.search(r"RENEWALS TODAY[:\s]*([^\n]+)", text, re.IGNORECASE)
    nxt = re.search(r"NEXT RENEWAL AVAILABLE[:\s]*([^\n]+)", text, re.IGNORECASE)
    btn = sb.execute_script(
        """
        return (function(){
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
            info = sb.execute_script("return {outer: window.outerHeight, inner: window.innerHeight};")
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
            return (function(){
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
            return (function(){
              var iframes = document.querySelectorAll('iframe');
              for (var i=0;i<iframes.length;i++){
                var src=(iframes[i].src||'').toLowerCase();
                if (src.indexOf('turnstile')===-1 && src.indexOf('challenges.cloudflare')===-1) continue;
                var s=window.getComputedStyle(iframes[i]);
                var r=iframes[i].getBoundingClientRect();
                if (s.display==='none'||s.visibility==='hidden') continue;
                if (r.width>=200 && r.height>=40 && r.height<=140){
                  iframes[i].scrollIntoView({block:'center', inline:'center'});
                  var r2=iframes[i].getBoundingClientRect();
                  return {click_x: Math.round(r2.x+28), click_y: Math.round(r2.y+r2.height/2)};
                }
              }
              return null;
            })();
            """
        )
    except Exception:
        return None


def solve_turnstile(sb, max_attempts=3):
    if len(get_turnstile_token(sb)) > 20:
        print("✅ Turnstile Token 已就绪")
        return True
    for attempt in range(1, max_attempts + 1):
        coords = None
        for _ in range(10):
            coords = locate_turnstile_checkbox(sb)
            if coords:
                break
            time.sleep(1)
        if not coords:
            print(f"⚠️ 第{attempt}次未找到 Turnstile 复选框")
            continue
        time.sleep(15)  # 静置等小组件完全渲染，降低验证失败率
        wx, wy, toolbar = get_window_offset(sb)
        print(f"🖱️ 第{attempt}/{max_attempts}次点击 Turnstile: ({coords['click_x']+wx}, {coords['click_y']+wy+toolbar})")
        xdotool_click(coords["click_x"] + wx, coords["click_y"] + wy + toolbar)
        for _ in range(30):
            time.sleep(0.5)
            if len(get_turnstile_token(sb)) > 20:
                print("✅ Turnstile 验证通过")
                return True
        time.sleep(2)
    sb.save_screenshot("turnstile_fail.png")
    return False



def parse_next_renewal_minutes(state_text_next: str):
    """NEXT RENEWAL AVAILABLE 为绝对时间字符串时，返回距今分钟数（解析失败返回 None）"""
    if not state_text_next:
        return None
    for fmt in ("%Y年%m月%d日 %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.datetime.strptime(state_text_next.strip(), fmt)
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
            return (function(){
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


def do_login(sb):
    sb.open(LOGIN_URL)
    time.sleep(3)
    if is_blocked(sb):
        sb.save_screenshot("blocked.png")
        raise RuntimeError("站点返回 VPN/Proxy Blocked 拦截页（数据中心 IP 被拦），本轮中止")
    # 邮箱/密码字段：按 type 定位，兼容站点的具体 id/name 变化
    safe_type(sb, "input[type='email'], input[name='email']", TICK_EMAIL)
    safe_type(sb, "input[type='password'], input[name='password']", TICK_PASSWORD)
    clicked = sb.execute_script(
        """
        return (function(){
          var b = Array.from(document.querySelectorAll('button, input[type="submit"]'))
            .find(function(x){ return ((x.innerText||x.value||'').trim().toLowerCase() === 'sign in'); });
          if (b) { b.click(); return true; }
          return false;
        })();
        """
    )
    if not clicked:
        sb.click("button[type='submit']")
    time.sleep(5)
    if "/auth/login" in sb.get_current_url():
        sb.save_screenshot("login_fail.png")
        raise RuntimeError(f"登录后仍停留在登录页，当前 URL: {sb.get_current_url()}")
    print(f"✅ 登录成功: {sb.get_current_url()}")


def main():
    result, expires, renewals, note = "未知", "", "", ""
    with SB(uc=True, headless=False) as sb:
        try:
            do_login(sb)
            sb.open(INFO_URL)
            time.sleep(4)
            dismiss_overlays(sb)
            if is_blocked(sb):
                raise RuntimeError("进入服务器页时被 VPN/Proxy Blocked 拦截")
            st = parse_renewal_state(sb)
            expires, renewals = st["expires_on"], st["renewals_today"]
            print(f"📊 状态: expires={expires} renewals={renewals} next={st['next_renewal']} "
                  f"btn_exists={st['btn_exists']} btn_disabled={st['btn_disabled']} suspended={st['suspended']}")
            if not st["btn_exists"]:
                sb.save_screenshot("no_renew_btn.png")
                result, note = "未找到 Renew 按钮", "页面结构可能已变化，见截图"
                send_tg(result, expires, renewals, note)
                return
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
            for round_no in range(1, 7):
                st = parse_renewal_state(sb)
                old_expires = st["expires_on"]
                if st["btn_disabled"]:
                    if not solve_turnstile(sb):
                        last_note = f"第{round_no}轮 Turnstile 未通过"
                        break
                    # 实测：Turnstile token 几分钟内过期，通过后必须立刻点 Renew（曾因耽搁 8 分钟被服务端拒 Captcha verification failed）
                    st = parse_renewal_state(sb)
                clicked = sb.execute_script(
                    """
                    return (function(){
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
                # 恢复节点：续期后确保服务器已启动
                if try_start_server(sb):
                    note += "；服务器已 Running"
                else:
                    note += "；服务器启动状态未确认，请看截图"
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
