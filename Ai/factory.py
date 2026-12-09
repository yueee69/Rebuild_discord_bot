"""外部選擇 AI 的唯一入口：get_client("claude") / get_client("gpt")。"""
from dotenv import load_dotenv

from .base import AiError
from .client import AiClient

_clients: dict[str, AiClient] = {}


def _build_provider(name: str):
    # 延遲載入：只用到哪家才需要哪家的套件與金鑰
    if name == "claude":
        from .providers.claude_provider import ClaudeProvider
        return ClaudeProvider()
    if name == "gpt":
        from .providers.openai_provider import OpenAIProvider
        return OpenAIProvider()
    raise AiError(f"未知的 AI provider：{name}")


def get_client(name: str) -> AiClient:
    if name not in _clients:
        load_dotenv()
        _clients[name] = AiClient(_build_provider(name))
    return _clients[name]
