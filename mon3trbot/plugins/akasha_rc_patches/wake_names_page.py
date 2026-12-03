"""Panel editing for the running WeRC group wake-name policy."""

import hashlib
import json

from astrbot.api.web import json_response, request
from astrbot.core import DEMO_MODE
from astrbot.core.workspace import API_KEY_USERNAME_PREFIX

from .group_reply import DEFAULT_GROUP_REPLY_MODE, configured_wake_names, validate_wake_names
from .whitelist_page import persist_list

ROUTE = "/akasha_rc_patches/wake-names"
NAMES_KEY = "group_reply_names"


class WakeNamesPage:
    def __init__(self, context, config):
        self.context = context
        self.config = config

    def register(self):
        self.context.register_web_api(ROUTE, self.read, ["GET"], "唤醒称呼")
        self.context.register_web_api(ROUTE, self.write, ["POST"], "唤醒称呼")

    def unregister(self):
        routes = self.context.registered_web_apis
        routes[:] = [r for r in routes if getattr(r[1], "__self__", None) is not self]

    def snapshot(self):
        names = configured_wake_names(self.config)
        return {
            "names": names,
            "revision": hashlib.sha256(json.dumps(names).encode()).hexdigest(),
            "mode": self.config.get("group_reply_mode", DEFAULT_GROUP_REPLY_MODE),
            "scoped": bool(self.config.get("group_reply_sessions")),
        }

    @staticmethod
    def panel_user():
        return request.username and not request.username.startswith(API_KEY_USERNAME_PREFIX)

    async def read(self):
        if not self.panel_user():
            return json_response({"message": "请使用面板账号登录。"}, status_code=403)
        return json_response(self.snapshot())

    async def write(self):
        if not self.panel_user() or DEMO_MODE:
            return json_response({"message": "当前账号或模式不能修改配置。"}, status_code=403)
        try:
            body = await request.json()
            before = self.snapshot()
            if not isinstance(body, dict) or body.get("revision") != before["revision"]:
                raise ValueError("称呼已变化，请重新读取后再编辑。")
            names = validate_wake_names(body.get("names"))
            if names != before["names"]:
                persist_list(self.config, self.config, NAMES_KEY, names)
            return json_response(self.snapshot())
        except ValueError as exc:
            return json_response({"status": "error", "message": str(exc)})
        except OSError:
            return json_response({"status": "error", "message": "无法写入插件配置，未应用更改。"})
