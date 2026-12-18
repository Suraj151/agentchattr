"""Read only bounded local CLI telemetry. Never expose transcript contents."""
import hashlib
import json
import os
import re
import time
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path


def _rows(data):
    for line in data.splitlines():
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict) and isinstance(row.get("payload"), dict):
            yield row["type"] if "type" in row else "", row["payload"]


@lru_cache(maxsize=256)
def _identity(path, inode):
    with path.open("rb") as stream:
        kind, meta = next(_rows(stream.readline(256 * 1024)), ("", {}))
    if kind != "session_meta" or not meta.get("cwd") or not meta.get("id"):
        return None
    parent = meta.get("parent_thread_id")
    if not parent and meta.get("source") != "cli":
        return None
    return Path(meta["cwd"]).resolve(), meta["id"], parent, meta.get("agent_path", "")


def _label(raw):
    return raw if isinstance(raw, str) and re.fullmatch(r"[\w./:-]{1,80}", raw) else ""


def _limits(result, limits):
    """Only report the Codex quota. Separate quota buckets can share a duration."""
    if not isinstance(limits, dict) or limits.get("limit_id") not in (None, "codex"):
        return
    for slot in ("primary", "secondary"):
        window = limits.get(slot)
        if not isinstance(window, dict):
            continue
        duration = window.get("window_minutes")
        if duration == 10080:
            value_key, reset_key = "weekly_left", "reset"
        elif duration == 300:
            value_key, reset_key = "session_left", "session_reset"
        else:
            continue
        used = window.get("used_percent")
        reset = window.get("resets_at")
        if type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        if reset is not None and (type(reset) is not int or not 0 < reset < 10**11):
            continue
        result[value_key] = 100 - used
        result[reset_key] = reset


@lru_cache(maxsize=128)
def _summary(path, stamp, size):
    result = {"state": "unknown", "updated": stamp / 1e9}
    with path.open("rb") as stream:
        stream.seek(max(0, size - 512 * 1024))
        for kind, p in _rows(stream.read(512 * 1024)):
            event = p.get("type")
            if kind == "turn_context":
                # Distinguish a new turn even when the user kept the same permissions.
                if isinstance(p.get("turn_id"), str):
                    result["permission_turn"] = hashlib.sha256(p["turn_id"].encode()).hexdigest()[:16]
                result["model"] = _label(p.get("model"))
                result["permissions"] = " · ".join(filter(None, (
                    _label((p.get("sandbox_policy") or {}).get("type")),
                    _label(p.get("approval_policy")))))
            elif kind == "event_msg" and event == "error":
                code = p.get("codex_error_info")
                if isinstance(code, dict):
                    code = next(iter(code), "")
                message = str(p.get("message", ""))[:200]
                if code in ("usage_limit_exceeded", "usageLimitExceeded", "rate_limit_exceeded") or re.search(
                        r"(?i)^(?:you.ve hit your usage limit|usage limit reached|rate limit exceeded)", message):
                    result["state"] = "limited"
                elif code in ("context_window_exceeded", "contextWindowExceeded"):
                    result["state"] = "context_full"
                elif code in ("unauthorized", "authentication_failed"):
                    result["state"] = "signin"
                else:
                    result["state"] = "failed"
            elif kind == "event_msg" and event in ("task_complete", "turn_aborted"):
                if result["state"] in ("limited", "context_full", "signin", "failed"):
                    continue
                result["state"] = "idle"
            elif kind == "event_msg" and event == "task_started":
                result["state"] = "working"
            elif kind == "response_item":
                if event in ("function_call", "custom_tool_call"):
                    result["state"] = "tool"
                    name = _label(p.get("name"))
                    if name:
                        result["tool"] = {"exec": "tools", "exec_command": "shell", "wait": "background task"}.get(name, name)
                elif event in ("function_call_output", "custom_tool_call_output", "reasoning"):
                    result["state"] = "working"
            elif kind == "event_msg" and event == "token_count":
                info = p.get("info") if isinstance(p.get("info"), dict) else {}
                last = info.get("last_token_usage")
                tokens = last.get("total_tokens") if isinstance(last, dict) else None
                capacity = info.get("model_context_window")
                if type(tokens) is int and tokens >= 0:
                    result["tokens"] = tokens
                if type(capacity) is int and capacity > 0:
                    result["capacity"] = capacity
                _limits(result, p.get("rate_limits"))
    return result


def _read(path):
    stat = path.stat()
    report = _summary(path, stat.st_mtime_ns, stat.st_size).copy()
    if time.time() - report["updated"] > 300 and report["state"] in ("working", "tool"):
        report["state"] = "unknown"
    for key, reset in (("weekly_left", "reset"), ("session_left", "session_reset")):
        if report.get(reset) and report[reset] <= time.time():
            if report.get(key) == 0 and report["state"] == "limited":
                report["state"] = "unknown"
            report.pop(key, None)
            report.pop(reset, None)
    return report


def snapshot(cwd: Path) -> dict:
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    files = []
    for days in range(3):
        folder = root / (date.today() - timedelta(days=days)).strftime("%Y/%m/%d")
        files.extend(folder.glob("rollout-*.jsonl"))
    matches = []
    for path in sorted(files, reverse=True)[:96]:
        if path.is_symlink() or not path.is_file():
            continue
        try:
            meta = _identity(path, path.stat().st_ino)
            if meta and meta[0] == cwd:
                matches.append((path, *meta[1:]))
        except (OSError, ValueError, TypeError):
            continue
    roots = [item for item in matches if not item[2]]
    if not roots:
        return {}
    path, session, _, _ = max(roots, key=lambda item: item[0].stat().st_mtime_ns)
    report = _read(path)
    # Long turns can move the last permission record out of the tail.
    if not report.get("permissions"):
        with path.open("rb") as source:
            for kind, p in _rows(source.read(512 * 1024)):
                if kind == "turn_context":
                    report.setdefault("model", _label(p.get("model")))
                    sandbox = _label((p.get("sandbox_policy") or {}).get("type"))
                    approval = _label(p.get("approval_policy"))
                    if sandbox or approval:
                        report["permissions"] = " · ".join(filter(None, (sandbox, approval))) + " (at start)"
                    break
    report["children"] = []
    for child, _, parent, label in matches:
        if parent == session:
            data = _read(child)
            report["children"].append({"name": _label(label) or "Worker",
                                       "state": data["state"], "updated": data["updated"]})
    return report
