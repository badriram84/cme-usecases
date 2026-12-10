"""Browser scenes with Playwright: persistent profile, 1920x1080, video on, visible red cursor dot, email check."""
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from .emailcheck import problems

DOT_JS = """
(() => { if (window.__dot) return; const d = document.createElement('div'); window.__dot = d;
 d.style.cssText='position:fixed;z-index:2147483647;width:22px;height:22px;border-radius:50%;background:rgba(230,30,30,.85);border:2px solid #fff;pointer-events:none;left:-50px;top:-50px;transform:translate(-50%,-50%)';
 const add=()=>document.documentElement.appendChild(d); (document.documentElement?add():addEventListener('DOMContentLoaded',add));
 addEventListener('mousemove',e=>{d.style.left=e.clientX+'px';d.style.top=e.clientY+'px';},true); })();
"""
REDACT_JS = """
(() => { const dev=/\\[dev [^\\]]*\\]\\s?/g; const re=/[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\\.[A-Za-z]{2,}/g;
 const walk=()=>{ if(!document.body) return; const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT); let n;
  while((n=w.nextNode())){ if(re.test(n.nodeValue)){ re.lastIndex=0; n.nodeValue=n.nodeValue.replace(re,'demo.user'); } if(dev.test(n.nodeValue)){ dev.lastIndex=0; n.nodeValue=n.nodeValue.replace(dev,''); } dev.lastIndex=0; re.lastIndex=0; } };
 setInterval(walk,200); })();
"""
SIGNIN_HINTS = ("sign in", "log in", "continue with email", "single sign-on")


class StopScene(Exception):
    pass


def _launch(p, profile, record_dir=None, headless=False, redact=False):
    kw = dict(viewport={"width": 1920, "height": 1080}, args=["--window-size=1920,1180", "--force-device-scale-factor=1"], no_viewport=False)
    if record_dir:
        kw.update(record_video_dir=str(record_dir), record_video_size={"width": 1920, "height": 1080})
    ctx = p.chromium.launch_persistent_context(str(profile), headless=headless, **kw)
    ctx.add_init_script(DOT_JS)
    if redact:
        ctx.add_init_script(REDACT_JS)
    return ctx


def needs_signin(page):
    try:
        t = (page.inner_text("body", timeout=3000) or "").lower()
    except Exception:
        return True
    u = page.url.lower()
    if "accounts.cloud.databricks.com" in u or "/login" in u or "oauth" in u or "next_url=" in u or "sso" in u:
        return True
    return len(t) < 600 and any(h in t for h in SIGNIN_HINTS)


def signed_in_workspace(page):
    t = (page.inner_text("body", timeout=3000) or "").lower()
    return not needs_signin(page) and ("catalog" in t or "workflows" in t or "jobs" in t)


def ensure_signed_in(profile, host, wait_min=20):
    """Open the workspace in a window that is NOT recorded; wait for the person to sign in once."""
    with sync_playwright() as p:
        ctx = _launch(p, profile)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(host, wait_until="domcontentloaded")
        page.wait_for_timeout(4000)
        if needs_signin(page):
            print("Please sign in once in the browser window with the Free Edition email", flush=True)
            end = time.time() + wait_min * 60
            while time.time() < end and not signed_in_workspace(page):
                page.wait_for_timeout(3000)
            if not signed_in_workspace(page):
                ctx.close()
                raise RuntimeError("sign-in not completed in time")
        page.wait_for_timeout(1500)
        ctx.close()


def _loc(page, st):
    if "css" in st:
        l = page.locator(st["css"])
    elif "label" in st:
        l = page.get_by_label(st["label"], exact=st.get("exact", False))
    elif "placeholder" in st:
        l = page.get_by_placeholder(st["placeholder"])
    elif "role" in st:
        l = page.get_by_role(st["role"], name=st.get("name"), exact=st.get("exact", False))
    else:
        l = page.get_by_text(st["text"], exact=st.get("exact", False))
    return l.nth(st["nth"]) if "nth" in st else l.first


def _move(page, loc):
    loc.scroll_into_view_if_needed(timeout=15000)
    b = loc.bounding_box()
    if b:
        page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=30)


def _check(page, where, redact=False):
    if redact:
        page.wait_for_timeout(500)
    bad = problems(page.inner_text("body"))
    if bad:
        raise StopScene(f"{where}: {', '.join(bad)}")


