// 离线运行真实前端事件与请求逻辑。DOM 替身只提供这些流程使用的控件。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const web = path.join(__dirname, '../app/web');
const template = readFileSync(path.join(web, 'index.html'), 'utf8');
const source = Array.from(template.matchAll(/<script src="\/([a-z-]+\.js)"><\/script>/g),
  match => readFileSync(path.join(web, match[1]), 'utf8')).join('\n');

function mockDocument() {
  const controls = new Map();
  const doc = { addEventListener() {}, querySelectorAll: () => [], contains: () => true };
  function element(id) {
    if (!controls.has(id)) {
      const flags = new Set();
      controls.set(id, {
        value: '', innerHTML: '', checked: false, listeners: {},
        classList: {
          add: name => flags.add(name),
          remove: name => flags.delete(name),
          contains: name => flags.has(name),
          toggle: (name, show) => show ? flags.add(name) : flags.delete(name)
        },
        focus() { doc.activeElement = this; },
        addEventListener(name, fn) { this.listeners[name] = fn; },
        replaceChildren() { this.innerHTML = ''; },
        insertAdjacentHTML(_, html) { this.innerHTML += html; },
        setAttribute(name, value) { this[name] = value; },
        getAttribute(name) { return this[name] || null; },
        toggleAttribute(name, state) { this[name] = state; },
        removeAttribute(name) { delete this[name]; }
      });
    }
    return controls.get(id);
  }
  doc.getElementById = element;
  doc.documentElement = Object.assign(element('html'), {
    dataset: {}, style: {setProperty(name, value) { this[name] = value; }}
  });
  return doc;
}

function page(services = {}) {
  const doc = mockDocument();
  const context = vm.createContext({
    document: doc, window: { addEventListener() {} }, URL, URLSearchParams, services,
    AbortController, DOMException, TextDecoder, setTimeout, clearTimeout
  });
  vm.runInContext(source, context);
  return { element: doc.getElementById, run: js => vm.runInContext(js, context) };
}

// 真实主页脚本，分别控制解码和绘制时机，避免用计时器猜测图片何时加载完。
function homePage(theme = 'dark', canDecode = true) {
  const document = mockDocument();
  const element = document.getElementById;
  const layers = [element('hero-art-a'), element('hero-art-b')];
  layers[0].src = './app/web/nitsa.png';
  layers[0].alt = element('hero-credit').textContent = '同人封面 · 妮夏';
  layers[0].classList.add('is-active');
  layers[1].setAttribute('aria-hidden', 'true');
  document.documentElement.dataset = { theme, scene: 'nitsa' };
  const buttons = ['nitsa', 'yiluoyi', 'blackbird'].map(cover =>
    Object.assign(element(cover), { dataset: { cover } }));
  document.querySelectorAll = selector => selector === '#hero-covers [data-cover]' ? buttons : [];
  document.querySelector = selector => selector === '.view-list' ? { ...element('views'), querySelectorAll: () => [] } : null;
  const pending = new Map();
  const frames = [];
  const Image = canDecode ? class {
    decode() {
      return new Promise((resolve, reject) => pending.set(this.src, { resolve, reject }));
    }
  } : class {
    set src(url) { pending.set(url, { resolve: this.onload, reject: this.onerror }); }
  };
  vm.runInNewContext(readFileSync(path.join(__dirname, '../site/home.js'), 'utf8'), {
    document, Image, HTMLDetailsElement: class {}, requestAnimationFrame: fn => frames.push(fn),
    window: { location: { hash: '' }, addEventListener() {} }
  });
  return {
    click: key => element(key).listeners.click(),
    async load(key, ok = true) {
      const src = './app/web/' + key + '.png';
      const job = pending.get(src);
      assert.ok(job, '应有待加载的图片 ' + key);
      pending.delete(src);
      if (ok) job.resolve();
      else job.reject(new Error('decode failed'));
      await new Promise(resolve => setImmediate(resolve));
    },
    paint() { frames.splice(0).forEach(fn => fn()); },
    expectCover(key, label) {
      const active = layers.filter(layer => layer.classList.contains('is-active'));
      assert.equal(active.length, 1);
      assert.equal(active[0].src, './app/web/' + key + '.png');
      assert.equal(active[0].alt, '同人封面 · ' + label);
      for (const layer of layers) assert.equal(layer.getAttribute('aria-hidden'), layer === active[0] ? null : 'true');
      assert.equal(element('hero-credit').textContent, active[0].alt);
      assert.equal(document.documentElement.dataset.scene, key);
      for (const btn of buttons) assert.equal(btn.getAttribute('aria-pressed'), String(btn.dataset.cover === key));
    }
  };
}

test('主页封面 A → B → A 在解码期间或两帧之间均取消 B', async () => {
  for (const decoded of [false, true]) {
    const home = homePage();
    home.click('nitsa');
    home.click('yiluoyi');
    if (decoded) {
      await home.load('yiluoyi');
      home.paint();
    }
    home.click('nitsa');
    if (!decoded) await home.load('yiluoyi');
    home.paint();
    home.paint();
    home.expectCover('nitsa', '妮夏');
  }
});

test('主页封面解码失败保留原图，可重试，绘制前后选中状态跟随可见图层', async () => {
  for (const canDecode of [true, false]) {
    const home = homePage('dark', canDecode);
    home.click('yiluoyi');
    home.expectCover('nitsa', '妮夏');
    await home.load('yiluoyi', false);
    home.paint();
    home.paint();
    home.expectCover('nitsa', '妮夏');
    home.click('yiluoyi');
    await home.load('yiluoyi');
    home.paint();
    home.expectCover('nitsa', '妮夏');
    home.paint();
    home.expectCover('yiluoyi', '伊洛伊');
  }
});

test('主页浅色首图加载失败或过期时不会覆盖当前选择', async () => {
  const home = homePage('light');
  await home.load('yiluoyi', false);
  home.expectCover('nitsa', '妮夏');
  home.click('yiluoyi');
  home.click('blackbird');
  await home.load('blackbird');
  home.paint();
  home.paint();
  await home.load('yiluoyi', false);
  home.expectCover('blackbird', '黑羽');
});

test('手动导入的跳过提示在合并前和去重后都可见，不误报联网失败', () => {
  const state = { mode: 'pack', label: '本地增量', token: 'ready',
    import_notice: { message: '手动导入只接收文档和事实。已跳过排期 15 项。<test>' } };
  const { run } = page({ state });
  for (const token of ['ready', '']) {
    state.token = token;
    const html = run('renderProposal(services.state)');
    assert.match(html, /已跳过排期 15 项。&lt;test&gt;/);
    assert.doesNotMatch(html, /部分来源未能读取/);
    assert.equal(html.includes('确认合并'), !!token);
  }
  delete state.import_notice;
  assert.doesNotMatch(run('renderProposal(services.state)'), /已跳过/);
});

test('输入法确认候选词、普通回车、Shift+Enter', () => {
  let sent = 0;
  const { run, element } = page({ send() { sent++; } });
  run('sendQuestion = services.send; bindEvents()');
  const keyDown = element('question').listeners.keydown;
  for (const [isComposing, keyCode, shiftKey, expectSend] of [
    [true, 13, false, false], [false, 229, false, false],
    [false, 13, false, true], [false, 13, true, false]
  ]) {
    let prevented = false;
    const before = sent;
    keyDown({ key: 'Enter', isComposing, keyCode, shiftKey, preventDefault() { prevented = true; } });
    assert.equal(sent - before, Number(expectSend));
    assert.equal(prevented, expectSend);
  }
});

