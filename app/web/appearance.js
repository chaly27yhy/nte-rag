'use strict';

/* 用户图片与资料库分开。新文件只通过本地固定槽位读取，配置只记选项名。 */
const artwork = { avatar: '', cover: '' };
const artLabels = { avatar: '应用头像', cover: '自选封面' };
const landscapeKeys = ['harbour', 'train', 'station'];
const portraitNames = {
  nitsa: '妮夏', yiluoyi: '伊洛伊', blackbird: '黑羽', nanally: '娜娜莉',
  akane: '明音凛', mintcat: '薄荷猫', jiuyuan: '九原', sakiri: '早雾'
};
let portraits = [];
// 读书的薄荷猫仅在手选时使用。保留旧版只读槽位，用户已有的图片仍能显示。
let autoPortraits = [];
let sceneMode = 'auto';
let currentSubject = '';
let currentCast = [];

function automaticScene(root, subject) {
  const light = root.dataset.theme === 'light';
  if (autoPortraits.length) {
    // 卡池只匹配首两位主角，避免四星陪跑或旧批次角色盖过本期主角。
    const matching = subject === '卡池'
      ? autoPortraits.filter(key => currentCast.includes(portraitNames[key])) : [];
    const day = ['yiluoyi', 'nanally', 'akane', 'sakiri'], night = ['nitsa', 'blackbird', 'jiuyuan'];
    if (matching.length) return (light ? day : night).find(key => matching.includes(key)) || matching[0];
    const preferred = subject === '补偿' ? ['akane', 'sakiri'] : [];
    const fallback = light ? ['nanally', 'yiluoyi', 'akane'] : ['blackbird', 'jiuyuan', 'nitsa'];
    return [...preferred, ...fallback].find(key => autoPortraits.includes(key)) || autoPortraits[0];
  }
  if (root.dataset.palette === 'classic') return 'vector';
  if (subject === '延期') return 'station';
  return subject === '补偿' || light ? 'train' : 'harbour';
}

function refreshScene(subject = currentSubject, subjects = currentCast) {
  currentSubject = subject;
  currentCast = subjects.slice(0, 2);
  const root = document.documentElement;
  const scene = sceneMode === 'auto' ? automaticScene(root, subject) : sceneMode;
  const isPortrait = portraits.includes(scene);
  root.dataset.scene = scene;
  root.classList.toggle('portrait', isPortrait);
  if (isPortrait) {
    // 用同一张图检测读取失败；其余缩略图等打开设置时再加载。
    const img = $('portrait-' + scene);
    img.loading = 'eager';
    root.style.setProperty('--portrait-scene', 'url("/api/ui/artwork/' + scene + '")');
  }
  const credit = $('portrait-credit');
  if (credit) {
    credit.hidden = !isPortrait;
    credit.textContent = isPortrait ? '同人封面 · ' + portraitNames[scene] : '';
  }
}

function setPortraits(available) {
  portraits = Object.keys(portraitNames).filter(key => available.includes(key));
  autoPortraits = portraits.filter(key => key !== 'mintcat');
  const hasArt = autoPortraits.length > 0;
  document.querySelectorAll('[data-scene-opt]').forEach(button => {
    const key = button.dataset.sceneOpt;
    if (landscapeKeys.includes(key)) button.hidden = hasArt;
    if (!Object.hasOwn(portraitNames, key)) return;
    button.hidden = !portraits.includes(key);
    const img = $('portrait-' + key);
    const strip = key === 'mintcat' ? null : $('strip-' + key);
    if (strip) strip.hidden = button.hidden || autoPortraits.indexOf(key) >= 3;
    if (button.hidden) {
      img.removeAttribute('src');
      if (strip) strip.style.backgroundImage = '';
      return;
    }
    if (img.getAttribute('src')) return;
    const url = '/api/ui/artwork/' + key;
    img.onerror = () => {
      if (!portraits.includes(key)) return;
      setPortraits(portraits.filter(name => name !== key));
      toast(portraitNames[key] + '封面无法读取，已跳过', 'error');
    };
    img.src = url;
    if (strip) strip.style.backgroundImage = 'url("' + url + '")';
  });
  $('scene-options').classList.toggle('has-portraits', hasArt);
  $('auto-portraits').hidden = !hasArt;
  $('auto-landscape').toggleAttribute('hidden', hasArt);
  const tip = hasArt
    ? '自动切换会先匹配卡池角色，再按主题和问答选图。选择一张即可固定。'
    : '自动切换会按明暗主题和公告内容选图，经典蓝默认使用星环线稿。';
  const manual = portraits.includes('mintcat') ? '薄荷猫只在手动选择时显示。' : '';
  $('scene-tip').textContent = tip + manual + '已启用的本机壁纸优先于淡背景。';
  $('cover-hint').textContent = tip + manual;
  paintAppearance(CURRENT_CONFIG?.ui || {});
}

