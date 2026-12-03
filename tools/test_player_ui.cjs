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
  const context = vm.createContext({ document: doc, window: { addEventListener() {} }, URLSearchParams, services });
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
  success = true;
  await run('wizardNext()');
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