test('点推荐问题时保留未发送的草稿，输入框空白时才发送推荐内容', () => {
  const sent = [], notices = [];
  const { run, element } = page({ sent, notices });
  run(`
    toast = msg => services.notices.push(msg);
    autoGrowQuestion = () => {};
    sendQuestion = () => services.sent.push($('question').value);
    bindEvents();
  `);
  const question = element('question');
  const chip = { dataset: { ask: '薄荷的生日是哪天？' } };
  const click = () => element('starter-asks').listeners.click({ target: { closest: () => chip } });
  question.value = '  写到一半的草稿  ';
  click();
  assert.equal(question.value, '  写到一半的草稿  ');
  assert.equal(run("document.activeElement === $('question')"), true);
  assert.match(notices[0], /未发送/);
  assert.deepEqual(sent, []);
  question.value = '   ';
  click();
  assert.deepEqual(sent, [chip.dataset.ask]);
  question.value = '';
  run('CHAT_ABORT = {}');
  click();
  assert.equal(question.value, '');
  assert.equal(sent.length, 1);
});

function settingsPage() {
  const config = {
    llm: { preset: 'saved', provider: 'openai', base_url: 'https://saved.invalid/v1', model: 'saved-model',
      temperature: 0.3, max_tokens: 3000, timeout: 120, key: { set: true, preview: '****1234' } },
    search: { provider: 'bocha', max_results: 6, free_fallback: true },
    auto_update: { enabled: false, interval_hours: 24, blocked_domains: [] }, ui: { theme: 'dark' }
  };
  const calls = [];
  const services = { config, async request(url, options) {
    calls.push({ url, body: options && JSON.parse(JSON.stringify(options.body)) });
    const reply = JSON.parse(JSON.stringify(config));
    if (url !== '/api/config') return { ok: true };
    return options ? { config: reply } : reply;
  } };
  const { run, element } = page(services);
  run(`
    api = (...args) => services.request(...args);
    toast = loadState = applyTheme = applyWallpaper = () => {};
    PROVIDER_MAP = {
      saved: {id:'saved', protocol:'openai', base_url:'https://saved.invalid/v1'},
      other: {id:'other', protocol:'anthropic', base_url:'https://other.invalid/v1'}
    };
    bindEvents();
    fillConfig(JSON.parse(JSON.stringify(services.config)));
  `);
  return { run, element, services, config, calls };
}

test('服务商、地址、凭据变化使旧列表及迟到请求失效，保留新请求的按钮状态', async () => {
  for (const wizard of [false, true]) {
    const { element, run, services } = settingsPage();
    const form = wizard ? 'wizard' : 'llm';
    const button = element(wizard ? 'wizard-fetch' : 'llm-models');
    const models = wizard ? 'WIZARD_MODEL_OPTIONS' : 'MODEL_OPTIONS';
    const provider = element(wizard ? 'wizard-provider' : 'llm-preset');
    provider.value = 'saved';
    if (wizard) provider.listeners.change();
    services.request = async () => ({ ok: true, models: ['A'] });
    await button.listeners.click();
    assert.equal(run(models + '.join()'), 'A');
    element(form + '-base').value = 'https://new.invalid/v1';
    element(form + '-base').listeners.input();
    assert.equal(run(models + '.length'), 0);
    assert.equal(element(form + '-model-note').textContent, '');
    const replies = [];
    services.request = () => new Promise(resolve => replies.push(resolve));
    const old = button.listeners.click();
    provider.value = 'other';
    provider.listeners.change();
    assert.equal(button.disabled, false);
    const fresh = button.listeners.click();
    replies[0]({ ok: true, models: ['stale'] });
    await old;
    assert.equal(run(models + '.length'), 0);
    assert.equal(button.disabled, true);
    replies[1]({ ok: true, models: ['B'] });
    await fresh;
    assert.equal(run(models + '.join()'), 'B');
    const lateFailure = button.listeners.click();
    element(form + '-key').listeners.input();
    replies[2]({ ok: false, error: 'stale' });
    await lateFailure;
    assert.equal(run(models + '.length'), 0);
    assert.equal(element(form + '-model-note').textContent, '');
    assert.equal(button.disabled, false);
  }
});

test('修改向导模型名时清除测试结果，旧请求结束后不会冒充当前模型', async () => {
  const { element, services } = settingsPage();
  element('wizard-provider').value = 'saved';
  element('wizard-provider').listeners.change();
  let finish;
  services.request = () => new Promise(resolve => { finish = resolve; });
  const old = element('wizard-test').listeners.click();
  element('wizard-model').value = 'different-model';
  element('wizard-model').listeners.input();
  finish({ ok: true, model: 'old-model' });
  await old;
  assert.equal(element('wizard-result').textContent, '');
});

function chatPage() {
  const requests = [];
  const services = { body: {}, async respond(url, options) {
    if (url !== '/api/chat/stream') return { ok: true, async text() { return '{}'; } };
    requests.push(JSON.parse(options.body));
    const events = services.events.slice();
    return { ok: true, body: { getReader: () => ({ async read() {
      if (!events.length) return { done: true };
      const event = events.shift();
      if (event === 'stop') {
        element('stop-btn').listeners.click();
        throw new DOMException('stop', 'AbortError');
      }
      if (event === 'disconnect') throw new Error('connection lost');
      return { value: new TextEncoder().encode('data: ' + JSON.stringify(event) + '\n\n') };
    } }) } };
  } };
  const { run, element } = page(services);
  run(`
    fetch = services.respond;
    autoGrowQuestion = () => {};
    loadState = async () => {};
    appendBubble = () => ({dataset: {}, classList: {add() {}}, querySelector: () => services.body});
    bindEvents();
  `);
  return { requests, body: services.body, async send(question, ...events) {
    services.events = events;
    element('question').value = question;
    await element('send-btn').listeners.click();
  } };
}

test('流内超时、断流或缺少完成事件都不能把半截回答写入下一轮请求', async () => {
  for (const terminal of [[{type:'error', message:'timeout'}, {type:'end'}], ['disconnect'], [{type:'end'}]]) {
    const chat = chatPage();
    await chat.send('已完成', {type:'token', text:'正常回答'}, {type:'done'}, {type:'end'});
    await chat.send('出错', {type:'token', text:'partial-123'}, ...terminal);
    assert.doesNotMatch(chat.body.innerHTML, /partial-123/);
    await chat.send('下一题', {type:'done'});
    assert.deepEqual(chat.requests[2].history, [
      {role:'user', content:'已完成'}, {role:'assistant', content:'正常回答'}
    ]);
  }
});

test('用户主动停止时保留看得见的部分，done 后断开也只记一次', async () => {
  const chat = chatPage();
  await chat.send('一', {type:'token', text:'可见片段'}, 'stop');
  assert.match(chat.body.innerHTML, /可见片段.*已停止生成/);
  await chat.send('二', {type:'token', text:'已完成'}, {type:'done'}, 'disconnect');
  await chat.send('三', {type:'done'});
  assert.deepEqual(chat.requests[2].history.map(item => item.content), ['一','可见片段','二','已完成']);
});

test('多轮追问只随玩家问题携带服务器补全的版本范围，消息数仍有上限', async () => {
  const chat = chatPage();
  await chat.send('国服1.7前瞻', {type:'token', text:'上次提到1.5'}, {type:'done'});
  for (const q of ['卡池呢？', '新角色呢？', '活动呢？', '那维护呢？']) {
    await chat.send(q, {type:'token', text:'资料不足'}, {
      type:'done', retrieval:{facts:0, chunks:0, version_context:'国服1.7版本 ' + q}
    });
  }
  await chat.send('薄荷的生日', {type:'token', text:'角色答案'}, {type:'done'});
  const h = chat.requests[5].history;
  assert.equal(h.length, 6);
  assert.deepEqual(h[0], {role:'user', content:'新角色呢？', version_context:'国服1.7版本 新角色呢？'});
  assert.equal(h[1].version_context, undefined);
  await chat.send('下一题', {type:'done'});
  assert.deepEqual(chat.requests[6].history.at(-2), {role:'user', content:'薄荷的生日'});
});


