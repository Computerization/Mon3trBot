"""Route group messages addressed elsewhere to AstrBot's passive history handler."""

import re
from functools import wraps

from astrbot.api import logger
from astrbot.api.message_components import At, AtAll
from astrbot.core.pipeline.process_stage.stage import ProcessStage
from astrbot.core.pipeline.waking_check.stage import WakingCheckStage
from astrbot.core.platform import MessageType
from astrbot.core.star.star_handler import EventType, star_handlers_registry

from .group_dialogue import wechat_group
from .group_reply import configured_wake_names, group_body, normalize

_QUIET_MENTION = "_mon3tr_quiet_group_mention"
_BUILTIN = "astrbot.builtin_stars.astrbot.main"
# WeChat terminates a rendered mention (including names with spaces) with U+2005.
# Don't normalize that space before inspecting it, or match ordinary email addresses.
_WECHAT_AT = re.compile(r"(?<![A-Za-z0-9_.+%\-@＠])[@＠]([^@＠\u2005\r\n]{1,80})\u2005")
_LEADING_AT = re.compile(r"^[@＠]([^\s@＠，、,:：。!?！？]{1,80})(?=$|[\s，、,:：。!?！？])")


def foreign_mention(event, config):
    if event.get_message_type() != MessageType.GROUP_MESSAGE:
        return None
    self_id = str(event.get_self_id())
    bot_names = set()
    for part in event.get_messages():
        if isinstance(part, AtAll) or (isinstance(part, At) and str(part.qq) != self_id):
            return "structured"
        if isinstance(part, At) and part.name:
            bot_names.add(normalize(part.name))

    if not wechat_group(event):
        return None
    # AstrBot may fail the name lookup and drop an At component. Check the original
    # OneBot segments as well; only inspect the live top-level message.
    raw = getattr(event.message_obj, "raw_message", None)
    segments = raw.get("message") if isinstance(raw, dict) else getattr(raw, "message", None)
    raw_text = []
    if isinstance(segments, list):
        for item in segments:
            data = item.get("data") if isinstance(item, dict) else None
            if not isinstance(data, dict):
                continue
            if item.get("type") == "at" and str(data.get("qq")) != self_id:
                return "structured"
            if item.get("type") == "text" and isinstance(data.get("text"), str):
                raw_text.append(data["text"])

    text, _ = group_body(event)
    # Raw text preserves a trailing U+2005 that the adapter strips.
    native_text = "\n".join(raw_text) if raw_text else text
    names = [match[1] for match in _WECHAT_AT.finditer(native_text)]
    # A bridge or client can use a normal space. Only infer this weaker form
    # from leading @ tokens, never from arbitrarily placed @ signs in prose.
    while match := (_WECHAT_AT.match(text) or _LEADING_AT.match(text)):
        names.append(match[1])
        text = text[match.end():].lstrip(" \t\u2005\xa0，、,:：")
    if names:
        bot_names.update(normalize(name) for name in configured_wake_names(config))
        if any(normalize(name) not in bot_names for name in names):
            return "wechat_text"
    return None


def install_group_mention_gate(config, forget_followup):
    """Skip wake/command routing for mentions to others, without losing group history."""
    wake = WakingCheckStage.process
    process = ProcessStage.process

    @wraps(wake)
    async def guarded_wake(stage, event):
        reason = foreign_mention(event, config)
        if not reason:
            return await wake(stage, event)
        if stage.ignore_bot_self_message and event.get_sender_id() == event.get_self_id():
            event.stop_event()
            return
        profile = stage.ctx.astrbot_config
        # Preserve AstrBot's role assignment for the normal whitelist stage.
        if (event.get_extra("_api_key_allow_admin_role") is not False
                and str(event.get_sender_id()) in profile["admins_id"]):
            event.role = "admin"
        plugins = profile.get("plugin_set", ["*"])
        event.plugins_name = None if plugins == ["*"] else plugins
        event.is_wake = True  # let the normal access checks run
        event.is_at_or_wake_command = False
        event.set_extra(_QUIET_MENTION, reason)

    @wraps(process)
    async def guarded_process(stage, event):
        reason = event.get_extra(_QUIET_MENTION)
        if not reason:
            async for result in process(stage, event):
                yield result
            return
        forget_followup(event)
        # Access checks have passed. No command, session waiter, proactive reply
        # handler, or model may consume this event. The original chain is kept.
        handlers = star_handlers_registry.get_handlers_by_event_type(
            EventType.AdapterMessageEvent, plugins_name=event.plugins_name,
        )
        history = [h for h in handlers if h.handler_module_path == _BUILTIN
                   and h.handler_name == "persist_group_message"]
        if history:
            event.set_extra("activated_handlers", history)
            async for _ in stage.star_request_sub_stage.process(event):
                pass
        logger.debug("[Mon3trBot群回复] 略过发给别人的消息：%s", reason)
        event.stop_event()

    WakingCheckStage.process = guarded_wake
    ProcessStage.process = guarded_process

    def restore():
        if WakingCheckStage.process is guarded_wake:
            WakingCheckStage.process = wake
        if ProcessStage.process is guarded_process:
            ProcessStage.process = process

    return restore
