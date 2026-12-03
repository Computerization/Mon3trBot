'use strict';
const $ = id => document.getElementById(id);
const sdk = window.AstrBotPluginView || window.AstrBotPluginPage;
const modes = {
  sessions: {tab:'sessionsTab', title:'会话设置', all:'全部会话', subset:'已在白名单'},
  admins: {tab:'adminTab', title:'管理员管理', all:'全部联系人', subset:'现有管理员'},
};
const settings = {
  whitelist: {label:'白名单', endpoint:'edit', revision:'revision', on:'加入', off:'移除', effect:'重启 Mon3trBot 后生效'},
  proactive: {label:'主动插话', endpoint:'proactive/edit', revision:'proactiveRevision', on:'允许', off:'关闭', effect:'后续主动触发即时生效'},
  admins: {label:'管理员', endpoint:'admins/edit', revision:'revision', on:'授予', off:'撤销', effect:'重启 Mon3trBot 后生效'},
};
const emptyModel = () => ({items:[], notes:[]});
const draft = {whitelist:new Map(), proactive:new Map(), admins:new Map()};
let mode='sessions', model=emptyModel(), subset=false, busy=false, confirmEmpty=false, wakeOpen=false;
const active = () => mode==='admins'?['admins']:['whitelist','proactive'];
const pending = () => active().filter(key=>draft[key].size);
function span(cls,text){const e=document.createElement('span');e.className=cls;e.textContent=text;return e;}
function controls(){
  const changed=pending();
  $('count').textContent=changed.map(key=>`${settings[key].label} ${draft[key].size} 项`).join(' · ')||'没有待保存的更改';
  $('save').disabled=$('undo').disabled=busy||!changed.length;
  $('refresh').disabled=busy||!sdk;
  $('wakeTab').disabled=busy||changed.length>0;
  $('wakeTab').setAttribute('aria-pressed',String(wakeOpen));
  for(const [id,config] of Object.entries(modes)){
    $(config.tab).disabled=busy||(id!==mode&&changed.length>0);
    $(config.tab).setAttribute('aria-pressed',String(!wakeOpen&&id===mode));
  }
  $('hint').textContent=changed.length?'先保存或撤销更改，再切换标签。':'';
}
function state(item, key){return key==='proactive'?item.proactive?.allowed:item.listed;}
function locked(item, key, group, data){
  return !data[settings[key].revision] || (key==='proactive'?(!item.proactive||item.proactive.locked):
    key==='whitelist'&&data.isolated&&group&&!item.listed);
}
function option(item,key,group){
  const config=settings[key], original=state(item,key), change=draft[key];
  const caption=span('option-name',config.label), badge=span('state','');
  if(key==='proactive'&&original===undefined){
    const cell=span('option option-static','');badge.textContent=group?'不可用':'不适用';cell.append(caption,badge);return cell;
  }
  const label=document.createElement('label');label.className='option';
  const box=document.createElement('input');box.type='checkbox';box.checked=change.get(item.key)??original;
  box.disabled=busy||locked(item,key,group,model);
  box.setAttribute('aria-label',`${item.name}（${item.key}）· ${config.label}`);
  function mark(){
    badge.textContent=change.has(item.key)?`待${box.checked?config.on:config.off}`:key==='proactive'?
      (item.proactive.locked?'旧规则':original?'允许':'已关闭'):key==='admins'?(original?'已授权':'未授权'):
      original?'已加入':group&&model.isolated?'群内隔离':'未加入';
    badge.classList.toggle('remove',change.get(item.key)===false);
  }
  box.onchange=()=>{if(box.checked===original)change.delete(item.key);else change.set(item.key,box.checked);mark();controls();};
  mark();label.append(caption,box,badge);return label;
}
function render(){
  const admins=mode==='admins';
  const q=$('search').value.trim().toLocaleLowerCase(), kind=$('kind').value;
  const rows=model.items.filter(i=>(!subset||i.listed)&&(!kind||(i.conversationKind||i.key.split(':')[1])===kind)&&`${i.name} ${i.key} ${i.raw||''}`.toLocaleLowerCase().includes(q));
  const frag=document.createDocumentFragment();
  for(const [index,item] of rows.entries()){
    const [platform,type,id]=admins?[item.platform||'默认配置','sender',item.key]:item.key.split(':'), group=type==='GroupMessage';
    const row=document.createElement('div'), identity=span('identity',''), name=span('name',''), title=document.createElement('strong');
    row.className=admins?'row admin-grid':'row session-grid';
    const typeLabel=admins?'用户':group?'群聊':item.conversationKind==='official'?'公众号':'私聊';
    const subtitle=[typeLabel,platform,id,item.raw,item.source==='历史群名'?'历史群名':null,item.configuredOnly];
    title.textContent=item.name;name.append(title,span('sub',subtitle.filter(Boolean).join(' · ')));
    identity.append(span('num',String(index+1).padStart(2,'0')),name);
    row.append(identity,option(item,admins?'admins':'whitelist',group));
    if(!admins)row.append(option(item,'proactive',group));
    frag.append(row);
  }
  if(!rows.length)frag.append(span('empty',busy?'读取中…':model.items.length?'这个筛选条件下没有匹配项。':'暂无名册，连接桥接后可刷新。'));
  $('columns').hidden=admins||!rows.length;
  $('rows').replaceChildren(frag);$('summary').textContent=`${rows.length} / ${model.items.length}`;
  $('mode').textContent=admins?'机器人管理员':model.revision?`白名单检查 · ${model.enabled?'开启':'关闭'}`:'白名单状态未读取';
  $('session-help').hidden=admins;
  $('admin-help').hidden=!admins;
  const notes=[...model.notes];
  if(!admins&&model.enabled&&model.empty)notes.push('当前空名单不拦截；加入第一项生效后会限制其他会话。');
  $('notes').hidden=!notes.length;
  $('notes').replaceChildren(...notes.map(text=>{
    const line=document.createElement('li');line.textContent=text;return line;
  }));
  controls();
}
async function load(){
  const next=await sdk.apiGet(mode==='admins'?'whitelist/admins/directory':'whitelist/directory');
  const byKey=new Map(next.items.map(i=>[i.key,i])), discarded=[];
  for(const key of pending()){
    const config=settings[key];
    if(next[config.revision]!==model[config.revision]||[...draft[key].keys()].some(id=>{
      const item=byKey.get(id);return !item||locked(item,key,id.split(':')[1]==='GroupMessage',next);
    })){
      draft[key].clear();discarded.push(config.label);
    }
  }
  model=next;
  return discarded.length?`${discarded.join('、')}名册或配置已变化，请重新勾选。`:'';
}
async function refresh(){busy=true;render();$('status').textContent='正在读取名册…';try{$('status').textContent=await load();}catch(e){$('status').textContent=`读取失败：${e.message}`;}finally{busy=false;render();}}
function filter(next){subset=next;$('all').setAttribute('aria-pressed',String(!next));$('listed').setAttribute('aria-pressed',String(next));render();}
$('all').onclick=()=>filter(false);$('listed').onclick=()=>filter(true);$('kind').onchange=render;$('search').oninput=render;$('refresh').onclick=refresh;
async function selectMode(next){
  if(busy||pending().length||!sdk)return;
  showWake(false);
  if(next===mode)return;
  mode=next;model=emptyModel();$('kind').value='';$('kind').hidden=mode==='admins';$('search').value='';
  $('heading').textContent=modes[mode].title;$('all').textContent=modes[mode].all;$('listed').textContent=modes[mode].subset;
  filter(false);await refresh();
}
function showWake(open){
  wakeOpen=open;
  $('rosterPanel').hidden=open;
  $('wakePanel').hidden=!open;
  $('refresh').hidden=open;
  $('heading').textContent=open?'唤醒称呼':modes[mode].title;
  controls();
}
$('wakeTab').onclick=()=>{
  if(wakeOpen||busy||pending().length)return;
  showWake(true);
  wakeNames.open();
};
for(const [id,config] of Object.entries(modes))$(config.tab).onclick=()=>selectMode(id);
$('undo').onclick=()=>{for(const key of pending())draft[key].clear();$('status').textContent='';render();};
$('save').onclick=()=>{
  confirmEmpty=false;$('reviewTitle').textContent=mode==='admins'?'确认管理员更改':'确认会话设置';
  const keys=pending();
  $('preview').replaceChildren(...model.items.flatMap(i=>{
    const actions=keys.filter(key=>draft[key].has(i.key)).map(key=>{
      const config=settings[key];return `${config.label}：${draft[key].get(i.key)?config.on:config.off}`;
    });
    if(!actions.length)return [];
    const line=document.createElement('li');line.textContent=`${i.name}（${i.key}）— ${actions.join('；')}`;return [line];
  }));
  $('commit').textContent='确认保存';
  $('warning').textContent=mode==='admins'?'管理员按发送者 ID 匹配，不区分平台；这不会修改白名单或面板登录权限。':
    model.items.some(i=>i.legacyGroup&&draft.whitelist.get(i.key)===false)?'包含旧版裸群号：移除后，各平台相同群号将不再由这条规则放行。':
    draft.whitelist.size&&model.empty&&model.enabled?'添加第一项并生效后，其他会话将受到限制。':'';
  $('review').showModal();$('cancel').focus();
};
$('cancel').onclick=()=>$('review').close();$('review').oncancel=e=>{if(busy)e.preventDefault();};
$('commit').onclick=async()=>{
  if(busy)return;busy=true;render();$('commit').disabled=$('cancel').disabled=true;
  const feedback=[];let saved=false;
  try{
    // Check the whitelist first; a request to confirm an empty list must not write either setting yet.
    for(const key of pending()){
      const config=settings[key], changes=draft[key];
      const batch={add:[],remove:[],revision:model[config.revision],confirmEmpty};
      for(const [id,on] of changes)batch[on?'add':'remove'].push(id);
      try{
        const result=await sdk.apiPost(`whitelist/${config.endpoint}`,batch);
        if(result.confirmEmpty){
          confirmEmpty=true;
          $('warning').textContent=key==='admins'?'这是最后一名机器人管理员。继续后将没有机器人管理员，仍可从管理面板重新添加。':
            '这将清空白名单。即使检查已开启，空名单也不会拦截任何会话。';
          $('commit').textContent=key==='admins'?'确认移除全部管理员':'确认清空并保存';return;
        }
        for(const i of model.items){
          if(!changes.has(i.key))continue;
          if(key==='proactive')i.proactive.allowed=changes.get(i.key);else i.listed=changes.get(i.key);
        }
        changes.clear();saved=true;
        model[config.revision]=null; // Disable further edits to this setting until its new revision is loaded.
        feedback.push(`${config.label}已保存（${config.effect}）。`);
      }catch(e){
        feedback.push(`${config.label}未能确认保存：${e.message}`);
        if(pending().length>1)feedback.push('其余更改尚未提交。');
        break;
      }
    }
    $('review').close();
    if(saved){
      try{feedback.push(await load());}catch{feedback.push('名册未刷新，请手动刷新。');}
    }
    $('status').textContent=feedback.filter(Boolean).join(' ');
  }finally{
    busy=false;$('commit').disabled=$('cancel').disabled=false;render();
    if($('review').open)$('cancel').focus();
  }
};
if(sdk)sdk.ready().then(ctx=>{document.documentElement.dataset.theme=ctx?.isDark?'dark':'light';return refresh();});
else{$('status').textContent='请从 AstrBot 管理面板打开。';controls();}