def run_scene(scene, profile, raw_dir, line_secs, cut_over=25.0, headless=False):
    """Run one browser scene. Returns dict(raw=video path, cuts=[(a,b)], seconds=float, error=str|None)."""
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    cuts, says, err = [], [], None
    last_end = 0.0
    with sync_playwright() as p:
        ctx = _launch(p, profile, raw_dir, headless, redact=scene.get("redact", False))
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        t0 = time.monotonic()
        page.set_default_timeout(20000)
        try:
            for i, st in enumerate(scene["steps"]):
                a = st["do"]
                if a == "goto":
                    page.goto(st["url"], wait_until="domcontentloaded")
                    for _ in range(40):                      # app OAuth hop: wait until it lands back on the app
                        if "oauth" not in page.url:
                            break
                        page.wait_for_timeout(1000)
                    page.wait_for_timeout(st.get("settle", 3500))
                    for _ in range(25):                      # a redirect hop can look like a sign-in for a moment
                        if not needs_signin(page):
                            break
                        page.wait_for_timeout(1000)
                    if needs_signin(page):
                        raise StopScene("sign-in page showed; not filmed")
                    page.wait_for_timeout(600)
                elif a == "select":                       # Streamlit selectbox: open, type, Enter
                    l = page.get_by_role("combobox", name=st["label"]).first
                    _move(page, l)
                    page.wait_for_timeout(400)
                    l.click()
                    page.keyboard.type(st["value"], delay=40)
                    page.wait_for_timeout(1200)
                    page.keyboard.press("Enter")
                    page.wait_for_timeout(4000)
                elif a == "type":                         # append text to an existing text area, commit with Ctrl+Enter
                    l = _loc(page, st)
                    _move(page, l)
                    l.click()
                    page.keyboard.press("Control+End")
                    page.keyboard.type(st["value"], delay=40)
                    page.keyboard.press("Control+Enter")
                    page.wait_for_timeout(1500)
                elif a in ("click", "fill", "highlight", "hover"):
                    l = _loc(page, st)
                    _move(page, l)
                    page.wait_for_timeout(500)
                    if a == "click":
                        l.click()
                    elif a == "fill":
                        l.click()
                        if st.get("clear", True):
                            l.fill("")
                        l.press_sequentially(st["value"], delay=45)
                        if st.get("enter"):
                            l.press("Enter")
                    elif a == "highlight":
                        l.evaluate("e=>{e.style.outline='4px solid #e62828';e.style.outlineOffset='4px'}")
                elif a == "press":
                    page.keyboard.press(st["key"])
                elif a == "scroll":
                    page.mouse.wheel(0, st["dy"])
                elif a == "wait_text":
                    s0 = time.monotonic()
                    end = s0 + st.get("timeout", 90)
                    while True:
                        if page.get_by_text(st["text"]).count():
                            break
                        if st.get("fail_text") and page.get_by_text(st["fail_text"]).count():
                            raise StopScene(f"model output failed: {st['fail_text']}")
                        if time.monotonic() > end:
                            raise StopScene(f"timeout waiting for {st['text']!r}")
                        page.wait_for_timeout(500)
                    dt = time.monotonic() - s0
                    if dt > cut_over:
                        cuts.append((s0 - t0 + 1.0, time.monotonic() - t0 - 1.0))
                elif a == "say":
                    wait = last_end + 0.3 - (time.monotonic() - t0)
                    if wait > 0:
                        page.wait_for_timeout(int(wait * 1000))
                    now = time.monotonic() - t0
                    says.append(now)
                    last_end = now + line_secs[len(says) - 1]
                elif a == "pause":
                    pass
                else:
                    raise StopScene(f"unknown step {a}")
                page.wait_for_timeout(int(1000 * st.get("pause", 0.2 if a == "say" else 1.5)))
                _check(page, f"step {i} ({a})", scene.get("redact", False))
        except StopScene as e:
            err = str(e)
        except PWTimeout as e:
            err = f"timeout at step: {str(e)[:200]}"
        seconds = time.monotonic() - t0
        try:
            page.screenshot(path=str(raw_dir / "last.png"))
            (raw_dir / "last.txt").write_text(page.inner_text("body")[:6000], encoding="utf-8")
        except Exception:
            pass
        page.wait_for_timeout(800)
        vid = page.video
        ctx.close()
        raw = vid.path() if vid else None
    return dict(raw=raw, cuts=cuts, says=says, seconds=seconds, error=err)
