"""AstrBot dashboard directory picker. No chat commands or external credentials."""
import asyncio
import hashlib
import json
import re
from pathlib import Path

from astrbot.api.web import json_response, request
from astrbot.core import DEMO_MODE
from astrbot.core.workspace import API_KEY_USERNAME_PREFIX

from .group_proactive import group_key, is_blocked, revision as proactive_revision

FRIEND, GROUP = 'FriendMessage', 'GroupMessage'
ROUTE = '/akasha_rc_patches/whitelist/'
WECHAT_PUBLISHER_ID = re.compile(r'gh_[0-9a-f]{12}', re.IGNORECASE)


def item_key(platform, kind, ident):
    ident = str(ident)
    if kind in (GROUP, FRIEND) and ident.isascii() and ident.isdigit():
        return f'{platform}:{kind}:{ident}'


def load_name_hints(path):
    """Optional, local display hints; never add directory identities or policies."""
    if path is None:
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def directory_item(key, alias, online, listed, hint=None, *, official=False):
    """Resolve the label, never the identity, across the directories."""
    platform, kind, ident = key.split(':', 2)
    manual, automatic = alias or ('', '')
    hint = hint if isinstance(hint, dict) else {}
    hint_source = '历史群名' if hint.get('historical') is True else '通讯录补充'
    candidates = [(manual, '本机备注'), *((value, '在线名册') for value in online),
                  (automatic, '本机会话'), (hint.get('name'), hint_source), (hint.get('raw'), hint_source)]
    raw, name, source = '', '', '仅有标识'
    publisher = official
    for value, origin in candidates:
        if not isinstance(value, str) or not (value := value.strip()):
            continue
        folded = value.casefold()
        official_id = (official or platform == 'wechat_bridge') and kind == FRIEND and WECHAT_PUBLISHER_ID.fullmatch(value)
        if official_id:
            publisher = True
        if value in (ident, key) or folded.endswith(('@chatroom', '@im.chatroom')) or folded.startswith('wxid_') or official_id:
            if value not in (ident, key) and (not raw or official_id):
                raw = value
            continue
        if not name and value != hint.get('raw'):
            # Do not suppress a legitimate numeric nickname different from its ID.
            name, source = value, origin
    if not name:
        name = '公众号名称未获取' if publisher else ('群名未获取' if kind == GROUP else '联系人名称未获取')
    row = dict(key=key, name=name, source=source, listed=is_listed(key, listed))
    if raw or source == '仅有标识':
        row['raw'] = raw
    if publisher:
        row['conversationKind'] = 'official'
    return row


def is_listed(key, existing):
    _, kind, ident = key.split(':', 2)
    return key in existing or (kind == GROUP and ident in existing)


def add_entries(config, keys, known):
    if not isinstance(keys, list) or not keys or any(not isinstance(k, str) or k not in known for k in keys):
        raise ValueError('名册已变化或选择无效，请刷新后重新勾选。')
    settings = config['platform_settings']
    if settings.get('unique_session') and any(k.split(':')[1] == GROUP for k in keys):
        raise ValueError('已开启群内会话隔离，请在原配置页确认群授权范围。')
    return edit_entries(config, keys, [], known)['added']


def revision(settings):
    snapshot = [settings['id_whitelist'], settings['enable_id_white_list'], bool(settings.get('unique_session'))]
    return hashlib.sha256(json.dumps(snapshot).encode()).hexdigest()


def edit_entries(config, additions, removals, known, *, expected=None, confirm_empty=False):
    settings = config['platform_settings']
    if expected is not None and expected != revision(settings):
        raise ValueError('名单已发生变化，请刷新后重新选择。')
    for batch in (additions, removals):
        if not isinstance(batch, list) or any(not isinstance(k, str) or k not in known for k in batch):
            raise ValueError('选择无效，请刷新名册。')
    if set(additions) & set(removals):
        raise ValueError('同一会话不能同时加入和移除。')
    if settings.get('unique_session') and any(k.split(':')[1] == GROUP for k in additions):
        raise ValueError('群内会话隔离已启用，请在原配置页确认整群授权。')
    previous = settings['id_whitelist']
    existing = {str(v).strip() for v in previous}
    removed = [k for k in dict.fromkeys(removals) if is_listed(k, existing)]
    drop = set(removed)
    for k in removed:
        _, kind, ident = k.split(':', 2)
        if kind == GROUP and ident in existing:
            if any(other != k and other.endswith(f':{GROUP}:{ident}') for other in known):
                raise ValueError('多个平台共享同一裸群号，请在默认配置的访问控制中调整。')
            drop.add(ident)
    added = [k for k in dict.fromkeys(additions) if not is_listed(k, existing)]
    updated = [v for v in previous if str(v).strip() not in drop] + added
    if updated != previous:
        if not any(str(v).strip() for v in updated) and confirm_empty is not True:
            return {'confirmEmpty': True}
        persist_list(config, settings, 'id_whitelist', updated)
    return {'added': added, 'removed': removed}


