'use strict';
const wakeNames = (() => {
  const $ = id => document.getElementById(`wake-${id}`);
  const sdk = window.AstrBotPluginView || window.AstrBotPluginPage;
  const endpoint = 'wake-names';
  const limit = 16;
  let model = null, draft = [], busy = false;

  function status(text, error = false) {
    $('status').textContent = text;
    $('status').dataset.error = String(error);
  }
  function values() { return draft.map(name => name.trim()); }
  function changed() { return model && JSON.stringify(values()) !== JSON.stringify(model.names); }
  function controls() {
    $('total').textContent = `${draft.length} / ${limit}`;
    $('reload').disabled = busy || !sdk;
    $('undo').disabled = busy || !changed();
    $('save').disabled = busy || !changed() || values().some(name => [...name].length < 2);
    $('add').disabled = busy || draft.length >= limit;
    for (const input of $('names').querySelectorAll('input')) input.disabled = busy;
    for (const button of $('names').querySelectorAll('button')) button.disabled = busy || draft.length === 1;
  }
  function render(focus = -1) {
    const rows = draft.map((name, index) => {
      const row = document.createElement('li');
      const number = document.createElement('span');
      number.className = 'num'; number.textContent = String(index + 1).padStart(2, '0');
      number.setAttribute('aria-hidden', 'true');
      const input = document.createElement('input');
      input.type = 'text'; input.autocomplete = 'off'; input.value = name;
      input.setAttribute('aria-label', `称呼 ${index + 1}`);
      input.oninput = () => { draft[index] = input.value; controls(); };
      const remove = document.createElement('button');
      remove.className = 'remove'; remove.type = 'button'; remove.textContent = '移除';
      remove.setAttribute('aria-label', `移除称呼 ${index + 1}`);
      remove.onclick = () => { draft.splice(index, 1); render(Math.min(index, draft.length - 1)); };
      row.append(number, input, remove);
      return row;
    });
    $('names').replaceChildren(...rows);
    controls();
    if (focus >= 0) rows[focus]?.querySelector('input').focus();
  }
  function apply(response) {
    if (response?.status === 'error' || !Array.isArray(response?.names) || typeof response.revision !== 'string') {
      throw new Error(response?.message || '未能读取称呼列表。');
    }
    model = response;
    draft = [...model.names];
    $('editor').hidden = false;
    $('mode').textContent = ({on:'智能触发：开启', observe:'观察模式 · 不触发回复', off:'智能触发：关闭'})[model.mode] || '智能触发：未开启';
    if (model.scoped) $('mode').textContent += ' · 仅试用群';
    render();
  }
  async function load() {
    if (busy) return;
    if (changed() && !window.confirm('放弃当前未保存的称呼更改，重新读取？')) return;
    busy = true; controls(); status('读取中…');
    try { await sdk.ready(); apply(await sdk.apiGet(endpoint)); status(''); }
    catch (error) { if (!model) $('mode').textContent = '尚未读取设置'; showError(error); }
    finally { busy = false; controls(); }
  }
  $('reload').onclick = load;
  $('add').onclick = () => { draft.push(''); render(draft.length - 1); };
  $('undo').onclick = () => { draft = [...model.names]; render(); status(''); };
  $('editor').onsubmit = async event => {
    event.preventDefault();
    if ($('save').disabled) return;
    const names = values();
    busy = true; controls(); status('保存中…');
    try {
      apply(await sdk.apiPost(endpoint, {names, revision:model.revision}));
      status('已保存，即时生效。');
    } catch (error) { showError(error); }
    finally { busy = false; controls(); }
  };
  function showError(error) {
    const message = error?.message || '操作失败，请重试。';
    status(message.includes('未找到该路由')
      ? '当前运行的插件还没有加载唤醒称呼接口。请在 AstrBot 插件管理重载 akasha_rc_patches，再点「重新读取」。'
      : message, true);
  }
  return { open: () => {
    if (!sdk) status('请从 AstrBot 插件面板打开此页。', true);
    else if (!model) load();
  } };
})();
