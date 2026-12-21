"""2.0 离线验收。在独立数据目录启动客户端，拍摄新装界面并检查响应式布局。

从仓库根目录运行 python -m tools.check_client_v2 --out .shots/v2
Windows 需要已安装 Edge。输出目录须为空。测试不读取用户配置或访问内容提供方。
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import time
import uuid

from tools.make_readme_shots import Browser, find_edge, free_port

SIZES = [(320, 660), (375, 812), (390, 844), (480, 680), (565, 800), (600, 750),
         (735, 768), (760, 760), (761, 760), (790, 640), (940, 768), (960, 680),
         (1050, 720), (1100, 720), (1280, 840), (1500, 876)]
VIEWS = ("chat", "compare", "timeline", "kb", "manage", "review", "health",
         "browse", "backups", "update", "settings", "about")


def check(b: Browser, port: int, out: Path, temp: Path):
    def js(expression: str, delay=0):
        result = b.call("Runtime.evaluate", dict(expression=expression, returnByValue=True, awaitPromise=True))
        if "exceptionDetails" in result:
            message = result["exceptionDetails"].get("exception", {}).get("description", expression)
            raise RuntimeError(message[:500])
        if delay:
            time.sleep(delay)
        return result["result"].get("value")

    def shot(name, width=1280, height=840):
        b.set_viewport(width, height)
        time.sleep(.38)
        count = b.shoot(out / (name + ".png"))
        assert count > 10000, name
        print(f"{name} {width} × {height} · {count:,} B", flush=True)

    def click(css):
        js("document.querySelector(" + json.dumps(css) + ").click()", .21)

    def wait_for(expression):
        limit = time.monotonic() + 12
        while not js(expression):
            if time.monotonic() > limit:
                raise RuntimeError(expression + str(js("window._errors"))[:300])
            time.sleep(.08)

    b.call("Page.addScriptToEvaluateOnNewDocument", {"source": """
        window._errors = [];
        window.addEventListener('error', e => _errors.push(String(e.message)));
        window.addEventListener('unhandledrejection', e => _errors.push(String(e.reason)));
        document.addEventListener('securitypolicyviolation', e => _errors.push(e.violatedDirective+' '+e.blockedURI));
    """})
    b.set_viewport(1280, 840)
    b.open(f"http://127.0.0.1:{port}/", settle=1.2)
    wait_for("!!PLAYER && !!CURRENT_CONFIG && !$('wizard').classList.contains('hidden')")
    shot("welcome")
    click("#wizard-skip")
    wait_for("$('wizard').classList.contains('hidden') && $('toast').classList.contains('hidden')")
    assert js("!APP_STATE.llm_ready && !CURRENT_CONFIG.answer.auto_web && !CURRENT_CONFIG.auto_update.enabled"
              " && !CURRENT_CONFIG.auto_update.official_watch")
    shot("home")
    js("applyTheme('light', false)", .35)
    shot("day")
    js("applyTheme('dark', false)", .35)
    shot("narrow", 390, 844)
    b.set_viewport(1280, 840)
    js("$('tab-chat').focus();$('tab-chat').dispatchEvent(new KeyboardEvent('keydown',"
       "{key:'ArrowRight',bubbles:true}))", .25)
    assert js("document.activeElement.id === 'tab-compare'")
    wait_for("!!document.querySelector('select[data-side]')")
    shot("compare", 1280, 906)
    click("[data-swap]")
    assert js("selections.roles[0] === '小吱'")
    click("[data-group=arcs]")
    shot("arcs", 1280, 906)
    click("#tab-timeline")
    wait_for("!!document.querySelector('.entry')")
    shot("timeline", 1280, 906)
    if js("!$('deadlines').hidden"):
        click("[data-deadline]")
        assert js("!!document.querySelector('.entry details[open]') && document.activeElement.tagName==='SUMMARY'")
        js("$('time-kind').value='延期';$('time-kind').dispatchEvent(new Event('input'))")
        assert js("$('deadlines').hidden")
        js("$('time-kind').value='';$('time-kind').dispatchEvent(new Event('input'))")

    click("#tab-kb")
    wait_for("!!LIB_DATA")
    assert js("LIB_DATA.stats.facts === 268 && LIB_DATA.stats.documents === 42 && LIB_DATA.stats.chunks === 109")
    shot("library")
    click("[data-view=health]")
    shot("health")
    click("[data-view=browse]")
    wait_for("!!document.querySelector('[data-pick=fact]:enabled')"
             " && !!document.querySelector('[data-pick=document]:enabled')")
    b.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(temp)})
    click("#pack-start")
    click("[data-pick=fact]:enabled")
    click("[data-pick=document]:enabled")
    js("window.originalConfirm = window.confirm; window.confirm = () => true")
    click("#pack-save")
    js("window.confirm = window.originalConfirm")
    limit = time.monotonic() + 10
    while not list(temp.glob("nte-rag-*.json")):
        if time.monotonic() > limit:
            raise RuntimeError("未生成导出文件")
        time.sleep(.1)
    pack = json.loads(next(temp.glob("nte-rag-*.json")).read_bytes())
    assert len(pack["documents"]) == len(pack["facts"]) == 1 and pack["format"] == "nte-rag-data/1"
    click("#pack-start")
    click("[data-view=manage]")

    click("#tab-chat")
    wait_for("$('toast').classList.contains('hidden') && !!document.querySelector('[data-focus=\"265658-0\"]')")
    click('[data-focus="265658-0"]')
    click("#today summary")
    shot("delay")
    js("$('question').value='妮夏的卡池什么时候结束？'")
    click("#send-btn")
    wait_for("!CHAT_ABORT && !!document.querySelector('.bubble .meta-line')")
    assert js("document.querySelector('.bubble.assistant').innerText.includes('05:59')")
    shot("answer")
    click(".sources summary")
    shot("citations")
    click("#new-chat")

    issues = []
    for name in VIEWS:
        if name in ("review", "health", "browse", "backups", "manage"):
            click("[data-view=" + name + "]")
        else:
            click("#tab-" + name)
        for width, height in SIZES:
            b.set_viewport(width, height)
            overflow = js("""(() => {
              const panel = document.querySelector('.panel.active'), nav = document.querySelector('.topbar');
              const spills = [...document.querySelectorAll('.panel.active *,.topbar *')].filter(el => {
                const r = el.getBoundingClientRect();
                return !el.closest('.combo-list,pre') && (r.right > innerWidth+1 || r.left < -1) && r.width > 1;
              }).map(el => el.tagName+'#'+el.id+'.'+el.className);
              return [panel.scrollWidth-panel.clientWidth, nav.scrollWidth-nav.clientWidth, spills.slice(0,4)];
            })()""")
            if any(overflow):
                issues.append([name, width, overflow])
    report = dict(layouts=len(VIEWS)*len(SIZES), overflow=issues, errors=js("window._errors"))
    (out / "layout.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    assert not issues and not report["errors"], report
    print(report)


def main():
    parser = argparse.ArgumentParser(description="离线客户端截图与验收")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    if any(out.iterdir()):
        parser.error("请选择空目录，避免覆盖已有截图")
    work = Path(__file__).resolve().parents[1] / ".shots"
    work.mkdir(exist_ok=True)
    # 让 Edge 的沙箱进程按父目录继承读取权限。浏览器不使用系统默认配置。
    name = "edge-v2-" + uuid.uuid4().hex[:14]
    temp = work / name
    temp.mkdir()
    try:
        os.environ.update(NTE_RAG_DEV_ENV="0", NTE_RAG_DISABLE_AUTH="0", NTE_RAG_DATA_DIR=str(temp / "data"))
        from app import main as desktop
        port = free_port()
        server, thread, _ = desktop.start_server(port)
        try:
            if not desktop.wait_ready(port, 25):
                raise RuntimeError("客户端未就绪")
            with Browser(find_edge(), temp / "edge", free_port(), 1280, 840) as browser:
                check(browser, port, out, temp)
        finally:
            server.should_exit = True
            thread.join(10)
    finally:
        resolved = temp.resolve()
        if resolved.parent == work.resolve() and resolved.name == name and not temp.is_junction():
            shutil.rmtree(resolved, ignore_errors=True)


if __name__ == "__main__":
    main()
