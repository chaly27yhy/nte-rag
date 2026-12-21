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
              " && !CURRENT_CONFIG.auto_update.official_watch && !CURRENT_CONFIG.auto_update.official_sync")
    assert js("APP_STATE.notice_freshness.stale && $('notice-freshness').textContent==='可能过期'"
              " && $('model-choice').hidden && $('source-model-choice').hidden && !$('topic-model-note').hidden")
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
    assert js("LIB_DATA.stats.facts === 270 && LIB_DATA.stats.documents === 42 && LIB_DATA.stats.chunks === 109")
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
    assert js("!!document.querySelector('.answer-review [data-open-sync]')"
              " && document.querySelector('.bubble.assistant').dataset.raw.includes('可能过期')")
    shot("answer")
    click(".sources summary")
    js("document.querySelector('.sources')?.scrollIntoView({block:'end',behavior:'instant'})", .25)
    shot("citations", 1280, 906)
    click("#new-chat")
    js("$('question').value='薄荷和娜娜莉谁的初始攻击力更高？'")
    click("#send-btn")
    wait_for("!CHAT_ABORT && !!document.querySelector('.direct-result')")
    assert js("document.querySelector('.direct-result').innerText.includes('高 5 点')"
              " && !document.querySelector('.answer-review') && document.querySelectorAll('.cite-excerpt').length===2")
    click(".sources summary")
    shot("offline")
    click("#new-chat")
    js("$('question').value='1.5「银河暂留」1阶效果是什么？'")
    click("#send-btn")
    wait_for("!CHAT_ABORT && !!document.querySelector('.sources summary')")
    click(".sources summary")
    assert js("!!document.querySelector('.cite-list.is-multi') && document.querySelector('.sources').innerText.includes('多源对照')")
    js("document.querySelector('.sources')?.scrollIntoView({block:'end',behavior:'instant'})", .25)
    shot("multisource", 1280, 906)
    click("#new-chat")
    click("#tab-update")
    wait_for("!!document.querySelector('#source-list input, #source-list .source-item, #source-list .src-item, #source-list label')")
    js("const el=$('source-list'); if(el){ el.scrollTop=el.scrollHeight; el.closest('.card')?.scrollIntoView({block:'start',behavior:'instant'}); }", .25)
    shot("update", 1280, 960)
    click("#tab-settings")
    click("#appearance-jump")
    wait_for("document.activeElement.id === 'appearance' && [...document.querySelectorAll('#scene-options button:not([hidden]) img')].length >= 6 && [...document.querySelectorAll('#scene-options button:not([hidden]) img')].every(img => img.complete && img.naturalWidth > 0)")
    js("$('appearance').scrollIntoView({block:'start',behavior:'instant'})", .25)
    shot("appearance", 1280, 920)
    click('[data-scene-opt="mintcat"]')
    wait_for("document.documentElement.dataset.scene === 'mintcat'")
    click("#tab-chat")
    wait_for("!!document.querySelector('.feature-body') && $('toast').classList.contains('hidden')")
    shot("mintcat", 1280, 840)
    click("#tab-settings")
    click('[data-scene-opt="auto"]')
    wait_for("CURRENT_CONFIG.ui.scene === 'auto'")
    click("#tab-chat")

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
              const spills = [...document.querySelectorAll('.panel.active *,.topbar *,#status-pills *')].filter(el => {
                const r = el.getBoundingClientRect();
                return !el.closest('.combo-list,pre') && (r.right > innerWidth+1 || r.left < -1) && r.width > 1;
              }).map(el => el.tagName+'#'+el.id+'.'+el.className);
              return [panel.scrollWidth-panel.clientWidth, nav.scrollWidth-nav.clientWidth, spills.slice(0,4)];
            })()""")
            if any(overflow):
                issues.append([name, width, overflow])
    report = dict(layouts=len(VIEWS)*len(SIZES), overflow=issues, errors=js("window._errors"))
    # 用内置图标和风景走与用户选图相同的 change 事件。上面的截图始终拍摄默认外观。
    click("#tab-settings")
    click("#appearance-jump")
    wait_for("document.activeElement.id === 'appearance'")
    click('[data-palette="classic"]')
    wait_for("document.documentElement.dataset.palette === 'classic' && !CURRENT_CONFIG.ui.vivid")
    for slot in ("avatar", "cover"):
        js("""(async slot => {
          const png = await (await fetch(slot === 'avatar' ? '/icon.png' : '/nitsa.png')).blob();
          const files = new DataTransfer();
          files.items.add(new File([png], 'test.png', {type:'image/png'}));
          const input = $(slot+'-file');
          input.files = files.files;
          input.dispatchEvent(new Event('change'));
        })(""" + json.dumps(slot) + ")")
        wait_for(f"!!artwork.{slot} && !$('{slot}-pick').disabled && $('{slot}-preview').naturalWidth>0")
    wait_for("document.documentElement.dataset.scene === 'custom' && $('app-avatar').src === $('favicon').href")
    click("#avatar-enabled")
    wait_for("!CURRENT_CONFIG.ui.avatar_enabled && $('app-avatar').getAttribute('src') === '/icon.png'")
    b.open(f"http://127.0.0.1:{port}/", settle=1.1)
    wait_for("!!artwork.avatar && !!artwork.cover")
    assert js("document.documentElement.dataset.palette === 'classic' && document.documentElement.dataset.scene === 'custom'")
    click("#tab-settings")
    click("#avatar-enabled")
    wait_for("CURRENT_CONFIG.ui.avatar_enabled && $('app-avatar').src === $('favicon').href")
    click('[data-scene-opt="auto"]')
    wait_for("document.documentElement.dataset.scene === 'nitsa'")
    click('[data-palette="dusk"]')
    wait_for("document.documentElement.dataset.palette === 'dusk'")
    click('#scene-background')
    wait_for("!document.documentElement.classList.contains('scene-background')")
    click('#scene-background')
    wait_for("document.documentElement.classList.contains('scene-background')")
    for scene in ("nitsa", "yiluoyi", "mintcat", "custom"):
        click(f'[data-scene-opt="{scene}"]')
        wait_for(f"document.documentElement.dataset.scene === '{scene}'")
        click("#tab-chat")
        wait_for("!!document.querySelector('.feature-body')")
        for width, height in SIZES:
            b.set_viewport(width, height)
            assert js("""(() => {
              const box = document.querySelector('.feature-body');
              const art = getComputedStyle(box,'::before').backgroundImage;
              const logo = $('app-avatar');
              const panel = $('panel-chat');
              return art.includes('""" + ('/artwork/cover' if scene == 'custom' else '/artwork/' + scene) + """')
                && !art.includes('avatar') && logo.naturalWidth && logo.src === $('favicon').href
                && panel.scrollWidth <= panel.clientWidth && box.getBoundingClientRect().right <= innerWidth;
            })()"""), ("封面、头像或排版异常", scene, width, height)
        b.set_viewport(1280, 840)
        click("#tab-settings")
    click('#scene-background')
    wait_for("!document.documentElement.classList.contains('scene-background')")
    click('#scene-background')
    wait_for("document.documentElement.classList.contains('scene-background')")
    js("window.confirm=()=>false")
    click("#avatar-delete")
    assert js("!!artwork.avatar")
    js("window.confirm=()=>true")
    for slot in ("avatar", "cover"):
        click("#" + slot + "-delete")
        wait_for(f"!artwork.{slot} && $('{slot}-delete').hidden")
    assert js("api('/api/ui/artwork').then(slots => !slots.cover && !slots.avatar)")
    assert not js("window._errors"), js("window._errors")
    report["artwork_layouts"] = len(SIZES) * 4
    # 角色图不入库。用临时图片检验只读槽位、选择保存与损坏回退。
    folder = temp / "data" / "artwork"
    folder.mkdir(parents=True, exist_ok=True)
    web = Path(__file__).resolve().parents[1] / "app" / "web"
    roles = ("nitsa", "yiluoyi", "blackbird", "nanally", "akane", "jiuyuan", "sakiri", "mintcat")
    for i, key in enumerate(roles):
        source = "icon" if key == "mintcat" else ("nitsa", "yiluoyi", "blackbird")[i % 3]
        shutil.copyfile(web / (source + ".png"), folder / (key + ".png"))
    b.open(f"http://127.0.0.1:{port}/", settle=1.1)
    wait_for(f"!!PLAYER && !!CURRENT_CONFIG && portraits.length === {len(roles)}")
    assert js("document.documentElement.dataset.scene === 'nitsa' && !$('portrait-credit').hidden")
    js("applyTheme('light', false)")
    assert js("document.documentElement.dataset.scene === 'yiluoyi'")
    click('[data-focus="265609-1"]')
    assert js("document.documentElement.dataset.scene === 'akane'")
    click('#choose-scene')
    assert js("$('cover-picker').open && $('cover-picker').contains($('scene-options'))")
    assert js("document.activeElement.dataset.sceneOpt === 'auto'")
    b.call('Input.dispatchKeyEvent', dict(type='keyDown', key='Escape', code='Escape', windowsVirtualKeyCode=27))
    b.call('Input.dispatchKeyEvent', dict(type='keyUp', key='Escape', code='Escape', windowsVirtualKeyCode=27))
    wait_for("!$('cover-picker').open && $('appearance').contains($('scene-options'))")
    assert js("document.documentElement.dataset.scene === 'akane'")
    click('#choose-scene')
    click('#cover-picker [data-scene-opt=mintcat] img')
    wait_for("!$('cover-picker').open && CURRENT_CONFIG.ui.scene === 'mintcat'")
    click('[data-focus="265658-0"]')
    js("applyTheme('dark', false)")
    assert js("document.documentElement.dataset.scene === 'mintcat' && $('portrait-credit').textContent.includes('薄荷猫')")
    click('#choose-scene')
    click('#cover-picker [data-scene-opt=auto]')
    wait_for("CURRENT_CONFIG.ui.scene === 'auto' && document.documentElement.dataset.scene === 'blackbird'")
    for key in roles:
        click("#tab-settings")
        click("#appearance-jump")
        wait_for(f"!!$('portrait-{key}').naturalWidth")
        assert js("!document.querySelector('[data-scene-opt=harbour]') && !$('auto-portraits').hidden")
        click(f'[data-scene-opt="{key}"]')
        wait_for(f"CURRENT_CONFIG.ui.scene === '{key}'")
        click("#tab-chat")
        for width, height in SIZES:
            b.set_viewport(width, height)
            assert js("""(() => {
                const box = document.querySelector('.feature-body');
                const img = getComputedStyle(box,'::before').backgroundImage;
                const panel = $('panel-chat');
                return img.includes('/artwork/""" + key + """') && $('portrait-credit').textContent
                  && panel.scrollWidth <= panel.clientWidth && $('app-avatar').getAttribute('src') === '/icon.png';
            })()"""), ("角色封面异常", key, width, height)
        b.set_viewport(1280, 840)
    b.open(f"http://127.0.0.1:{port}/", settle=1.1)
    wait_for("!!PLAYER && CURRENT_CONFIG?.ui?.scene === 'mintcat' && document.documentElement.dataset.scene === 'mintcat'")
    (folder / "mintcat.png").write_bytes(b"bad image")
    b.open(f"http://127.0.0.1:{port}/", settle=1.1)
    wait_for(f"!!PLAYER && portraits.length === {len(roles) - 1} && document.documentElement.dataset.scene === 'nitsa'")
    assert js("$('portrait-credit').textContent.includes('妮夏') && !window._errors.length")
    report["portrait_layouts"] = len(roles) * len(SIZES)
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