function paintAppearance(ui) {
  const root = document.documentElement;
  const enabled = ui.avatar_enabled !== false;
  root.dataset.palette = ui.vivid === false ? 'classic' : 'dusk';
  document.querySelectorAll('#palette-seg button').forEach(button => {
    const current = button.dataset.palette === root.dataset.palette;
    button.classList.toggle('active', current);
    button.setAttribute('aria-pressed', String(current));
  });
  $('avatar-enabled').checked = enabled;
  const icon = enabled && artwork.avatar || '/icon.png';
  if ($('app-avatar').getAttribute('src') !== icon) {
    $('app-avatar').src = icon;
    $('favicon').href = icon;
  }
  const choices = autoPortraits.length ? portraits : [...landscapeKeys, ...portraits];
  sceneMode = choices.includes(ui.scene) || (ui.scene === 'custom' && artwork.cover) ? ui.scene : 'auto';
  root.style.setProperty('--custom-scene', artwork.cover ? 'url("' + artwork.cover + '")' : 'none');
  $('scene-background').checked = ui.scene_background !== false;
  if ($('picker-scene-bg')) $('picker-scene-bg').checked = $('scene-background').checked;
  root.classList.toggle('scene-background', $('scene-background').checked);
  $('scene-custom').hidden = !artwork.cover;
  document.querySelectorAll('[data-scene-opt]').forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.sceneOpt === sceneMode));
  });
  refreshScene();
}

function setArtwork(slot, present) {
  const img = $(slot + '-preview');
  const url = present ? '/api/ui/artwork/' + slot + '?v=' + Date.now() : '';
  artwork[slot] = url;
  $(slot + '-delete').hidden = !present;
  $(slot + '-pick').textContent = present ? '更换' : '选择图片';
  $(slot + '-status').textContent = present ? '已导入本机' :
    (slot === 'avatar' ? '使用书本图标' : '未导入封面');
  if (slot === 'cover') {
    $('cover-fallback').toggleAttribute('hidden', present);
    img.hidden = !present;
  }
  img.onerror = present ? () => {
    if (artwork[slot] !== url) return;
    setArtwork(slot, false);
    $(slot + '-delete').hidden = false;
    $(slot + '-status').textContent = '读取失败，请更换图片';
  } : null;
  if (present || slot === 'avatar') img.src = url || '/icon.png';
  else img.removeAttribute('src');
  paintAppearance(CURRENT_CONFIG?.ui || {});
}

async function loadArtwork() {
  try {
    const slots = await api('/api/ui/artwork');
    setPortraits(Array.isArray(slots.portraits) ? slots.portraits : []);
    for (const slot of Object.keys(artwork)) if (slots[slot]) setArtwork(slot, true);
  } catch (error) {
    toast('读取本机图片失败，已使用默认外观', 'error');
  }
}