def persist_list(config, owner, field, updated):
    with Path(config.config_path).open(encoding='utf-8-sig') as stream:
        if json.load(stream) != dict(config):
            raise ValueError('磁盘配置与运行配置不同，请重新载入默认配置后重试。')
    previous = owner[field]
    owner[field] = updated
    try:
        config.save_config()
    except Exception:
        owner[field] = previous
        raise


def admin_revision(config):
    return hashlib.sha256(json.dumps(config['admins_id']).encode()).hexdigest()


def admin_directory(contacts, existing):
    # AstrBot matches the sender ID, not the platform or the conversation UMO.
    rows = {}
    for item in contacts:
        platform, kind, uid = item['key'].split(':', 2)
        if kind != FRIEND:
            continue
        row = rows.setdefault(uid, {'names': set(), 'platforms': set()})
        row['platforms'].add(platform)
        if item['source'] != '仅有标识':
            row['names'].add(item['name'])
    for uid in existing:
        if isinstance(uid, str) and uid:
            rows.setdefault(uid, {'names': set(), 'platforms': set()})
    return sorted((dict(key=uid, name=' / '.join(sorted(row['names'])) or '联系人名称未获取',
                        platform=' / '.join(sorted(row['platforms'])), listed=uid in existing)
                   for uid, row in rows.items()), key=lambda r: (not r['listed'], r['name'], r['key']))


def edit_admins(config, additions, removals, known, *, expected, confirm_empty=False):
    if expected != admin_revision(config):
        raise ValueError('管理员列表已变化，请刷新后重试。')
    previous = config['admins_id']
    for batch, allowed in ((additions, known), (removals, previous)):
        if not isinstance(batch, list) or any(not isinstance(k, str) or not k or k not in allowed for k in batch):
            raise ValueError('请选择名册中的联系人或已有管理员。')
    if set(additions) & set(removals):
        raise ValueError('同一联系人不能同时添加和移除。')
    added = [k for k in dict.fromkeys(additions) if k not in previous]
    removed = list(dict.fromkeys(removals))
    updated = [k for k in previous if k not in removed] + added
    if previous != updated:
        if not any(updated) and confirm_empty is not True:
            return {'confirmEmpty': True}
        persist_list(config, config, 'admins_id', updated)
    return {'added': added, 'removed': removed}


