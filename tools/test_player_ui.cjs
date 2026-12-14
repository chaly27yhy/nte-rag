// 离线运行真实前端事件与请求逻辑。DOM 替身只提供这些流程使用的控件。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = readFileSync(path.join(__dirname, '../app/web/app.js'), 'utf8');

function page(services = {}) {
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
        setAttribute() {}
      });
    }
    return controls.get(id);
  }
  doc.getElementById = element;
  const context = vm.createContext({
    document: doc, window: { addEventListener() {} }, URLSearchParams, services,
    AbortController, DOMException, TextDecoder, setTimeout, clearTimeout
  });
  vm.runInContext(source, context);
  return { element, run: js => vm.runInContext(js, context) };
}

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
  const services = { body: {}, async respond(_, options) {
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
  assert.deepEqual(payload, {answer: {auto_web: false}, auto_update: {enabled: false}, ui: {wizard_done: true}});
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