async function updateArtwork(slot, file) {
  const pick = $(slot + '-pick'), clear = $(slot + '-delete');
  if (pick.disabled || (!file && !confirm('清除' + artLabels[slot] + '的本机副本？原文件会保留。'))) return;
  pick.disabled = clear.disabled = true;
  try {
    let options = { method: 'DELETE' };
    if (file) {
      if (file.type !== 'image/png' || file.size > 4 * 1024 * 1024) {
        throw new Error('请选择不超过 4 MB 的静态 PNG 图片');
      }
      const img = new Image();
      const url = URL.createObjectURL(file);
      try {
        img.src = url;
        await img.decode();
      } catch (_) {
        throw new Error('无法读取图片，请检查文件是否完整');
      } finally {
        URL.revokeObjectURL(url);
      }
      options = { method: 'POST', headers: { 'Content-Type': 'image/png' }, body: file };
    }
    await api('/api/ui/artwork/' + slot, options);
    setArtwork(slot, !!file);
    if (slot === 'cover' && (file || CURRENT_CONFIG?.ui?.scene === 'custom')) {
      const scene = file ? 'custom' : 'auto';
      await saveConfig({ ui: { scene } }, file ? '自选封面已启用' : '已恢复自动选图');
    } else {
      const hidden = file && slot === 'avatar' && !$('avatar-enabled').checked;
      toast(artLabels[slot] + (file ? (hidden ? '已导入，可勾选上方开关显示' : '已更换') : '已清除'), 'ok');
    }
  } catch (error) {
    toast(describeError(error), 'error');
  } finally {
    pick.disabled = clear.disabled = false;
    if (!file) pick.focus();
  }
}

function bindAppearance() {
  $('appearance-jump').addEventListener('click', () => {
    $('appearance').focus({ preventScroll: true });
    $('appearance').scrollIntoView({ block: 'start' });
  });
  document.querySelectorAll('#palette-seg button').forEach(button => {
    button.addEventListener('click', async () => {
      await saveConfig({ ui: { vivid: button.dataset.palette === 'dusk' } }, '配色已保存');
    });
  });
  // 首页与设置共用一组选择控件，保持键盘操作、坏图回退和选中状态一致。
  const picker = $('cover-picker'), options = $('scene-options');
  $('choose-scene').addEventListener('click', () => {
    if (!picker.showModal) {
      switchTab('settings');
      $('appearance-jump').click();
      return;
    }
    const foot = $('cover-picker-foot');
    if (foot) foot.before(options);
    else picker.append(options);
    if ($('picker-scene-bg')) $('picker-scene-bg').checked = $('scene-background').checked;
    picker.showModal();
    options.querySelector('[aria-pressed="true"]:not([hidden])')?.focus();
  });
  picker.addEventListener('close', () => $('scene-tip').before(options));
  $('close-picker').addEventListener('click', () => picker.close());
  if ($('picker-scene-bg')) {
    $('picker-scene-bg').addEventListener('change', async event => {
      const control = event.target;
      const value = control.checked;
      control.disabled = true;
      $('scene-background').checked = value;
      if (!(await saveConfig({ ui: { scene_background: value } }, '图片显示设置已保存'))) {
        control.checked = !value;
        $('scene-background').checked = !value;
      }
      control.disabled = false;
    });
  }
  if ($('picker-more-appearance')) {
    $('picker-more-appearance').addEventListener('click', () => {
      if (picker.open) picker.close();
      switchTab('settings');
      $('appearance-jump').click();
    });
  }
  options.addEventListener('click', event => {
    const button = event.target.closest('[data-scene-opt]');
    if (!button || button.hidden) return;
    if (picker.open) picker.close();
    saveConfig({ ui: { scene: button.dataset.sceneOpt } }, '封面设置已保存');
  });
  for (const [id, key] of [['avatar-enabled','avatar_enabled'], ['scene-background','scene_background']]) {
    $(id).addEventListener('change', async event => {
      const control = event.target;
      control.disabled = true;
      if (!(await saveConfig({ ui: { [key]: control.checked } }, '图片显示设置已保存'))) {
        control.checked = !control.checked;
      }
      control.disabled = false;
    });
  }
  Object.keys(artwork).forEach(slot => {
    const input = $(slot + '-file');
    $(slot + '-pick').addEventListener('click', () => input.click());
    input.addEventListener('change', () => {
      const file = input.files[0];
      input.value = '';
      if (file) updateArtwork(slot, file);
    });
    $(slot + '-delete').addEventListener('click', () => updateArtwork(slot, null));
  });
}