test('切换主题、局部保存和重进设置后，测试连接使用整份草稿，保存仅清空本组已提交的 Key', async () => {
  const { run, element, config, calls } = settingsPage();
  element('llm-preset').value = 'other';
  element('llm-preset').listeners.change();
  element('llm-key').value = 'draft-for-other';
  element('llm-model').value = 'draft-model';
  element('search-provider').value = 'tavily';
  element('search-tavily').value = 'draft-for-search';
  element('auto-interval').value = '18';
  await run("saveConfig({ui:{theme:'light'}})");
  await run("saveConfig({auto_update:{blocked_domains:[]}})");
  assert.equal(element('auto-interval').value, '18');
  await run('loadConfig()');
  await element('llm-test').listeners.click();
  const llmCall = calls.at(-1);
  assert.equal(llmCall.url, '/api/config/test-llm');
  assert.deepEqual(llmCall.body, {
    preset: 'other', provider: 'anthropic', base_url: 'https://other.invalid/v1', model: 'draft-model',
    api_key: 'draft-for-other', temperature: 0.3, max_tokens: 3000, timeout: 120
  });
  const { api_key, ...publicFields } = llmCall.body;
  config.llm = { ...publicFields, key: { set: true, preview: '****5678' } };
  assert.equal(await element('llm-save').listeners.click(), true);
  assert.deepEqual(calls.at(-1).body, { llm: llmCall.body });
  assert.equal(element('llm-key').value, '');
  assert.match(element('llm-key-state').textContent, /5678/);
  await element('search-test').listeners.click();
  assert.equal(calls.at(-1).body.provider, 'tavily');
  assert.equal(calls.at(-1).body.tavily_key, 'draft-for-search');
  config.search.provider = 'tavily';
  await element('search-save').listeners.click();
  assert.equal(element('search-tavily').value, '');
  config.llm.model = 'reset-model';
  await run('loadConfig()');
  assert.equal(element('llm-model').value, 'reset-model');
});

test('保存失败或旧请求返回时保留新草稿，换地址或服务商时清除原地址的临时密钥', async () => {
  const { run, element, services, config } = settingsPage();
  const key = element('llm-key');
  key.value = 'first-draft';
  services.request = async () => { throw new Error('save failed'); };
  assert.equal(await element('llm-save').listeners.click(), false);
  assert.equal(key.value, 'first-draft');
  let finish;
  services.request = () => new Promise(resolve => { finish = resolve; });
  const saving = element('llm-save').listeners.click();
  key.value = 'next-draft';
  finish({ config });
  assert.equal(await saving, true);
  assert.equal(key.value, 'next-draft');
  element('llm-base').value = 'https://new.invalid/v1';
  element('llm-base').listeners.input();
  assert.equal(key.value, '');
  key.value = 'new-host-only';
  element('llm-preset').value = 'other';
  element('llm-preset').listeners.change();
  assert.equal(key.value, '');
  assert.equal(element('llm-model').value, '');
  assert.equal(element('llm-base').value, 'https://other.invalid/v1');
  assert.equal(run('llmPayload().api_key'), undefined);
});

test('向导局部保存不冒充设置页提交，完整保存后迟到的旧读取不能回滚设置', async () => {
  const { run, element, services, config } = settingsPage();
  const old = JSON.parse(JSON.stringify(config));
  element('llm-model').value = 'pending-model';
  element('llm-key').value = 'pending-key';
  config.llm.model = 'wizard-model';
  await run("saveConfig({llm:{model:'wizard-model'}, ui:{wizard_done:true}})");
  assert.equal(run('CURRENT_CONFIG.llm.model'), 'wizard-model');
  assert.equal(element('llm-model').value, 'pending-model');
  assert.equal(element('llm-key').value, 'pending-key');
  let finishRead;
  const request = services.request;
  services.request = (url, options) => options ? request(url, options)
    : new Promise(resolve => { finishRead = resolve; });
  const loading = run('loadConfig()');
  config.llm.model = 'pending-model';
  element('search-bocha').value = 'search-key';
  await run('saveConfig({llm:llmPayload(), search:searchPayload(), ...miscPayload()})');
  finishRead(old);
  await loading;
  assert.equal(run('CURRENT_CONFIG.llm.model'), 'pending-model');
  assert.equal(element('llm-model').value, 'pending-model');
  assert.equal(element('llm-key').value, '');
  assert.equal(element('search-bocha').value, '');
});

test('向导沿用自定义配置，只写改动的字段，保存失败后可原地重试', async () => {
  let payload, closed = false, success = false;
  const { run, element } = page({
    async save(value) { payload = JSON.parse(JSON.stringify(value)); return success; },
    close() { closed = true; }
  });
  run(`
    CURRENT_CONFIG = { llm: { preset: 'custom', provider: 'openai', model: 'old',
      base_url: 'http://127.0.0.1:9000/v1', temperature: 0.7, max_tokens: 6000, timeout: 240,
      key: { set: true, preview: '****' } } };
    PROVIDER_MAP = {custom: {id:'custom', protocol:'openai', base_url:''}};
    $('wizard-provider').value = 'custom'; wizardSyncProvider();
    saveConfig = services.save; wizardClose = services.close; WIZARD_STEP = 4;
  `);
  assert.equal(element('wizard-base').value, 'http://127.0.0.1:9000/v1');
  assert.equal(element('wizard-model').value, 'old');
  assert.match(element('wizard-key').placeholder, /\*\*\*\*/);
  element('wizard-model').value = 'new';
  await run('wizardNext()');
  assert.deepEqual(payload, { llm: { model: 'new' }, ui: { wizard_done: true } });
  assert.equal(closed, false);
  assert.equal(run('WIZARD_STEP'), 4);
  element('wizard-key').value = 'fixture-key';
  success = true;
  await run('wizardNext()');
  assert.deepEqual(payload.llm, {
    preset: 'custom', provider: 'openai', base_url: 'http://127.0.0.1:9000/v1',
    model: 'new', api_key: 'fixture-key'
  });
  assert.equal(closed, true);
});

test('离线入口一次关闭联网补查和后台更新，保存成功才退出', async () => {
  let payload, closed = false;
  const { run, element } = page();
  run('saveConfig = async value => services.save(value); wizardClose = () => services.close();');
  const services = run('services');
  services.save = async value => { payload = JSON.parse(JSON.stringify(value)); return false; };
  services.close = () => { closed = true; };
  element('allow-web').checked = true;
  await run('wizardUseOffline()');
  assert.equal(closed, false);
  assert.deepEqual(payload, {answer: {auto_web: false}, auto_update: {enabled: false, official_watch: false, official_sync: false}, ui: {wizard_done: true}});
  services.save = async () => true;
  await run('wizardUseOffline()');
  assert.equal(closed, true);
  assert.equal(element('allow-web').checked, false);
});

test('筛选时重置页码，加载至最后一页收起按钮', async () => {
  const requests = [];
  const { run, element } = page({
    async request(path) {
      const url = new URL(path, 'http://localhost');
      const offset = Number(url.searchParams.get('offset'));
      const total = url.searchParams.get('keyword') ? 1 : 103;
      requests.push(offset);
      return { total, items: Array.from({length:Math.min(100,total-offset)}, (_,i)=>({id:offset+i+1})) };
    }
  });
  run("api = services.request; renderFact = row => '<p>' + row.id + '</p>'");
  await run('loadFacts()');
  assert.equal(element('fact-count').textContent, '已显示 100 / 103 条');
  await run('loadFacts(true)');
  assert.equal(element('fact-count').textContent, '已显示 103 / 103 条');
  assert.equal(element('fact-more').classList.contains('hidden'), true);
  element('fact-search').value = '薄荷';
  await run('loadFacts(true)');
  assert.equal(element('fact-count').textContent, '已显示 1 / 1 条');
  assert.equal(element('fact-list').innerHTML, '<p>1</p>');
  assert.deepEqual(requests,[0,100,0]);
});

