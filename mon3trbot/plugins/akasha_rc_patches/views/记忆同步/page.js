"use strict";
const $ = id => document.getElementById(id);
const sdk = window.AstrBotPluginView || window.AstrBotPluginPage;
const all = () => ({mode: 'all', start: '', end: ''});
const draft = new Map();
let model = {items: [], active: [], windows: {}, counts: {}}, busy = false;
const create = (tag, text) => { const el = document.createElement(tag); if (text) el.textContent = text; return el; };
const day = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
const localDay = (ts, prior = false) => ts === null || ts === undefined ? '' : day(new Date(ts * 1000 - (prior ? 1 : 0)));
const fromWindow = ([start, end] = [null, null]) => start === null && end === null ? all() :
    {mode: 'range', start: localDay(start), end: localDay(end, true)};
const toEpoch = (value, nextDay = false) => {
    if (!value) return null;
    const date = new Date(`${value}T00:00:00`);
    if (nextDay) date.setDate(date.getDate() + 1);
    return date.getTime() / 1000;
};
const valid = () => Array.from(draft.values()).every(p => p.mode === 'all' || ((p.start || p.end) && (!p.start || !p.end || p.start <= p.end)));
const changed = () => draft.size !== model.active.length || model.active.some(k => JSON.stringify(draft.get(k)) !== JSON.stringify(fromWindow(model.windows[k])));

function controls() {
    $('count').textContent = `已选择 ${draft.size} 个会话`;
    $('save').disabled = busy || !model.configured || !changed() || !valid();
    $('run').disabled = $('rewind').disabled = busy || !model.active.length || changed();
    $('refresh').disabled = busy || changed();
    $('copy').disabled = busy || !model.configured;
}

function render() {
    const q = $('search').value.trim().toLowerCase(), frag = document.createDocumentFragment();
    for (const row of model.items.filter(r => `${r.name} ${r.key}`.toLowerCase().includes(q) && (!$('selected').checked || draft.has(r.key)))) {
        const item = create('li'), info = create('div'), title = create('strong', row.name), count = create('span');
        const select = create('select');
        item.className = 'record'; info.className = 'name'; count.className = 'count';
        if (model.active.includes(row.key)) count.textContent = `已补 ${model.counts[row.key] || 0} 条`;
        title.title = row.key; info.append(title, count);
        select.setAttribute('aria-label', `${row.name}补读范围`);
        select.append(new Option('不同步', 'off'), new Option('全部记录', 'all'), new Option('自定义日期', 'range'));
        const picked = draft.get(row.key);
        select.value = picked?.mode || 'off'; select.disabled = busy;
        select.onchange = () => {
            if (select.value === 'off') draft.delete(row.key);
            else draft.set(row.key, select.value === 'all' ? all() : {mode: 'range', start: '', end: ''});
            render();
        };
        item.append(info, select);
        if (picked?.mode === 'range') {
            const dates = create('div'); dates.className = 'dates';
            for (const [key, label] of [['start', '开始日期'], ['end', '结束日期']]) {
                const field = create('label', label), date = create('input');
                date.type = 'date'; date.value = picked[key]; date.disabled = busy;
                date.oninput = () => { picked[key] = date.value; controls(); };
                field.append(date); dates.append(field);
            }
            item.append(dates);
        }
        frag.append(item);
    }
    if (!frag.childElementCount) frag.append(create('li', model.configured ? '没有符合条件的会话' : '等待连接 WeRC'));
    $('list').replaceChildren(frag);
    controls();
}

function status(m) {
    $('status').textContent = m.configured ? m.activity : (m.message || '还未配置 WeRC');
    $('progress').textContent = m.active?.length ? `${Object.values(m.counts || {}).reduce((a, b) => a + b, 0)} 条已补录${m.source === 'recovered' ? ` · 已扫描 ${m.position || 0} 页` : ''}` : '';
    $('detail').textContent = m.configured ? [m.source === 'recovered' ? '微信本地补读' : '原生观测', m.note, m.error, m.checked ? `最近读取 ${new Date(m.checked * 1000).toLocaleString()}` : ''].filter(Boolean).join(' ｜ ') : '可在插件设置中指定 WeRC 连接文件或 RCBridge 本机配置文件。';
    if (m.error) $('status').textContent = m.error;
}
async function load() {
    const result = await sdk.apiGet('memory/directory');
    model = {items: [], active: [], windows: {}, counts: {}, ...result};
    draft.clear(); for (const key of model.active) draft.set(key, fromWindow(model.windows[key]));
    status(model);
}
async function act(fn) {
    if (busy) return;
    busy = true; controls();
    try { await fn(); } catch (e) { $('status').textContent = `操作未完成：${e.message}`; }
    finally { busy = false; render(); }
}
async function poll() {
    if (busy || document.hidden || changed() || !model.configured) return;
    try {
        const result = await sdk.apiGet('memory/status');
        if (!busy && !changed() && result.revision === model.revision) {
            const different = JSON.stringify(model.counts) !== JSON.stringify(result.counts);
            model = {...model, ...result}; status(model); if (different) render();
        }
    } catch { /* Manual reload can surface connection errors. */ }
}
$('refresh').onclick = () => act(load);
$('search').oninput = $('selected').onchange = render;
$('copy').onclick = () => { for (const r of model.items) if (r.listed && !draft.has(r.key)) draft.set(r.key, all()); render(); };
$('save').onclick = () => {
    const changedDates = model.active.filter(k => JSON.stringify(draft.get(k)) !== JSON.stringify(fromWindow(model.windows[k]))).length;
    $('diff').textContent = `将自动补读 ${draft.size} 个会话。${changedDates ? '变更日期或取消选择会移除范围外的本地补读副本。' : ''}`;
    $('review').showModal();
};
$('cancel').onclick = () => $('review').close();
$('confirm').onclick = () => {
    $('review').close();
    act(async () => {
        const windows = Object.fromEntries(Array.from(draft, ([key, p]) => [key, [toEpoch(p.start), toEpoch(p.end, true)]]));
        const result = await sdk.apiPost('memory/save', {keys: [...draft.keys()], windows, revision: model.revision});
        if (!result.ok) throw Error(result.message || '请刷新并重试');
        await load();
    });
};
$('run').onclick = () => act(async () => { await sdk.apiPost('memory/refresh', {}); $('status').textContent = '等待同步…'; });
$('rewind').onclick = () => act(async () => { await sdk.apiPost('memory/rewind', {revision: model.revision}); $('status').textContent = '等待重新扫描…'; });
if (sdk) sdk.ready().then(ctx => { document.documentElement.dataset.theme = ctx?.isDark ? 'dark' : 'light'; act(load); setInterval(poll, 5000); });
else $('status').textContent = '请从 AstrBot 插件页面打开。';
