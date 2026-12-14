"""驗證碼答案只存在伺服器端，按鈕的 custom_id 只帶一次性代號（nonce），避免答案被客戶端讀出。"""
import secrets
import time

TTL_SECONDS = 600
MAX_ENTRIES = 1000

_store: dict[str, tuple[str, float]] = {}


def put(password: str) -> str:
    _purge()
    nonce = secrets.token_hex(6)
    _store[nonce] = (password, time.monotonic() + TTL_SECONDS)
    return nonce


def pop(nonce: str) -> str | None:
    """取出並刪除答案（一次性）；不存在或已過期回傳 None。"""
    entry = _store.pop(nonce, None)
    if not entry or entry[1] < time.monotonic():
        return None
    return entry[0]


def _purge():
    now = time.monotonic()
    for key in [k for k, (_, expires) in _store.items() if expires < now]:
        del _store[key]
    while len(_store) >= MAX_ENTRIES:
        _store.pop(next(iter(_store)))
