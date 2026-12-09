from . import attachments, messages, user_info
from .registry import ToolRegistry


def build_default_registry() -> ToolRegistry:
    """目前全部是唯讀工具。新增有副作用的工具前，要先討論權限與確認機制。"""
    registry = ToolRegistry()
    for module in (messages, attachments, user_info):
        for tool in module.TOOLS:
            registry.register(tool)
    return registry