test('已有可用模型或已完成首启设置时不会弹出离线选择', () => {
  let opens = 0;
  const { run, element } = page({ open() { opens++; } });
  element('wizard-provider').options = [{}];
  run("wizardOpen = services.open; APP_STATE = {llm_ready:true}; CURRENT_CONFIG = {ui:{wizard_done:false}}; maybeShowWizard()");
  assert.equal(opens, 0);
  run('APP_STATE.llm_ready = false; CURRENT_CONFIG.ui.wizard_done = true; maybeShowWizard()');
  assert.equal(opens, 0);
  run('CURRENT_CONFIG.ui.wizard_done = false; maybeShowWizard()');
  assert.equal(opens, 1);
});

test('连续分页期间数据集变化时回到当前筛选的第一页', async () => {
  const offsets = [];
  let total = 103;
  const { run, element } = page({
    async request(path) {
      const offset = Number(new URL(path, 'http://localhost').searchParams.get('offset'));
      offsets.push(offset);
      return {total, items: Array.from({length: Math.min(100, total - offset)}, (_, i) => ({id: offset + i + 1}))};
    }
  });
  run("api = services.request; renderDocument = row => '<p>' + row.id + '</p>'");
  await run('loadDocuments()');
  total = 102;
  await run('loadDocuments(true)');
  assert.deepEqual(offsets, [0, 100, 0]);
  assert.equal(element('doc-count').textContent, '已显示 100 / 102 条');
  assert.equal(element('doc-more').disabled, false);
  await run('loadDocuments(true)');
  assert.equal(element('doc-count').textContent, '已显示 102 / 102 条');
});

test('时间线首卡只使用当前公告和北京时间，截止后不再停留在进行中', () => {
  const { run, element } = page();
  run("PLAYER={watch:[],events:[],now:'2027-01-10T02:00+08:00'}; renderLaunch()");
  assert.doesNotMatch(element('today').innerHTML, /妮夏|2027/);
  const e = {key:'n1',kind:'卡池',title:'样本',start:'2026-12-17',end:'2027-01-07 05:59',
    state:'已截止',published:'2026-12-16',subjects:['妮夏'],url:'https://news.example/one',text:'第一条资料',
    version:'1.6',feature:{order:1,question:'何时截止？',label:'样本',hint:'时段',note:'国服'}};
  run('PLAYER.events = [' + JSON.stringify(e) + ']; renderLaunch()');
  const html = element('today').innerHTML;
  assert.match(html,/已截止/);
  assert.ok(html.indexOf('01.07') < html.indexOf('01.10'));
  assert.match(html, /2027 年 1 月 7 日/);
  assert.doesNotMatch(html, /公告时段内/);
});

test('同站同版本的初始面板可算差值，不同版本、分歧或只有一方有记录时不算', () => {
  const { run } = page();
  const a = {value:'1320',url:'https://reader.example/list/1',status:'active',method:'html_fields',version:'',date:''};
  const b = {...a, value:'1280',url:'https://reader.example/list/2'};
  const display = pair => run('fieldDisplay(' + JSON.stringify(pair) + ',0,"初始生命")');
  assert.match(display([[a],[b]]), />\+40</);
  for (const row of [{...b,version:'1.6'}, {...b,status:'conflict'}, {...b,value:'12%'}, {...b,date:'2026-12-17'},
    {...b,url:'https://second.example/list/2'}]) {
    assert.doesNotMatch(display([[a],[row]]), /stat-bar|higher/);
  }
  assert.match(display([[],[b]]), /暂无同口径数据/);
  assert.doesNotMatch(display([[a,a],[b]]), /stat-bar|higher/);
});

