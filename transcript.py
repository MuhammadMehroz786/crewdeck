"""Read a Claude Code conversation file (~/.claude/projects/*/<id>.jsonl) as chat messages."""
import json
import os
import threading


def _text(content):
    if isinstance(content, str):
        return [("text", content)]
    out = []
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and isinstance(b.get("text"), str):
            out.append(("text", b["text"]))
        elif b.get("type") == "tool_use":
            inp = b.get("input") or {}
            what = inp.get("description") or inp.get("command") or inp.get("file_path") or inp.get("pattern") or ""
            out.append(("tool", f"{b.get('name')}: {str(what)[:160]}".rstrip(": ")))
    return out


def messages(path, limit=200, tail_bytes=3_000_000):
    if not path:
        return []
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
                f.readline()  # drop the partial first line
            raw = f.read().decode("utf-8", "ignore")
    except OSError:
        return []
    out = []
    for line in raw.splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") not in ("user", "assistant"):
            continue
        if d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
            continue
        msg = d.get("message")
        for kind, text in _text(msg.get("content") if isinstance(msg, dict) else None):
            text = text.strip()
            if not text or (d["type"] == "user" and text.startswith("<")):
                continue
            role = "tool" if kind == "tool" else d["type"]
            out.append({"role": role, "text": text, "ts": d.get("timestamp", "")})
    return out[-limit:]


_titles = {}


def title(path):
    """The conversation's latest auto or custom title, cached by file size."""
    if not path:
        return None
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    cached = _titles.get(path)
    if cached and cached[0] == size:
        return cached[1]
    found, start = cached[1] if cached else None, cached[0] if cached else 0
    with open(path, "rb") as f:
        f.seek(start)
        for line in f:
            if b'-title"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                found = d.get("customTitle") or d.get("aiTitle") or found
    _titles[path] = (size, found)
    return found


# API list prices per million tokens (input, output, cache read), checked 2026-11-26.
# Cache writes cost 1.25x input for 5 minutes and 2x input for 1 hour. Haiku's cache-read price is an estimate.
PRICES = {"fable": (8.00, 40.00, 0.20), "opus": (4.00, 20.00, 0.20), "sonnet": (2.00, 10.00, 0.10), "haiku": (0.10, 0.50, 0.01)}
CONTEXT = 1_000_000
_usage, _usage_lock = {}, threading.Lock()


def _price(model):
    return next((p for k, p in PRICES.items() if k in (model or "")), None)


def usage(path):
    """Tokens, API-equivalent cost and context use for one conversation file, read incrementally."""
    if not path:
        return None
    with _usage_lock:  # parallel page requests must not count the same lines twice
        try:
            return _usage_locked(path)
        except OSError:
            return None


def _usage_locked(path):
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    st = _usage.setdefault(path, {"offset": 0, "msgs": {}, "last": None})
    if size < st["offset"]:
        st.update(offset=0, msgs={}, last=None)
    with open(path, "rb") as f:
        f.seek(st["offset"])
        for line in f:
            if not line.endswith(b"\n"):
                break  # a line still being written; read it next time
            st["offset"] += len(line)
            if b'"usage"' not in line:
                continue
            try:
                d = json.loads(line)
                m = d["message"]
                u = m["usage"]
            except (ValueError, KeyError, TypeError):
                continue
            if d.get("type") != "assistant" or not isinstance(u, dict):
                continue
            st["msgs"][m.get("id") or len(st["msgs"])] = (m.get("model"), u)
            st["last"] = (m.get("model"), u)
    total = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "cost": 0.0, "unpriced": False}
    for model, u in st["msgs"].values():
        n = lambda k: int(u.get(k) or 0)
        cc = u.get("cache_creation") or {}
        w1 = int(cc.get("ephemeral_1h_input_tokens") or 0)
        w5 = n("cache_creation_input_tokens") - w1
        total["input"] += n("input_tokens"); total["output"] += n("output_tokens")
        total["cache_read"] += n("cache_read_input_tokens"); total["cache_write"] += w1 + w5
        p = _price(model)
        if not p:
            total["unpriced"] = True
            continue
        i, o, r = p
        total["cost"] += (n("input_tokens") * i + n("output_tokens") * o + n("cache_read_input_tokens") * r
                          + w5 * i * 1.25 + w1 * i * 2) / 1_000_000
    if st["last"]:
        model, u = st["last"]
        ctx = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        total.update(model=model, context_pct=round(100 * ctx / CONTEXT))
    total["cost"] = round(total["cost"], 4)
    return total
