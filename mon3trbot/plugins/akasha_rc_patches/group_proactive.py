"""Per-group permission to speak without a user request (not access control)."""
import hashlib
import json
from pathlib import Path


def group_key(value):
    if not isinstance(value, str):
        return None
    parts = value.split(':')
    if len(parts) == 3 and parts[0] and parts[1] == 'GroupMessage' and parts[2].isascii() and parts[2].isdigit():
        return value
    return None


def is_blocked(key, entries):
    return key in entries or key.rsplit(':', 1)[-1] in entries


def revision(entries):
    return hashlib.sha256(json.dumps(sorted(entries)).encode()).hexdigest()


class GroupProactivePolicy:
    def __init__(self, path, legacy_reader, writer):
        self.path = Path(path)
        self.legacy_reader = legacy_reader
        self.writer = writer

    def entries(self):
        try:
            value = json.loads(self.path.read_text(encoding='utf-8-sig'))
        except FileNotFoundError:
            value = self.legacy_reader()
        if isinstance(value, dict):
            value = value.get('entries')
        if not isinstance(value, list) or any(type(x) not in (str, int) for x in value):
            raise ValueError('主动插话配置格式无效，未覆盖原文件。')
        return {str(x).strip() for x in value if str(x).strip()}

    def blocked(self, key, *, extra_key=None):
        try:
            entries = self.entries()
        except (OSError, ValueError):
            # Only unsolicited group traffic is affected by an unreadable policy.
            return True
        return is_blocked(key, entries) or extra_key in entries

    def edit(self, allow, block, known, *, expected, platforms):
        previous = self.entries()
        if expected != revision(previous):
            raise ValueError('主动插话设置已变化，请刷新后重试。')
        for batch in (allow, block):
            if not isinstance(batch, list) or any(not group_key(k) or k not in known for k in batch):
                raise ValueError('只能修改名册中的群聊，请刷新后重试。')
        if set(allow) & set(block):
            raise ValueError('同一群聊不能同时开启和关闭插话。')
        updated = set(previous)
        enabled, disabled = [], []
        for key in dict.fromkeys(allow):
            if not is_blocked(key, previous):
                continue
            platform, _, gid = key.split(':')
            if gid in previous and platforms != {platform}:
                raise ValueError('该群沿用跨平台的旧群号规则，请先在本机拆分为按平台设置。')
            updated.discard(key)
            updated.discard(gid)
            enabled.append(key)
        for key in dict.fromkeys(block):
            if not is_blocked(key, previous):
                updated.add(key)
                disabled.append(key)
        if updated != previous:
            self.writer(str(self.path), {'entries': sorted(updated)})
        return {'added': enabled, 'removed': disabled}


def install_humanizer_gate(plugin, blocked):
    """Keep the original scheduler and its private/explicit send behavior."""
    start = getattr(plugin, '_proactive_chat', None)
    abort = getattr(plugin, '_proactive_send_aborted', None)
    if not callable(start) or not callable(abort):
        return False
    if getattr(start, '_mon3tr_proactive_gate', False) is True:
        return True

    def prohibited(umo):
        # AstrBot's isolated session can still carry a sender_id_group_id session ID on OneBot.
        parts = umo.split(':', 2)
        if len(parts) != 3 or parts[1] != 'GroupMessage':
            return False
        key = f'{parts[0]}:GroupMessage:{parts[2].rsplit("_", 1)[-1]}'
        return blocked(key, extra_key=umo)

    async def gated_start(umo, *args, **kwargs):
        if prohibited(umo):
            return False
        return await start(umo, *args, **kwargs)

    def gated_abort(umo, *args, **kwargs):
        return prohibited(umo) or abort(umo, *args, **kwargs)

    gated_start._mon3tr_proactive_gate = True
    plugin._proactive_chat = gated_start
    plugin._proactive_send_aborted = gated_abort
    return True