test('角色与弧盘保留特殊符号，转义本机文本并拒绝不安全的来源协议', () => {
  const { run, element } = page();
  const entry = {value:'<img src=x> & "测"',url:'javascript:1',links:['file:///fake'],version:'1.6',title:'<a>',basis:'<script>'};
  const data = {arcs:{'e8=Q#':{'1阶效果':[entry]},'<script>':{'2阶效果':[entry]}},watch:[]};
  run('comparisonGroup="arcs"; PLAYER='+JSON.stringify(data)+';renderCompare()');
  const html = element('compare-sheet').innerHTML;
  assert.match(html,/e8=Q#/);
  assert.match(html,/&lt;script&gt;/);
  const lower = html.toLowerCase();
  for (const bad of ['<script', '<img', 'href="javascript:', 'href="file:']) {
    assert.equal(lower.includes(bad), false);
  }
  assert.match(html, /暂无同口径数据/);
});

test('一个网址只显示一份出处，保留引用编号、警告与补充来源', () => {
  const {run} = page();
  const one = {title:'同一篇',index:1,url:'https://example.org/first',source_type:'official',summary_origin:'ai',
    supporting_urls:['https://independent.example/second']};
  const list = [one,{...one,index:2}];
  const html = run('renderSources('+JSON.stringify(list)+',false,["检查截止日期"])');
  assert.equal((html.match(/class="cite-card"/g)||[]).length,1);
  assert.equal((html.match(/同一篇/g)||[]).length,1);
  assert.match(html,/\[1\] \[2\]/);
  assert.match(html,/检查截止日期/);
  assert.match(html,/独立依据|交叉依据/);
  assert.match(html,/AI 摘要/);
});

test('只有检索原文和首条链接都匹配时才把时间线的截止日期放大显示', () => {
  const {run} = page();
  const event = {title:'公告',kind:'卡池',subjects:['示例'],text:'原文截止日',url:'https://a.example/info',
    end:'2027-01-07 05:59',state:'公告时段内'};
  run('PLAYER={events:[' + JSON.stringify(event) + ']}');
  const answer = (a, url, q = '示例什么时候结束？') => run('presentAnswer('+JSON.stringify(a)
    + ',{degraded:true},[{index:1,url:'+JSON.stringify(url)+'}],'+JSON.stringify(q)+')');
  const text = '注意原计划已变更\n\n**[1] 公告**\n原文截止日\n\n**[2] 补充**\n内容';
  assert.match(answer(text,event.url), /answer-period/);
  assert.match(answer(text,event.url), /注意原计划已变更/);
  assert.match(answer(text,event.url), /其余 1 条摘录/);
  assert.doesNotMatch(answer(text,event.url,'示例和别人的对比'),/其余 1 条摘录/);
  assert.doesNotMatch(answer(text,'https://b.example/info'),/answer-period/);
  assert.doesNotMatch(answer(text.replace('原文截止日','旧公告'),event.url),/answer-period/);
});

test('预演为空时没有提交按钮，未确认的恢复预览永远有取消入口', () => {
  const {run} = page();
  const basic = {after:{facts:123,documents:12,chunks:20},before:{facts:122,documents:12,chunks:19},
    network:false,summary:{added:1},items:[{title:'<img>',url:'data:text/html,x',action:'added'}]};
  const paint = x => run('renderProposal('+JSON.stringify({...basic,...x})+')');
  assert.doesNotMatch(paint({}), /data-proposal/);
  const restored = paint({mode:'restore',token:'pending'});
  assert.match(restored, /确认恢复/);
  assert.match(restored, /取消预览/);
  assert.match(restored, /保留当前收藏/);
  assert.match(restored, /&lt;img&gt;/);
  assert.doesNotMatch(restored, /<img|href="data:/);
});

test('网络状态、快照、复核和变更列表展示外部文字时只按文本处理', () => {
  const {run} = page();
  const evil = '<svg onload=x>';
  const x = {id:123,title:evil,url:'javascript:0',reason:evil,answer:evil,stats:{facts:1},name:evil,
    sha256:evil,created:'2026-12-21',action:'held',state:'ok'};
  for (const fn of ['renderHealth','renderBackups','renderReview']) {
    const html=run(fn+'(['+JSON.stringify(x)+'])');
    assert.doesNotMatch(html, /<svg onload|href="javascript:/);
    assert.match(html, /&lt;svg onload=x&gt;/);
  }
});

test('即将截止按真实日期排序，不展示已修订、已过期或缺时间的条目', () => {
  const { run } = page();
  const events = [
    {state:'公告时段内',end:'2027-01-07 05:59'},
    {state:'未到开始日',end:'2026-12-23 04:59'},
    {state:'已修订',end:'2026-12-17 11:00'},
    {state:'已截止',end:'2026-12-17 05:59'},
    {state:'公告时段内',end:''},
  ];
  const actual = run('closingSoon(' + JSON.stringify(events) + ').map(r=>r.index).join(",")');
  assert.equal(actual, '1,0');
});

test('历史详情截断仍区分篇数、条目数并标注范围', () => {
  const { run } = page();
  const data = {items:[{kind:'document', title:'示例', action:'added'}],
    summary:{added:312},total:312,documents:{added:42}};
  const html = run('renderDifference(' + JSON.stringify(data) + ')');
  assert.match(html, /42 篇资料、270 条事实/);
  assert.match(html, /前 1 条，共 312 条/);
});

test('内置本机地址允许留空密钥，切换外部地址恢复预检', async () => {
  const { run, element, calls } = settingsPage();
  run("CURRENT_CONFIG.llm.key={set:false}; PROVIDER_MAP.ollama={id:'ollama',protocol:'openai',local_default:true,base_url:'http://127.0.0.1:11434/v1'}");
  element('llm-preset').value='ollama';
  run('applyPreset(false)');
  element('llm-model').value='sample';
  assert.equal(run('llmPayload().local_no_key'), true);
  await run('pullModels()');
  assert.equal(calls.at(-1).url,'/api/config/models');
  assert.equal(calls.at(-1).body.local_no_key,true);
  assert.ok(!('api_key' in calls.at(-1).body));
  element('llm-base').value='https://custom.invalid/v1';
  assert.ok(!run('llmPayload().local_no_key'));
  const before=calls.length;
  await run('pullModels()');
  assert.equal(calls.length,before);
});

test('连通性检查会等待当前请求，不重复提交。旧设置与异常响应可见且安全转义', async () => {
  let calls = 0;
  let finish;
  const { run, element } = page({
    api() {
      calls++;
      return new Promise(resolve => { finish = resolve; });
    }
  });
  run("toast = () => {}; api = services.api; bindTestButton('probe','/test',()=>({model:$('model').value}),'连接成功','连接失败')");
  const check = element('probe');
  const first = check.listeners.click();
  assert.equal(check.disabled, true);
  await check.listeners.click();
  assert.equal(calls, 1);
  element('model').value = '其他模型';
  finish({ ok: true, model: '<script>', latency_ms: 400, sample: '<img>' });
  await first;
  assert.equal(check.disabled, false);
  const html = element('probe-result').innerHTML;
  assert.match(html, /400 毫秒/);
  assert.match(html, /修改前/);
  const lower = html.toLowerCase();
  assert.equal(lower.includes('<script'), false);
  assert.equal(lower.includes('<img'), false);
  run("api = async () => { throw new Error('模拟失败'); }");
  await check.listeners.click();
  assert.equal(check.disabled, false);
  assert.match(element('probe-result').textContent, /模拟失败/);
});

test('模型生成前回到资料摘录时显示最终提示和本次的引用', () => {
  const { run } = page();
  const html = run("renderSources([{index: 1, url:'https://example.org/note', title:'样例'}], false, ['本机模型的上下文不足，已显示资料摘录。'])");
  assert.match(html, /上下文不足/);
  assert.match(html, /查看依据/);
  assert.match(html, /example.org/);
});

test('应用头像和封面独立保存，清除头像会恢复默认标签页图标', () => {
  const { run, element } = page();
  const root = element('html');
  run("paintAppearance({})");
  assert.equal(root.dataset.palette, 'dusk');
  assert.equal(element('app-avatar').src, '/icon.png');
  run("setArtwork('avatar',true); setArtwork('cover',true)");
  const avatar = element('app-avatar').src;
  assert.match(avatar, /^\/api\/ui\/artwork\/avatar\?v=\d+$/);
  assert.equal(element('favicon').href, avatar);
  assert.equal(root.dataset.scene, 'vector');
  run("paintAppearance({vivid:false,avatar_enabled:false,scene:'custom'})");
  assert.equal(root.dataset.palette, 'classic');
  assert.equal(root.dataset.scene, 'custom');
  assert.match(root.style['--custom-scene'], /\/artwork\/cover/);
  assert.doesNotMatch(root.style['--custom-scene'], /avatar/);
  assert.equal(element('favicon').href, '/icon.png');
  run("paintAppearance({vivid:false})");
  assert.equal(root.dataset.scene, 'vector');
  assert.equal(element('app-avatar').src, avatar);
  run("setArtwork('avatar',false); setArtwork('cover',false)");
  assert.equal(element('cover-preview').hidden, true);
  assert.equal(element('favicon').href, '/icon.png');
  assert.equal(element('app-avatar').src, '/icon.png');
  assert.equal(root.style['--custom-scene'], 'none');
});

test('自动选图跟随内容和明暗主题，手选图片不被切换公告覆盖', () => {
  const { run, element } = page();
  const root = element('html');
  run("paintAppearance({}); refreshScene('卡池')");
  assert.equal(root.dataset.scene, 'vector');
  root.dataset.theme = 'light';
  run('refreshScene()');
  assert.equal(root.dataset.scene, 'vector');
  run("refreshScene('延期')");
  assert.equal(root.dataset.scene, 'vector');
  run("paintAppearance({scene:'harbour',scene_background:true}); refreshScene('补偿')");
  assert.equal(root.dataset.scene, 'vector');
  assert.equal(root.classList.contains('scene-background'), true);
  run("paintAppearance({scene:'custom'})");
  assert.equal(root.dataset.scene, 'vector');
  assert.equal(root.classList.contains('scene-background'), true);
  run("paintAppearance({scene:'https://invalid.test/no.png',scene_background:false})");
  assert.equal(root.dataset.scene, 'vector');
  assert.equal(root.classList.contains('scene-background'), false);
});

test('无效图片回退默认外观，仍能清除损坏的副本', () => {
  const { run, element } = page();
  run("CURRENT_CONFIG={ui:{scene:'custom'}}; setArtwork('cover',true); setArtwork('avatar',true)");
  element('avatar-preview').onerror();
  assert.equal(element('app-avatar').src, '/icon.png');
  assert.equal(element('avatar-delete').hidden, false);
  assert.equal(element('html').dataset.scene, 'custom');
  element('cover-preview').onerror();
  assert.equal(element('html').dataset.scene, 'vector');
  assert.equal(element('cover-delete').hidden, false);
  assert.match(element('cover-status').textContent,/读取失败/);
});

test('本机角色图会跟随主题与问答，固定封面独立于头像和色板', () => {
  const {element,run} = page();
  const root = element('html');
  run("setPortraits(['jiuyuan','nanally','sakiri']); setArtwork('avatar',true); refreshScene('卡池')");
  assert.equal(root.dataset.scene, 'jiuyuan');
  assert.equal(element('portrait-credit').textContent, '同人封面 · 九原');
  assert.equal(root.style['--portrait-scene'], 'url("/api/ui/artwork/jiuyuan")');
  run("document.documentElement.dataset.theme='light'; refreshScene()");
  assert.equal(root.dataset.scene, 'nanally');
  run("refreshScene('延期', [])");
  assert.equal(root.dataset.scene, 'nanally');
  run("refreshScene('补偿')");
  assert.equal(root.dataset.scene, 'sakiri');
  run("paintAppearance({scene:'nanally', avatar_enabled:false, vivid:false}); refreshScene('延期')");
  assert.equal(root.dataset.scene, 'nanally');
  assert.equal(element('app-avatar').src, '/icon.png');
  assert.equal(element('portrait-credit').textContent, '同人封面 · 娜娜莉');
  assert.equal(root.classList.contains('portrait'), true);
  run("setArtwork('cover',true); paintAppearance({scene:'custom'})");
  assert.equal(root.dataset.scene, 'custom');
  assert.equal(element('portrait-credit').hidden, true);
  assert.equal(root.classList.contains('portrait'), false);
});

test('丢图、单图和旧设置均可回退，拒用未列出的本地或网络路径', () => {
  const {element, run} = page();
  const root = element('html');
  run("setPortraits(['nanally','../other','https://invalid.test','constructor','avatar']); paintAppearance({scene:'sakiri'})");
  assert.equal(run('portraits.join()'), 'nanally');
  assert.equal(root.dataset.scene, 'nanally');
  run("refreshScene('补偿'); paintAppearance({scene:'harbour'})");
  assert.equal(root.dataset.scene, 'nanally');
  run("setPortraits([]); paintAppearance({scene:'sakiri'})");
  assert.equal(root.dataset.scene, 'vector');
  assert.equal(element('portrait-credit').hidden, true);
  assert.equal(element('auto-portraits').hidden, true);
  run("paintAppearance({scene:'auto',vivid:false})");
  assert.equal(root.dataset.scene, 'vector');
});

test('卡池按主角匹配，不硬编码版本；明暗切换沿用当前卡池，固定选图优先', () => {
  const {element, run} = page();
  const root = element('html');
  run("setPortraits(['nitsa','yiluoyi','jiuyuan','nanally','sakiri']); refreshScene('卡池',['妮夏','伊洛伊'])");
  assert.equal(root.dataset.scene, 'nitsa');
  run("document.documentElement.dataset.theme='light'; refreshScene()");
  assert.equal(root.dataset.scene, 'yiluoyi');
  run("refreshScene('卡池',['未来角色','九原','伊洛伊'])");
  assert.equal(root.dataset.scene, 'jiuyuan');
  run("refreshScene('延期',[]); refreshScene()");
  assert.equal(root.dataset.scene, 'nanally');
  run("paintAppearance({scene:'nitsa'}); refreshScene('补偿',[])");
  assert.equal(root.dataset.scene, 'nitsa');
  run("paintAppearance({}); refreshScene('补偿',[])");
  assert.equal(root.dataset.scene, 'sakiri');
});

test('新图按问答和主题选取，薄荷猫参与自动切换，切换头像不会改变封面', () => {
  const {element, run} = page();
  const root = element('html');
  run("setPortraits(['nitsa','yiluoyi','blackbird','nanally','akane','mintcat']); refreshScene('延期',[])");
  assert.equal(root.dataset.scene, 'blackbird');
  run("document.documentElement.dataset.theme='light'; refreshScene()");
  assert.equal(root.dataset.scene, 'nanally');
  run("refreshScene('补偿')");
  assert.equal(root.dataset.scene, 'akane');
  run("refreshScene('活动', [])");
  assert.equal(root.dataset.scene, 'mintcat');
  run("refreshScene('卡池',['黑羽','明音凛'])");
  assert.equal(root.dataset.scene, 'akane');
  run("document.documentElement.dataset.theme='dark'; refreshScene()");
  assert.equal(root.dataset.scene, 'blackbird');
  run("setArtwork('avatar',true); paintAppearance({scene:'mintcat',avatar_enabled:false}); refreshScene('补偿')");
  assert.equal(root.dataset.scene, 'mintcat');
  assert.equal(element('app-avatar').src, '/icon.png');
  assert.equal(element('portrait-credit').textContent, '同人封面 · 薄荷猫');
  run("paintAppearance({scene:'auto'}); refreshScene('卡池',['薄荷猫','妮夏'])");
  assert.equal(root.dataset.scene, 'nitsa');
  run("document.documentElement.dataset.theme='light'; refreshScene('卡池',['薄荷','妮夏'])");
  assert.equal(root.dataset.scene, 'mintcat');
});

test('只有薄荷猫时也可自动切换，损坏或无图时回退到星环线稿', () => {
  const {element,run} = page();
  const root = element('html');
  run("setPortraits(['mintcat']); refreshScene('延期',[])");
  assert.equal(root.dataset.scene, 'mintcat');
  assert.equal(element('auto-portraits').hidden, false);
  run("paintAppearance({scene:'train'})");
  assert.equal(root.dataset.scene, 'mintcat');
  run("paintAppearance({scene:'mintcat'})");
  assert.equal(root.dataset.scene, 'mintcat');
  run("setPortraits([]); paintAppearance({scene:'mintcat'})");
  assert.equal(root.dataset.scene, 'vector');
});

test('只有两位主角同期结束有明确依据时才并列卡池标题', () => {
  const { run } = page();
  const example = {
    subjects:['甲乙','丙丁'], title:'甲乙与丙丁', kind:'卡池', end:'2026-12-02 00:00',
    feature:{question:'甲乙的卡池什么时候结束？', note:'甲乙与丙丁的卡池同时结束。'}
  };
  const render = () => run('featureQuestion(' + JSON.stringify(example) + ')');
  assert.equal(render(), '甲乙、丙丁卡池何时结束？');
  example.title = '甲乙';
  assert.equal(render(), example.feature.question);
  example.title = '甲乙与丙丁';
  example.feature.note = '甲乙、丙丁的卡池不同时结束。';
  assert.equal(render(), example.feature.question);
});

test('向导跟进国服公告，保留单次补查与周期主题更新为关闭', async () => {
  let submitted, closed = false;
  const {run, element} = page({
    save(data) { submitted = JSON.parse(JSON.stringify(data)); return true; },
    close() { closed = true; }
  });
  element('allow-web').checked = true;
  run("saveConfig=services.save; wizardClose=services.close;");
  await run('wizardUseLocal(true)');
  assert.deepEqual(submitted, {answer:{auto_web:false},
    auto_update:{enabled:false, official_watch:false, official_sync:true}, ui:{wizard_done:true}});
  assert.ok(closed);
  assert.equal(element('allow-web').checked, false);
});

test('公告日期和核对日期分开，未接模型仍能查资料', () => {
  const {run, element} = page();
  run("APP_STATE={llm_ready:false,notice_date:'2026-12-20',notice_freshness:{stale:true,label:'可能过期',message:'部分公告未能核对',last_success:'2026-12-22 10:00',hours:24}};renderStatusPills()");
  assert.equal(element('notice-date').textContent, '公告至 2026.12.20');
  assert.equal(element('notice-freshness').textContent, '可能过期');
  assert.ok(element('notice-freshness').classList.contains('is-stale'));
  assert.match(element('official-last').textContent, /2026-12-22 10:00/);
  assert.match(element('notice-review').textContent, /24 小时/);
  assert.equal(element('answer-mode').textContent, '本地检索');
  assert.ok(element('model-choice').hidden);
  assert.ok(element('topic-model-choice').hidden && element('source-model-choice').hidden);
  assert.ok(!element('topic-model-note').hidden && !element('source-model-note').hidden);
  assert.match(element('first-run-hint').textContent, /无需接入模型/);
  run("Object.assign(APP_STATE.notice_freshness,{stale:false,label:'已核对'}); APP_STATE.llm_ready=true; $('allow-model').checked=true;renderStatusPills()");
  assert.equal(element('notice-freshness').textContent, '已核对');
  assert.ok(!element('notice-freshness').classList.contains('is-stale'));
  assert.equal(element('answer-mode').textContent, '模型已配置');
  assert.ok(!element('model-choice').hidden);
  assert.ok(element('topic-model-note').hidden && element('source-model-note').hidden);
  run("$('allow-model').checked=false;renderStatusPills()");
  assert.equal(element('answer-mode').textContent, '本地检索');
  assert.match(element('first-run-hint').textContent, /已关闭模型/);
});

test('再次启用模型后，留在本机的问答不进入下一次请求', () => {
  const {run} = page();
  run("CHAT_HISTORY=[{role:'user',content:'先前'},{role:'user',content:'本地问题',noModel:true},{role:'assistant',content:'本地答案',noModel:true}]");
  assert.equal(run('chatContext(false).length'), 3);
  assert.equal(run('chatContext(true).length'), 0);
  run("CHAT_HISTORY.push({role:'user',content:'正常问题',version_context:'国服2.0',noModel:false})");
  assert.equal(run('chatContext(true).length'), 1);
  assert.equal(run('chatContext(true)[0].version_context'), '国服2.0');
  assert.doesNotMatch(run('JSON.stringify(chatContext(true))'), /noModel|本地/);
});

test('只有可能过期的回答放置醒目提醒，文案和出处安全转义', () => {
  const {run} = page();
  assert.equal(run("noticeMessage({stale:false})"), '');
  assert.equal(run('noticeMessage()'), '');
  const bar = run("noticeMessage({stale:true,message:'<svg>可能过期'})");
  assert.match(bar, /data-open-sync/);
  assert.match(bar, /&lt;svg&gt;可能过期/);
  const snippet = run("renderSources([{url:'https://example.org',title:'来源',index:1,preview:'<script>证据'}],false,[],false,true)");
  assert.match(snippet, /&lt;script&gt;证据/);
  assert.equal(snippet.toLowerCase().includes('<script'), false);
});

test('无模型直查只保留一份可展开的出处，关闭引用仍可阅读结果', () => {
  const {run} = page();
  const view = raw => run("presentAnswer(" + JSON.stringify(raw) + ",{degraded:true,retrieval:{direct_answer:true}},[],'生日')");
  const html = view('生日是 **6月1日**。\n\n**[1] 来源**\n详细摘录');
  assert.match(html, /本地资料直查/);
  assert.match(html, /6月1日/);
  assert.doesNotMatch(html, /详细摘录|<details/);
  assert.match(view('生日是 **6月1日**。'), /6月1日/);
});

test('官网入口区分同步中、离线、仅预览和阻塞状态', () => {
  const {run, element} = page();
  run("APP_STATE={}; fillOfficialMode({official_sync:true,official_hours:9});renderOfficialState({enabled:true,running:true})");
  assert.equal(element('official-badge').textContent, '同步中');
  assert.equal(element('official-now').disabled, true);
  assert.equal(element('official-hours').value, 9);
  assert.equal(element('official-cadence').hidden, false);
  run("renderOfficialState({state:'failed',message:'未能读取官网，沿用本机资料',success_at:123,checked_at:129})");
  assert.equal(element('official-badge').textContent, '检查未完成');
  assert.match(element('official-last').textContent, /上次成功/);
  assert.match(element('official-result').textContent, /沿用本机资料/);
  run("fillOfficialMode({official_watch:true}); renderOfficialState({preview:true, state:'failed'})");
  assert.equal(element('official-cadence').hidden, true);
  assert.equal(element('official-badge').textContent, '仅预览');
  assert.match(element('official-now').innerHTML, /检查预览/);
  run("renderOfficialState({blocked:true,enabled:true})");
  assert.equal(element('official-now').disabled, true);
  assert.match(element('official-result').textContent,/确认或取消/);
});

test('切换模式或间隔只写官网设置，预览模式不走直接入库请求', async () => {
  let sent = [], preview = '', requests = [];
  const {run,element} = page({
    save(data) { sent.push(JSON.parse(JSON.stringify(data))); return true; },
    preview(mode) { preview=mode; },
    request(path) { requests.push(path); return {running:true}; }
  });
  run("APP_STATE={};CURRENT_CONFIG={auto_update:{official_hours:6}};" +
    "saveConfig=services.save;toast=()=>{};switchTab=selectLibrary=()=>{};api=services.request;previewLibrary=services.preview;" +
    "document.querySelectorAll=sel=>sel==='[data-notices]'?[$('auto-mode'),$('preview-mode')]:[];" +
    "$('auto-mode').dataset={notices:'auto'};$('preview-mode').dataset={notices:'preview'};bindOfficial()");
  await element('auto-mode').listeners.click();
  assert.deepEqual(sent[0], {auto_update:{official_sync:true,official_watch:false}});
  const hours=element('official-hours');
  for (const invalid of ['0','1.2','169','']) {
    hours.value=invalid;
    await hours.listeners.change({target:hours});
    assert.equal(hours.value,6);
  }
  assert.equal(sent.length,1);
  hours.value='3';
  await hours.listeners.change({target:hours});
  assert.deepEqual(sent[1],{auto_update:{official_hours:3}});
  run("CURRENT_CONFIG.auto_update.official_watch=true");
  await element('official-now').listeners.click();
  assert.equal(preview,'official');
  assert.deepEqual(requests,[]);
  run("CURRENT_CONFIG.auto_update.official_watch=false");
  await element('official-now').listeners.click();
  assert.deepEqual(requests,['/api/library/official-sync']);
  assert.equal(element('official-now').disabled,true);
});

test('以当前首页顺序展示官网信息，截止排期退出首页且无固定版本兜底', () => {
  const {run,element}=page();
  run("PLAYER={watch:[],events:[],home:[],now:'2027-02-12T12:00+08:00'}");
  const row = {key:'cn-01',kind:'活动',title:'雪国来信',version:'1.10',derived:true,published:'2027-02-10',
    start:'2027-02-11 18:00',end:'2027-03-01 11:15',state:'公告时段内',subjects:['雪国来信'],
    url:'https://yh.wanmei.com/news/gamebroad/20270210/8888.html',text:'原文',
    feature:{label:'雪国来信',hint:'活动截止时间',question:'雪国来信何时结束？',note:'见原文'}};
  run('PLAYER.events='+JSON.stringify([{...row,key:'old',title:'旧版',state:'已截止'},row])+
    ";PLAYER.home=['old','cn-01']; renderLaunch()");
  assert.match(element('today').innerHTML,/雪国来信何时结束/);
  assert.match(element('today').innerHTML,/2027 年 3 月 1 日/);
  assert.match(element('today').innerHTML,/1\.10/);
  assert.match(element('edition-summary').textContent,/官网原文自动整理/);
  run("PLAYER.home=['old'];renderLaunch()");
  assert.doesNotMatch(element('today').innerHTML,/2027 年 3 月 1 日|1\.6|数据已同步/);
  assert.match(element('today').innerHTML,/查看官网同步/);
});

test('跨页先收到状态时，新的活动排期仍能刷新首页且只刷新一次', async () => {
  let repaints=0;
  const {run}=page({paint(){repaints++;}});
  run("APP_STATE={official_sync:{checked_at:9,schedules:2}};"+
      "PLAYER={now:new Date(Date.now()+8*3600000).toISOString(),events:[],sync_checked:7};"+
      "loadState=()=>{}; toast=()=>{}; renderStarterAsks=()=>{};"+
      "loadPlayer=()=>{services.paint(); PLAYER.sync_checked=9;}");
  await run('refreshNotices()');
  await run('refreshNotices()');
  assert.equal(repaints,1);
});

test('Markdown 保护代码块、支持表格和有序列表，引用角标可点击定位', () => {
  const { run } = page();
  const sample = '先看对比：\n\n| 角色 | 攻击 |\n| --- | --- |\n| 薄荷 | 75 |\n\n1. 第一步 [1]\n2. 第二步 [2]\n\n```py\n# 不是标题 **不加粗**\narr[0] = 1\n```';
  const html = run('renderMarkdown(' + JSON.stringify(sample) + ')');
  assert.match(html, /<table class="md-table">/);
  assert.match(html, /<th>角色<\/th><th>攻击<\/th>/);
  assert.match(html, /<td>薄荷<\/td><td>75<\/td>/);
  assert.match(html, /<ol><li>第一步 <button[^>]*data-cite-idx="1"[^>]*>\[1\]<\/button><\/li>/);
  assert.match(html, /<pre class="log small"># 不是标题 \*\*不加粗\*\*\narr\[0\] = 1<\/pre>/);
  assert.doesNotMatch(html, /<h1># 不是标题/);
  const sources = run("renderSources([{url:'https://example.org/a',title:'甲',index:1},{url:'https://example.org/a',title:'乙',index:2}],false,[])");
  assert.match(sources, /data-cite-indices=",1,2,"/);
});

test('提问后看板收起为速览条，展开收起不清空对话', () => {
  const { run, element } = page();
  run('bindPlayer()');
  run("collapseLaunchForChat(); CHAT_HISTORY=[{role:'user',content:'旧问题'}];");
  assert.equal(element('launch').hidden, true);
  assert.equal(element('launch-bar').hidden, false);
  assert.equal(element('new-chat').hidden, false);
  assert.equal(element('launch-toggle').getAttribute('aria-expanded'), 'false');
  element('launch-toggle').listeners.click();
  assert.equal(element('launch').hidden, false);
  assert.equal(element('launch-toggle').getAttribute('aria-expanded'), 'true');
  assert.equal(run('CHAT_HISTORY.length'), 1);
  element('launch-toggle').listeners.click();
  assert.equal(element('launch').hidden, true);
  assert.equal(element('launch-toggle').getAttribute('aria-expanded'), 'false');
  assert.equal(run('CHAT_HISTORY.length'), 1);
});

test('离线未核对仅显示中性提示类，仍保留可能过期文案', () => {
  const { run, element } = page();
  run("APP_STATE={llm_ready:false,official_sync:{enabled:false},notice_date:'2026-12-17',notice_freshness:{stale:true,reason:'本机尚未完整核对官网',label:'可能过期',message:'本机尚未完整核对官网，资料可能过期。',hours:24}};renderStatusPills()");
  assert.equal(element('notice-freshness').textContent, '可能过期');
  assert.ok(element('notice-freshness').classList.contains('is-stale'));
  assert.ok(element('notice-freshness').classList.contains('is-offline-note'));
  assert.match(run("noticeMessage(APP_STATE.notice_freshness)"), /is-offline-note/);
  run("APP_STATE.official_sync.enabled=true;renderStatusPills()");
  assert.ok(!element('notice-freshness').classList.contains('is-offline-note'));
});

test('本机对话历史支持自动列表、恢复与新建不丢历史', async () => {
  const saved = { id: 's-1234-abcd', title: '薄荷的生日', updated_at: '2026-12-22T00:30:00+08:00',
    messages: [
      { role: 'user', content: '薄荷的生日是哪天？', noModel: true },
      { role: 'assistant', content: '薄荷的生日是 **6月1日**。', degraded: true, retrieval: { direct_answer: true }, noModel: true }
    ]
  };
  const { run, element } = page({
    async api(url) {
      if (url === '/api/chat/sessions') return { items: [{ id: saved.id, title: saved.title, updated_at: saved.updated_at, count: 2 }] };
      if (url === '/api/chat/sessions/' + saved.id) return saved;
      return {};
    }
  });
  run("api = services.api; autoGrowQuestion = () => {}; appendBubble = () => ({dataset:{}, classList:{add(){}}, querySelector:()=>({innerHTML:''})}); $('chat-log').querySelectorAll = () => [];");
  await run('loadChatSessions()');
  assert.equal(element('recent-chats').hidden, false);
  assert.match(element('recent-chats').innerHTML, /薄荷的生日/);
  assert.equal(element('chat-history-btn').hidden, false);
  await run("restoreChatSession('s-1234-abcd')");
  assert.equal(run('CHAT_HISTORY.length'), 2);
  assert.equal(element('launch').hidden, true);
  assert.equal(element('launch-bar').hidden, false);
  run('resetChatSession()');
  assert.equal(run('CHAT_HISTORY.length'), 0);
  assert.equal(run('CHAT_SESSIONS.length'), 1);
  assert.equal(element('launch').hidden, false);
  assert.equal(element('launch-bar').hidden, true);
});

test('封面弹窗底部快捷开关与外观设置保持同步', async () => {
  let savedUi = null;
  const { run, element } = page({
    async saveConfig(patch) { savedUi = patch; return true; }
  });
  run("saveConfig = services.saveConfig; bindAppearance(); paintAppearance({scene:'nitsa',scene_background:false});");
  assert.equal(element('scene-background').checked, false);
  assert.equal(element('picker-scene-bg').checked, false);
  element('picker-scene-bg').checked = true;
  await element('picker-scene-bg').listeners.change({ target: element('picker-scene-bg') });
  assert.deepEqual(JSON.parse(JSON.stringify(savedUi)), { ui: { scene_background: true } });
  assert.equal(element('scene-background').checked, true);
});

test('多来源引用自动并排展示并标注多源对照', () => {
  const { run } = page();
  const single = run("renderSources([{url:'https://a.example/1',title:'甲',index:1}],false,[])");
  assert.doesNotMatch(single, /is-multi/);
  assert.doesNotMatch(single, /多源对照/);
  const multi = run("renderSources([{url:'https://ntestation.com/c/mint',title:'甲',index:1},{url:'https://yh.wanmei.com/news/1.html',title:'乙',index:2,supporting_urls:['https://www.wywyx.com/doc/2']}],false,[])");
  assert.match(multi, /cite-list is-multi/);
  assert.match(multi, /多源对照/);
  assert.match(multi, /异环信息站/);
  assert.match(multi, /国服官网/);
  assert.match(multi, /交叉依据 · 玩一玩/);
});

test('来源徽标标明第二图鉴源限速与 3DM 反爬历史状态', () => {
  const { run } = page();
  const nte = run("sourceBadges({id:'ntestation_characters',kind:'ntestation',note:'第二结构化图鉴，Crawl-delay: 10'})");
  assert.match(nte, /第二图鉴源 · 10s 限速/);
  const dm = run("sourceBadges({id:'3dm_guides',kind:'guides',note:'启用反爬校验，仅保留历史攻略'})");
  assert.match(dm, /反爬限读 · 仅历史/);
  assert.equal(run("siteLabel('https://ntestation.com/arcs/1')"), '异环信息站');
  assert.equal(run("siteLabel('https://zh.moegirl.org.cn/test')"), '萌娘百科');
  assert.equal(run("siteLabel('https://www.gamersky.com/handbook/1')"), '游民星空');
  assert.equal(run("siteLabel('https://shouyou.3dmgame.com/gl/1.html')"), '3DM');
  assert.equal(run("siteLabel('https://unknown.example/page')"), '');
});