class WhitelistPage:
    def __init__(self, context, proactive_policy=None, *, name_hints_path=None):
        self.context = context
        self.proactive_policy = proactive_policy
        self.name_hints_path = name_hints_path
        self.proactive_groups = set()
        self.known = set()
        self.admin_contacts = set()

    def register(self):
        for path, handler, method in [('directory', self.directory, 'GET'), ('add', self.add, 'POST'), ('edit', self.edit, 'POST'),
                                     ('admins/directory', self.admins_directory, 'GET'),
                                     ('admins/edit', self.edit_admins, 'POST'),
                                     ('proactive/directory', self.proactive_directory, 'GET'),
                                     ('proactive/edit', self.edit_proactive, 'POST')]:
            self.context.register_web_api(ROUTE + path, handler, [method], '白名单助手')

    def unregister(self):
        routes = self.context.registered_web_apis
        routes[:] = [r for r in routes if getattr(r[1], '__self__', None) is not self]

    @staticmethod
    def enabled_platforms(config):
        return {p['id'] for p in config['platform'] if p.get('enable') and p.get('type') == 'aiocqhttp'}

    async def collect(self, *, admins=False, proactive=False, include_proactive=False):
        config = self.context.get_config()
        platforms = self.enabled_platforms(config)
        local, live, publishers, notes = {}, {}, {}, []
        try:
            aliases = await self.context.get_db().get_umo_aliases()
        except Exception:
            aliases = []
            notes.append('本机会话名册暂不可读。')
        for alias in aliases:
            parts = alias.umo.split(':', 2)
            if len(parts) == 3 and parts[0] in platforms and item_key(*parts):
                local[alias.umo] = (alias.user_alias, alias.auto_name)

        async def fetch(adapter, pid, kind):
            group = kind == GROUP
            action = 'get_group_list' if group else 'get_friend_list'
            try:
                records = await asyncio.wait_for(adapter.get_client().call_action(action), timeout=4)
                if not isinstance(records, list):
                    raise ValueError('invalid roster')
                for row in records:
                    if not isinstance(row, dict):
                        continue
                    ident = row.get('group_id' if group else 'user_id')
                    key = item_key(pid, kind, ident)
                    if key:
                        names = (row.get('group_name'),) if group else (row.get('remark'), row.get('nickname'))
                        live.setdefault(key, []).extend(names)
                if not records and not group:
                    notes.append(f'{pid} 未提供在线好友，私聊显示本机已知会话。')
            except Exception:
                notes.append(f'{pid} 在线{"群聊" if group else "好友"}名册不可用。')

        async def fetch_publishers(adapter, pid):
            try:
                records = await asyncio.wait_for(
                    adapter.get_client().call_action('get_conversation_directory'), timeout=4,
                )
            except Exception:
                return  # Optional RCBridge extension; older OneBot peers use the existing roster.
            if not isinstance(records, list):
                return
            for row in records:
                if not isinstance(row, dict) or row.get('kind') != 'official':
                    continue
                ident = row.get('onebot_id')
                if type(ident) is int and (key := item_key(pid, FRIEND, ident)):
                    publishers[key] = row.get('display_name')

        adapters = {p.meta().id: p for p in self.context.platform_manager.platform_insts if p.meta().id in platforms}
        if platforms - adapters.keys() or not platforms:
            notes.append('部分 OneBot 平台未连接。' if platforms else '没有启用的 OneBot 平台。')
        kinds = (FRIEND,) if admins else (GROUP,) if proactive else (GROUP, FRIEND)
        requests = [fetch(p, pid, kind) for pid, p in adapters.items() for kind in kinds]
        if not proactive:
            requests.extend(fetch_publishers(p, pid) for pid, p in adapters.items())
        await asyncio.gather(*requests)
        # Keep get_friend_list authoritative if a publisher and a contact collide on an ID.
        publishers = {key: name for key, name in publishers.items() if key not in live}
        settings = config['platform_settings']
        listed = {str(v).strip() for v in settings['id_whitelist']}
        hints = load_name_hints(self.name_hints_path)

        def resolve(key, listed):
            # Publisher entries may enrich an existing row, not create permission candidates.
            official = key in publishers
            online = (publishers[key],) if official else live.get(key, ())
            return directory_item(key, local.get(key), online, listed, hints.get(key), official=official)

        if admins:
            contacts = [resolve(k, set()) for k in local.keys() | live.keys()
                        if k.split(':', 2)[1] == FRIEND]
            self.admin_contacts = {i['key'].split(':', 2)[2] for i in contacts}
            return {'items': admin_directory(contacts, config['admins_id']), 'revision': admin_revision(config),
                    'notes': sorted(notes)}
        known = local.keys() | live.keys()
        for k in listed:
            if len(platforms) == 1 and k.isascii() and k.isdigit():
                known.add(item_key(next(iter(platforms)), GROUP, k))
            parts = k.split(':', 2)
            if len(parts) == 3 and parts[0] in platforms and item_key(*parts):
                known.add(k)
        entries = None
        if proactive or include_proactive:
            try:
                entries = self.proactive_policy.entries()
            except (OSError, ValueError):
                if proactive:
                    raise
                notes.append('主动插话配置不可读，仅可编辑白名单。')
            if entries is not None:
                groups = {k for k in known if group_key(k)}
                for entry in entries:
                    if group_key(entry) and entry.split(':', 1)[0] in platforms:
                        groups.add(entry)
                    elif len(platforms) == 1 and entry.isascii() and entry.isdigit():
                        groups.add(item_key(next(iter(platforms)), GROUP, entry))
                self.proactive_groups = groups
                known = groups if proactive else known | groups
        items = [resolve(k, listed) for k in known]
        has_locked_groups = False
        for item in items:
            key = item['key']
            _, kind, ident = key.split(':', 2)
            if key not in local and key not in live and key not in publishers:
                rules = (['白名单'] if item['listed'] else []) + (
                    ['插话规则'] if kind == GROUP and entries is not None and is_blocked(key, entries) else [])
                if rules:
                    item['configuredOnly'] = '仅见于' + '和'.join(rules)
                    if item['source'] == '仅有标识':
                        item['name'] = '未匹配到群聊' if kind == GROUP else '未匹配到联系人'
            if kind == GROUP and entries is not None:
                allowed = not is_blocked(key, entries)
                locked = ident in entries and len(platforms) != 1
                has_locked_groups |= locked
                if proactive:
                    item.update(listed=allowed, locked=locked)
                else:
                    item['proactive'] = {'allowed': allowed, 'locked': locked}
            if not proactive:
                item['legacyGroup'] = kind == GROUP and ident in listed
        if has_locked_groups:
            notes.append('跨平台旧群号的主动插话规则需先在本机拆分，本页不直接解除。')
        items.sort(key=lambda i: (i['source'] == '仅有标识', i['name'].casefold(), i['key']))
        missing = sum(i['source'] == '仅有标识' and not i.get('configuredOnly') for i in items)
        if any(i.get('configuredOnly') for i in items):
            notes.append('仅见于规则的条目未在当前在线名册或本机会话中匹配；保留既有设置。历史群名不代表当前群名。')
        if missing:
            notes.append(f'{missing} 个会话只有标识。请确认桥接名册中已有对应名称，再点「刷新名册」。')
        if proactive:
            return {'items': items, 'revision': proactive_revision(entries), 'notes': sorted(notes)}
        result = {'items': items, 'revision': revision(settings), 'enabled': settings['enable_id_white_list'],
                  'empty': not any(listed), 'isolated': bool(settings.get('unique_session')), 'notes': sorted(notes)}
        if include_proactive:
            result['proactiveRevision'] = proactive_revision(entries) if entries is not None else None
        return result

    @staticmethod
    def panel_user():
        return request.username and not request.username.startswith(API_KEY_USERNAME_PREFIX)

    async def directory(self):
        if not self.panel_user():
            return json_response({'message': '请使用面板账号登录。'}, status_code=403)
        data = await self.collect(include_proactive=self.proactive_policy is not None)
        self.known = {item['key'] for item in data['items']}
        return json_response(data)

    async def admins_directory(self):
        if not self.panel_user():
            return json_response({'message': '请使用面板账号登录。'}, status_code=403)
        return json_response(await self.collect(admins=True))

    async def proactive_directory(self):
        if not self.panel_user():
            return json_response({'message': '请使用面板账号登录。'}, status_code=403)
        try:
            return json_response(await self.collect(proactive=True))
        except (OSError, ValueError):
            return json_response({'status': 'error', 'message': '主动插话配置不可读，未覆盖原文件。'})

    async def edit_proactive(self):
        if not self.panel_user() or DEMO_MODE:
            return json_response({'message': '当前账号或模式不能修改配置。'}, status_code=403)
        try:
            body = await request.json()
            if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
                raise ValueError('请刷新名册后重试。')
            platforms = self.enabled_platforms(self.context.get_config())
            known = {k for k in self.proactive_groups if k.split(':', 1)[0] in platforms}
            result = self.proactive_policy.edit(body.get('add'), body.get('remove'), known,
                                                expected=body['revision'], platforms=platforms)
            return json_response(result)
        except ValueError as e:
            return json_response({'status': 'error', 'message': str(e)})
        except OSError:
            return json_response({'status': 'error', 'message': '主动插话配置写入失败，请检查文件权限。'})

    async def add(self):
        if not self.panel_user():
            return json_response({'message': '请使用面板账号登录。'}, status_code=403)
        if DEMO_MODE:
            return json_response({'message': '演示模式不能修改配置。'}, status_code=403)
        try:
            body = await request.json()
            # No await between reading, validating and writing the latest config.
            added = add_entries(self.context.get_config(), body.get('keys') if isinstance(body, dict) else None, self.known)
        except ValueError as e:
            return json_response({'status': 'error', 'message': str(e)})
        except OSError:
            return json_response({'status': 'error', 'message': '配置文件读写失败，请检查文件权限后重试。'})
        return json_response({'added': len(added)})


    async def edit(self):
        return await self._edit(False)

    async def edit_admins(self):
        return await self._edit(True)

    async def _edit(self, admins):
        if not self.panel_user() or DEMO_MODE:
            return json_response({'message': '当前账号或模式不能修改配置。'}, status_code=403)
        try:
            body = await request.json()
            if not isinstance(body, dict) or not isinstance(body.get('revision'), str):
                raise ValueError('请刷新名册后重试。')
            editor, known = (edit_admins, self.admin_contacts) if admins else (edit_entries, self.known)
            result = editor(self.context.get_config(), body.get('add'), body.get('remove'), known,
                                  expected=body['revision'], confirm_empty=body.get('confirmEmpty') is True)
            return json_response(result)
        except ValueError as e:
            return json_response({'status': 'error', 'message': str(e)})
        except OSError:
            return json_response({'status': 'error', 'message': '配置读写失败，请检查文件权限。'})
