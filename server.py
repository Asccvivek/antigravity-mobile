#!/usr/bin/env python3
"""
Antigravity Mobile Server
A secure, responsive mobile command center and live task monitor for Google Antigravity.
Copyright (c) 2026 Vivek Debnath. All rights reserved.
Zero external dependencies required (uses Python standard library).
"""

import base64
import concurrent.futures
import gc
import glob
import gzip
import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
import uuid
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

# -----------------------------------------------------------------------------
# Configuration & Environment
# -----------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def load_or_init_env_file():
    env_path = os.path.join(BASE_DIR, ".env")
    created_new = False
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        os.environ.setdefault(k.strip(), v.strip())
        except Exception as e:
            sys.stderr.write(f"Warning: Could not read .env: {e}\n")
    else:
        # First-run bootstrap: generate unique private credentials for this installation
        gen_pin = f"{secrets.randbelow(900000) + 100000}"
        gen_token = secrets.token_hex(16)
        gen_secret = secrets.token_hex(32)
        env_content = (
            "# Antigravity Mobile Configuration (auto-generated on first run)\n"
            "AGY_PORT=8080\n"
            f"AGY_PIN={gen_pin}\n"
            f"AGY_AUTH_TOKEN={gen_token}\n"
            f"AGY_SERVER_SECRET={gen_secret}\n"
        )
        try:
            with open(env_path, "w", encoding="utf-8") as f:
                f.write(env_content)
            os.chmod(env_path, 0o600)
            os.environ["AGY_PIN"] = gen_pin
            os.environ["AGY_AUTH_TOKEN"] = gen_token
            os.environ["AGY_SERVER_SECRET"] = gen_secret
            created_new = True
        except Exception as e:
            sys.stderr.write(f"Warning: Could not write initial .env: {e}\n")
    return created_new

ENV_JUST_CREATED = load_or_init_env_file()

PORT = int(os.environ.get("AGY_PORT", "8080"))
AUTH_TOKEN = os.environ.get("AGY_AUTH_TOKEN", "")
if not AUTH_TOKEN or AUTH_TOKEN == "change-me-to-a-random-token-before-running":
    AUTH_TOKEN = secrets.token_hex(16)

PIN_CODE = os.environ.get("AGY_PIN", "")
if not PIN_CODE:
    PIN_CODE = f"{secrets.randbelow(900000) + 100000}"

SERVER_SECRET = os.environ.get("AGY_SERVER_SECRET", "")
if not SERVER_SECRET:
    SERVER_SECRET = secrets.token_hex(32)

HOME_DIR = os.path.expanduser("~")
BRAIN_DIR = os.environ.get("AGY_BRAIN_DIR", os.path.join(HOME_DIR, ".gemini/antigravity/brain"))
CONFIG_DIR = os.environ.get("AGY_CONFIG_DIR", os.path.join(HOME_DIR, ".gemini/config"))
DB_PATH = os.environ.get("AGY_DB_PATH", os.path.join(HOME_DIR, ".gemini/antigravity/conversation_summaries.db"))
CONFIG_PROJECTS_DIR = os.path.join(CONFIG_DIR, "projects")
AGENTAPI_BIN = os.path.join(HOME_DIR, ".gemini/antigravity/bin/agentapi")

VAPID_PUBLIC_KEY = os.environ.get("VAPID_PUBLIC_KEY", "")
_default_vapid = os.path.join(BASE_DIR, "vapid_private.pem")
if not os.path.exists(_default_vapid):
    _alt_vapid = os.path.expanduser("~/.gemini/antigravity/vapid_private.pem")
    if os.path.exists(_alt_vapid):
        _default_vapid = _alt_vapid
VAPID_PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", _default_vapid)
VAPID_ADMIN_EMAIL = os.environ.get("VAPID_ADMIN_EMAIL", "mailto:admin@antigravity.local")

SUBSCRIPTIONS_FILE = os.path.join(BASE_DIR, "web_push_subscriptions.json")
PHONE_CONFIG_FILE = os.path.join(BASE_DIR, "phone_push_config.json")
TASK_QUEUE_FILE = os.path.join(BASE_DIR, "task_queues.json")
UPLOADS_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOADS_DIR, exist_ok=True)

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
ALLOWED_ROOTS = [
    os.path.realpath(BRAIN_DIR),
    os.path.realpath(CONFIG_DIR),
    os.path.realpath(BASE_DIR),
]

BLOCKED_PATH_PATTERNS = [
    re.compile(r"(^|[/\\])\.ssh([/\\]|$)"),
    re.compile(r"(^|[/\\])\.gnupg([/\\]|$)"),
    re.compile(r"(^|[/\\])\.aws([/\\]|$)"),
    re.compile(r"(^|[/\\])\.bash_history$"),
    re.compile(r"(^|[/\\])\.zsh_history$"),
    re.compile(r"(^|[/\\])\.env($|\.)"),
    re.compile(r"^/etc(/|$)"),
    re.compile(r"^/private/etc(/|$)"),
    re.compile(r"^/var(/|$)"),
    re.compile(r"^/proc(/|$)")
]

# -----------------------------------------------------------------------------
# Authentication Helpers
# -----------------------------------------------------------------------------
def generate_session_cookie(pin_or_token):
    timestamp = str(int(time.time()))
    data = f"{pin_or_token}:{timestamp}"
    signature = hmac.new(SERVER_SECRET.encode("utf-8"), data.encode("utf-8"), hashlib.sha256).hexdigest()
    raw = f"{data}:{signature}"
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("utf-8")

def verify_session_cookie(cookie_val):
    if not cookie_val:
        return False
    try:
        raw = base64.urlsafe_b64decode(cookie_val.encode("utf-8")).decode("utf-8")
        parts = raw.split(":")
        if len(parts) != 3:
            return False
        pin_or_token, ts_str, signature = parts
        ts = int(ts_str)
        if time.time() - ts > (30 * 86400):
            return False
        expected_sig = hmac.new(SERVER_SECRET.encode("utf-8"), f"{pin_or_token}:{ts_str}".encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected_sig):
            return False
        return (pin_or_token == PIN_CODE or pin_or_token == AUTH_TOKEN)
    except Exception:
        return False

# -----------------------------------------------------------------------------
# Language Server Discovery & Connect-RPC
# -----------------------------------------------------------------------------
LS_CREDS_CACHE = None
LS_CREDS_TIME = 0

def get_live_language_server_info():
    global LS_CREDS_CACHE, LS_CREDS_TIME
    now = time.time()
    if LS_CREDS_CACHE and (now - LS_CREDS_TIME) < 2.0:
        return LS_CREDS_CACHE

    daemon_files = glob.glob(os.path.join(HOME_DIR, ".gemini/antigravity/daemon/hub_*.json"))
    if not daemon_files:
        return None, None, ""

    daemon_files.sort(key=os.path.getmtime, reverse=True)
    for df in daemon_files:
        try:
            with open(df, "r", encoding="utf-8") as f:
                ddata = json.load(f)
            port = ddata.get("httpPort")
            token = ddata.get("csrfToken")
            ls_ver = ddata.get("lsVersion", "")
            pid = ddata.get("pid")
            if not port or not token:
                continue
            if pid:
                try:
                    os.kill(int(pid), 0)
                except OSError:
                    continue
            LS_CREDS_CACHE = (port, token, ls_ver)
            LS_CREDS_TIME = now
            return port, token, ls_ver
        except Exception:
            continue
    return None, None, ""

def call_language_server_rpc(service_method, payload_dict, timeout=6):
    port, token, _ = get_live_language_server_info()
    if not port or not token:
        return None, "Language Server daemon not detected"

    url = f"http://127.0.0.1:{port}/{service_method}"
    body = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-codeium-csrf-token": token
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return {}, None
            return json.loads(raw.decode("utf-8")), None
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        return None, f"HTTP {e.code}: {err_msg}"
    except Exception as e:
        return None, str(e)

# -----------------------------------------------------------------------------
# Model Catalog & Quota Caches
# -----------------------------------------------------------------------------
MODELS_CACHE = None
MODELS_CACHE_TIME = 0

def get_live_models_data(force=False):
    global MODELS_CACHE, MODELS_CACHE_TIME
    now = time.time()
    if not force and MODELS_CACHE and (now - MODELS_CACHE_TIME) < 30:
        return MODELS_CACHE

    raw, err = call_language_server_rpc("exa.language_server_pb.LanguageServerService/GetUserStatus", {}, timeout=4)
    models = []
    default_model = "MODEL_PLACEHOLDER_M525"
    _, _, ls_ver = get_live_language_server_info()
    account_summary = {}

    if raw:
        us = raw.get("userStatus", {})
        ps = us.get("planStatus", {})
        pi = ps.get("planInfo", {})
        ut = us.get("userTier", {})
        account_summary = {
            "name": us.get("name") or "",
            "email": us.get("email") or "",
            "planName": pi.get("planName") or "",
            "teamsTier": pi.get("teamsTier") or "",
            "tierName": ut.get("name") or pi.get("planName") or "Standard",
            "availablePromptCredits": ps.get("availablePromptCredits", 0),
            "monthlyPromptCredits": pi.get("monthlyPromptCredits", 0),
            "availableFlowCredits": ps.get("availableFlowCredits", 0),
            "monthlyFlowCredits": pi.get("monthlyFlowCredits", 0),
            "browserEnabled": bool(pi.get("browserEnabled", False)),
            "webSearchEnabled": bool(pi.get("cascadeWebSearchEnabled", False)),
            "knowledgeBaseEnabled": bool(pi.get("knowledgeBaseEnabled", False)),
            "canAutoRunCommands": bool(pi.get("cascadeCanAutoRunCommands", False)),
            "upgradeUrl": ut.get("upgradeSubscriptionUri") or "",
        }
        cm = us.get("cascadeModelConfigData", {})
        ovr = cm.get("defaultOverrideModelConfig", {}).get("modelOrAlias", {}).get("model")
        if ovr:
            default_model = ovr
        for m in cm.get("clientModelConfigs", []):
            m_id = m.get("modelOrAlias", {}).get("model") or ""
            label = m.get("label") or m_id
            tag = m.get("tagTitle") or ""
            desc = m.get("tagDescription") or ""
            q_info = m.get("quotaInfo") or {}
            available = (tag.lower() != "unavailable") and not bool(m.get("disabled"))
            if m_id:
                models.append({
                    "model": m_id,
                    "label": label,
                    "tagTitle": tag,
                    "tagDescription": desc,
                    "available": available,
                    "disabled": bool(m.get("disabled")),
                    "remainingFraction": q_info.get("remainingFraction"),
                    "resetTime": q_info.get("resetTime")
                })

    if not models:
        models = [
            {"model": "MODEL_PLACEHOLDER_M525", "label": "Gemini 4 Hydrogen (High)", "tagTitle": "New", "available": True},
            {"model": "MODEL_PLACEHOLDER_M528", "label": "Gemini 4 Hydrogen (XHigh)", "tagTitle": "New", "available": True},
            {"model": "MODEL_PLACEHOLDER_M526", "label": "Gemini 4 Hydrogen (Medium)", "tagTitle": "New", "available": True},
            {"model": "MODEL_PLACEHOLDER_M527", "label": "Gemini 4 Hydrogen (Low)", "tagTitle": "New", "available": True},
            {"model": "MODEL_PLACEHOLDER_M318", "label": "Gemini 3.8 Flash (High)", "tagTitle": "Stable", "available": True},
        ]

    res = {
        "ls_version": ls_ver or "2.35.1",
        "default_model": default_model,
        "models": models,
        "account": account_summary,
        "synced_at": int(now)
    }
    MODELS_CACHE = res
    MODELS_CACHE_TIME = now
    return res

# -----------------------------------------------------------------------------
# SQLite Caches & Trajectory Statuses
# -----------------------------------------------------------------------------
LS_TRAJ_CACHE = {}
LS_TRAJ_META_CACHE = {}
LS_TRAJ_CACHE_TIME = 0
LS_TRAJ_LOCK = threading.Lock()

def get_ls_trajectory_statuses():
    global LS_TRAJ_CACHE, LS_TRAJ_META_CACHE, LS_TRAJ_CACHE_TIME
    now = time.time()
    with LS_TRAJ_LOCK:
        if LS_TRAJ_CACHE and (now - LS_TRAJ_CACHE_TIME) < 1.0:
            return LS_TRAJ_CACHE
    result = {}
    meta = {}
    raw, _ = call_language_server_rpc("exa.language_server_pb.LanguageServerService/GetAllCascadeTrajectories", {}, timeout=1.5)
    if raw and "trajectorySummaries" in raw:
        for cid, info in raw.get("trajectorySummaries", {}).items():
            result[cid] = info.get("status", "")
            meta[cid] = {
                "stepCount": int(info.get("stepCount") or 0),
                "trajectoryId": info.get("trajectoryId") or "",
            }
    with LS_TRAJ_LOCK:
        if result:
            LS_TRAJ_CACHE = result
            LS_TRAJ_META_CACHE = meta
            LS_TRAJ_CACHE_TIME = now
        return LS_TRAJ_CACHE if not result else result

def _get_tail_trajectory_steps(cid, tail_count=8):
    """Fetch only the trailing steps of a trajectory (~30KB) instead of the entire 60MB+ history."""
    with LS_TRAJ_LOCK:
        meta = LS_TRAJ_META_CACHE.get(cid, {})
    step_count = int(meta.get("stepCount") or 0)
    traj_id = meta.get("trajectoryId") or ""
    offset = max(0, step_count - tail_count) if step_count > 0 else 0

    raw, _ = call_language_server_rpc(
        "exa.language_server_pb.LanguageServerService/GetCascadeTrajectorySteps",
        {"cascade_id": cid, "step_offset": offset},
        timeout=1.5,
    )
    if raw and isinstance(raw.get("steps"), list):
        return raw["steps"], offset, traj_id

    if step_count <= 20:
        traj_data, _ = call_language_server_rpc(
            "exa.language_server_pb.LanguageServerService/GetCascadeTrajectory",
            {"cascade_id": cid},
            timeout=1.5,
        )
        if traj_data:
            traj = traj_data.get("trajectory", {})
            return traj.get("steps", []), 0, traj.get("trajectoryId") or traj_id
    return [], 0, traj_id

def clean_user_input_text(content):
    if not content:
        return ""
    raw = content
    for tag in ("ADDITIONAL_METADATA", "USER_SETTINGS_CHANGE", "EPHEMERAL_MESSAGE", "SYSTEM_MESSAGE"):
        raw = re.sub(rf"<{tag}>[\s\S]*?</{tag}>", "", raw)
    m_req = re.search(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", raw)
    if m_req:
        clean = m_req.group(1).strip()
    else:
        clean = re.sub(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|EPHEMERAL_MESSAGE|SYSTEM_MESSAGE)>", "", raw).strip()
    clean = re.sub(r"\n*The current local time is:\s*[^\n]+\.?", "", clean).strip()
    return clean

def get_session_db_rows():
    if not os.path.exists(DB_PATH):
        return []
    try:
        conn = sqlite3.connect(DB_PATH, timeout=3)
        c = conn.cursor()
        c.execute("""
            SELECT conversation_id, parent_conversation_id, title, agent_name, project_id, last_modified_time, status, not_fully_idle
            FROM conversation_summaries
            ORDER BY last_modified_time DESC
        """)
        rows = c.fetchall()
        conn.close()
        return rows
    except Exception:
        return []

def has_running_descendant(cid, rows=None, ls_statuses=None):
    if not cid:
        return False
    if ls_statuses is None:
        ls_statuses = get_ls_trajectory_statuses()
    if ls_statuses.get(cid) == "CASCADE_RUN_STATUS_RUNNING":
        return True
    if rows is None:
        rows = get_session_db_rows()
    by_id = {}
    children = {}
    for row_cid, parent_cid, title, aname, pid, mtime, status, not_fully_idle in rows:
        by_id[row_cid] = (status, not_fully_idle)
        if parent_cid:
            children.setdefault(parent_cid, []).append(row_cid)

    row_state = by_id.get(cid)
    if row_state and (row_state[0] == "CASCADE_RUN_STATUS_RUNNING" or row_state[1] == 1):
        return True

    stack = list(children.get(cid, []))
    visited = set()
    while stack:
        sub_cid = stack.pop()
        if sub_cid in visited:
            continue
        visited.add(sub_cid)
        if ls_statuses.get(sub_cid) == "CASCADE_RUN_STATUS_RUNNING":
            return True
        sub_state = by_id.get(sub_cid)
        if sub_state and (sub_state[0] == "CASCADE_RUN_STATUS_RUNNING" or sub_state[1] == 1):
            return True
    return False

# -----------------------------------------------------------------------------
# Task Queues & Dispatch Tracking
# -----------------------------------------------------------------------------
SESSION_QUEUE_LOCK = threading.Lock()

def load_task_queue():
    if os.path.exists(TASK_QUEUE_FILE):
        try:
            with open(TASK_QUEUE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def save_task_queue(queues):
    try:
        with open(TASK_QUEUE_FILE, "w", encoding="utf-8") as f:
            json.dump(queues, f, indent=2)
    except Exception:
        pass

SESSION_TASK_QUEUES = load_task_queue()
LAST_DISPATCH_TIME = {}

def is_session_busy(cid, rows=None, ls_statuses=None):
    if not cid:
        return False
    if time.time() - LAST_DISPATCH_TIME.get(cid, 0) < 6:
        return True
    if has_running_descendant(cid, rows=rows, ls_statuses=ls_statuses):
        return True
    tpath = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")
    if os.path.exists(tpath):
        try:
            if time.time() - os.path.getmtime(tpath) < 5:
                return True
        except Exception:
            pass
    return False

def _extract_subagent_last_action(cid):
    tpath = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")
    if not os.path.exists(tpath):
        return ""
    try:
        with open(tpath, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            seek_pos = max(0, size - 12000)
            f.seek(seek_pos)
            lines = f.read().decode("utf-8", errors="ignore").splitlines()
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                d = json.loads(line)
                if d.get("source") == "MODEL" and d.get("tool_calls"):
                    tc = d["tool_calls"][-1]
                    tname = tc.get("name") or tc.get("tool_name", "tool")
                    args = tc.get("args", {})
                    summ = args.get("toolSummary") or args.get("CommandLine") or args.get("Path") or tname
                    if isinstance(summ, str):
                        summ = summ.strip("\"'")
                    return f"{tname}: {summ}"[:100]
                if d.get("thinking"):
                    return f"Thinking: {d['thinking'][:80]}..."
            except Exception:
                continue
    except Exception:
        pass
    return ""

def get_subagents_for_session(parent_cid, recursive=True, rows=None, ls_statuses=None):
    if not parent_cid:
        return []
    if rows is None:
        rows = get_session_db_rows()
    if ls_statuses is None:
        ls_statuses = get_ls_trajectory_statuses()

    children_map = {}
    info_map = {}
    for cid, p_id, title, aname, pid, mtime, status, not_fully_idle in rows:
        info_map[cid] = {
            "id": cid,
            "parent_id": p_id,
            "title": title or "Subagent",
            "agent_name": aname or "Subagent",
            "status": "RUNNING" if (ls_statuses.get(cid) == "CASCADE_RUN_STATUS_RUNNING" or status == "CASCADE_RUN_STATUS_RUNNING" or not_fully_idle == 1) else "IDLE",
            "last_action": _extract_subagent_last_action(cid) if (ls_statuses.get(cid) == "CASCADE_RUN_STATUS_RUNNING" or not_fully_idle == 1) else ""
        }
        if p_id:
            children_map.setdefault(p_id, []).append(cid)

    result = []
    stack = [(c, 1) for c in children_map.get(parent_cid, [])]
    visited = set()
    while stack:
        cid, depth = stack.pop(0)
        if cid in visited:
            continue
        visited.add(cid)
        item = info_map.get(cid, {"id": cid, "status": "IDLE", "agent_name": "Subagent", "title": "Subagent", "last_action": ""})
        item["depth"] = depth
        result.append(item)
        if recursive and cid in children_map:
            for sub_child in reversed(children_map[cid]):
                stack.insert(0, (sub_child, depth + 1))
    return result

# -----------------------------------------------------------------------------
# Conversation Parsing & Trajectory Approval Detection
# -----------------------------------------------------------------------------
TRANSCRIPT_CACHE = {}
TRANSCRIPT_CACHE_LOCK = threading.Lock()

def get_clean_conversation(cid, client_etag=None, max_bytes=1500000):
    if not cid:
        return {"turns": [], "is_working": False, "last_action": "", "etag": "empty", "queued_tasks": [], "subagents": []}

    all_rows = get_session_db_rows()
    ls_statuses = get_ls_trajectory_statuses()
    is_working = is_session_busy(cid, rows=all_rows, ls_statuses=ls_statuses)
    all_subs = get_subagents_for_session(cid, recursive=True, rows=all_rows, ls_statuses=ls_statuses)
    active_subs = [s for s in all_subs if s.get("status") == "RUNNING"]

    with SESSION_QUEUE_LOCK:
        queued_tasks = list(SESSION_TASK_QUEUES.get(cid, []))

    sub_sig = "|".join(f"{s['id'][:8]}:{s['status']}:{s['last_action'][:40]}" for s in active_subs[:5])
    sub_crc = hashlib.md5(sub_sig.encode("utf-8")).hexdigest()[:8]

    pending_interaction = None
    if is_working or ls_statuses.get(cid) == "CASCADE_RUN_STATUS_RUNNING":
        steps, step_offset, traj_id = _get_tail_trajectory_steps(cid)
        if steps:
            last_step = steps[-1]
            step_status = last_step.get("status")
            req_int = last_step.get("requestedInteraction")
            if step_status == "CORTEX_STEP_STATUS_WAITING" or req_int:
                step_idx = step_offset + len(steps) - 1
                traj_id = traj_id or last_step.get("trajectoryId") or ""
                int_type = "run_command"
                cmd_val = ""
                desc = ""
                q_options = []
                q_multi = False

                if req_int and isinstance(req_int, dict):
                    if "runCommand" in req_int:
                        int_type = "run_command"
                        cmd_val = req_int["runCommand"].get("commandLine") or req_int["runCommand"].get("proposedCommandLine", "")
                    elif "filePermission" in req_int:
                        int_type = "file_permission"
                        cmd_val = req_int["filePermission"].get("path", "")
                    elif "permission" in req_int:
                        int_type = "permission"
                        cmd_val = req_int["permission"].get("description", "")
                    elif "askQuestion" in req_int or "question" in req_int:
                        int_type = "ask_question"
                        q_info = req_int.get("askQuestion") or req_int.get("question")
                        if isinstance(q_info, dict):
                            desc = q_info.get("question") or q_info.get("text", "")
                            q_options = q_info.get("options", [])
                            q_multi = bool(q_info.get("isMultiSelect") or q_info.get("is_multi_select"))
                elif "generic" in last_step:
                    desc = str(last_step.get("generic"))[:200]

                # Check transcript for recent ask_question tool call
                tpath_check = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")
                if os.path.exists(tpath_check):
                    try:
                        with open(tpath_check, "rb") as tf:
                            tf.seek(0, 2)
                            sz = tf.tell()
                            tf.seek(max(0, sz - 10000))
                            tlines = tf.read().decode("utf-8", errors="ignore").splitlines()
                        for tl in reversed(tlines):
                            if not tl.strip():
                                continue
                            td = json.loads(tl)
                            if td.get("source") == "MODEL" and td.get("tool_calls"):
                                for tc in td["tool_calls"]:
                                    if tc.get("name") == "ask_question" or tc.get("tool_name") == "ask_question":
                                        int_type = "ask_question"
                                        t_args = tc.get("args", {})
                                        qs = t_args.get("questions")
                                        if isinstance(qs, str):
                                            qs = json.loads(qs)
                                        if isinstance(qs, list) and qs:
                                            first_q = qs[0]
                                            desc = first_q.get("question", "")
                                            q_options = first_q.get("options", [])
                                            q_multi = bool(first_q.get("is_multi_select", False))
                                        break
                                if int_type == "ask_question":
                                    break
                    except Exception:
                        pass

                pending_interaction = {
                    "step_index": step_idx,
                    "trajectory_id": traj_id,
                    "type": int_type,
                    "command": cmd_val,
                    "description": desc or cmd_val,
                    "options": q_options,
                    "is_multi_select": q_multi,
                    "created_at": time.time()
                }

    tpath = os.path.join(BRAIN_DIR, cid, ".system_generated/logs/transcript.jsonl")
    if not os.path.exists(tpath):
        current_etag = f"{cid}_nofile_{1 if is_working else 0}_{len(queued_tasks)}_{sub_crc}_{1 if pending_interaction else 0}"
        if client_etag and client_etag == current_etag:
            return {"unchanged": True, "etag": current_etag, "is_working": is_working, "pending_interaction": pending_interaction}
        turns = []
        if is_working:
            status_text = f"{active_subs[0]['agent_name']}: {active_subs[0]['last_action']}"[:110] if active_subs else "Running task..."
            turns.append({
                "role": "in_progress",
                "tools": [],
                "thinking": "",
                "subagents": active_subs,
                "status_text": status_text,
                "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            })
        return {
            "turns": turns,
            "is_working": is_working,
            "last_action": "",
            "subagents": active_subs,
            "etag": current_etag,
            "queued_tasks": queued_tasks,
            "pending_interaction": pending_interaction
        }

    try:
        size = os.path.getsize(tpath)
        mtime = os.path.getmtime(tpath)
    except Exception:
        return {"turns": [], "is_working": is_working, "last_action": "", "etag": "err", "queued_tasks": queued_tasks, "subagents": active_subs}

    current_etag = f"{cid}_{mtime:.3f}_{size}_{1 if is_working else 0}_{len(queued_tasks)}_{sub_crc}_{1 if pending_interaction else 0}"
    if client_etag and client_etag == current_etag:
        return {"unchanged": True, "etag": current_etag, "is_working": is_working, "pending_interaction": pending_interaction}

    parsed_turns = None
    pending_tools = []
    pending_thinking = ""
    last_action = ""

    with TRANSCRIPT_CACHE_LOCK:
        cached = TRANSCRIPT_CACHE.get(cid)
        if cached and cached.get("mtime") == mtime and cached.get("size") == size:
            parsed_turns = cached["turns"]
            pending_tools = cached.get("pending_tools", [])
            pending_thinking = cached.get("pending_thinking", "")
            last_action = cached.get("last_action", "")

    if parsed_turns is None:
        parsed_turns = []
        pending_tools = []
        pending_thinking = ""
        last_action = ""

        try:
            with open(tpath, "rb") as f:
                if size > max_bytes:
                    f.seek(size - max_bytes)
                    chunk = f.read().decode("utf-8", errors="ignore")
                    lines = chunk.splitlines()[1:]
                else:
                    lines = f.read().decode("utf-8", errors="ignore").splitlines()

            for line in lines:
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                    src = d.get("source")
                    stype = d.get("type")
                    content = d.get("content")
                    raw_ts = d.get("created_at", "")
                    if raw_ts:
                        ts = raw_ts[:19] + ("Z" if (raw_ts.endswith("Z") or ("+" not in raw_ts[10:] and "-" not in raw_ts[10:])) else raw_ts[19:])
                    else:
                        ts = ""

                    if d.get("thinking"):
                        th = d.get("thinking")
                        pending_thinking = th[-1200:] if len(th) > 1200 else th

                    if src == "USER_EXPLICIT" and stype == "USER_INPUT" and content:
                        clean = clean_user_input_text(content)
                        if clean or d.get("media"):
                            attachments = []
                            for att in re.findall(r'\[Attachment:\s*([^\]]+)\]', clean):
                                attachments.append(att.strip())
                            clean_text = re.sub(r'\[Attachment:\s*[^\]]+\]', '', clean).strip()
                            if d.get("media"):
                                for m in d["media"]:
                                    uri = m.get("uri", "")
                                    if uri.startswith("file://"):
                                        uri = uri[7:]
                                    if uri and uri not in attachments:
                                        attachments.append(uri)

                            parsed_turns.append({
                                "role": "user",
                                "text": clean_text if clean_text else (f"{len(attachments)} attached image{'s' if len(attachments)>1 else ''}" if attachments else "Attachment"),
                                "attachments": attachments,
                                "time": ts
                            })
                            pending_tools = []
                            pending_thinking = ""

                    else:
                        if src == "MODEL" and d.get("tool_calls"):
                            for tc in d.get("tool_calls", []):
                                tname = tc.get("name") or tc.get("tool_name", "tool")
                                args = tc.get("args", {})
                                summ = args.get("toolSummary") or args.get("CommandLine") or args.get("Path") or tname
                                if isinstance(summ, str):
                                    summ = summ.strip("\"'")
                                last_action = f"{tname}: {summ}"[:100]
                                pending_tools.append({
                                    "tool": tname,
                                    "summary": last_action,
                                    "time": ts
                                })

                        if src == "MODEL" and stype == "PLANNER_RESPONSE" and content:
                            parsed_turns.append({
                                "role": "model",
                                "text": content,
                                "thinking": pending_thinking,
                                "tools": pending_tools.copy(),
                                "time": ts
                            })
                            pending_tools = []
                            pending_thinking = ""
                except Exception:
                    pass
        except Exception as e:
            sys.stderr.write(f"Transcript Error: {e}\n")

        with TRANSCRIPT_CACHE_LOCK:
            if len(TRANSCRIPT_CACHE) >= 8 and cid not in TRANSCRIPT_CACHE:
                oldest_cid = min(TRANSCRIPT_CACHE.keys(), key=lambda k: TRANSCRIPT_CACHE[k].get("mtime", 0))
                TRANSCRIPT_CACHE.pop(oldest_cid, None)
                gc.collect()
            TRANSCRIPT_CACHE[cid] = {
                "mtime": mtime,
                "size": size,
                "turns": parsed_turns[-50:],
                "pending_tools": pending_tools,
                "pending_thinking": pending_thinking,
                "last_action": last_action
            }

    out_turns = list(parsed_turns[-35:])
    if is_working:
        status_text = "Running task..."
        if active_subs:
            leaf = active_subs[0]
            status_text = f"{leaf['agent_name']}: {leaf['last_action']}"[:110]
        elif pending_tools:
            status_text = pending_tools[-1].get("summary") or "Running tool..."
        elif pending_thinking:
            status_text = "Thinking..."
        out_turns.append({
            "role": "in_progress",
            "tools": pending_tools,
            "thinking": pending_thinking,
            "subagents": active_subs,
            "status_text": status_text,
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        })

    return {
        "turns": out_turns,
        "is_working": is_working,
        "last_action": last_action,
        "subagents": active_subs,
        "etag": current_etag,
        "queued_tasks": queued_tasks,
        "pending_interaction": pending_interaction
    }

def get_artifacts_for_session(cid):
    if not cid:
        return []
    adir = os.path.join(BRAIN_DIR, cid)
    if not os.path.exists(adir):
        return []
    artifacts = []
    try:
        for f in os.listdir(adir):
            fpath = os.path.join(adir, f)
            if os.path.isfile(fpath) and not f.startswith("."):
                mtime = os.path.getmtime(fpath)
                artifacts.append({
                    "name": f,
                    "path": fpath,
                    "size": os.path.getsize(fpath),
                    "mtime": mtime
                })
        artifacts.sort(key=lambda x: x["mtime"], reverse=True)
    except Exception:
        pass
    return artifacts

# -----------------------------------------------------------------------------
# Dispatch, Message Sending & Cancellation
# -----------------------------------------------------------------------------
def dispatch_to_language_server(cid, text, model=None, image_data_list=None):
    port, token, _ = get_live_language_server_info()
    if port and token:
        base_payload = {
            "cascade_id": cid,
            "message_text": text,
            "items": [{"text": text}]
        }
        if image_data_list:
            base_payload["images"] = image_data_list

        payload_with_model = dict(base_payload)
        if model and str(model).startswith("MODEL_"):
            payload_with_model["cascade_config"] = {
                "planner_config": {
                    "requested_model": {"model": model},
                    "plan_model": model
                }
            }
        for attempt_payload in ([payload_with_model, base_payload] if "cascade_config" in payload_with_model else [base_payload]):
            try:
                url = f"http://127.0.0.1:{port}/exa.language_server_pb.LanguageServerService/SendUserCascadeMessage"
                req = urllib.request.Request(
                    url,
                    data=json.dumps(attempt_payload).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "x-codeium-csrf-token": token
                    }
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    if resp.status == 200:
                        LAST_DISPATCH_TIME[cid] = time.time()
                        return True
            except Exception as e:
                sys.stderr.write(f"Connect-RPC dispatch attempt failed: {e}\n")

    if os.path.exists(AGENTAPI_BIN):
        try:
            cmd = [AGENTAPI_BIN, "send-message", cid, text]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
            if res.returncode == 0:
                LAST_DISPATCH_TIME[cid] = time.time()
                return True
        except Exception as e:
            sys.stderr.write(f"agentapi send-message failed: {e}\n")

    return False

def cancel_task_invocation(cid):
    res, err = call_language_server_rpc("exa.language_server_pb.LanguageServerService/CancelCascadeInvocation", {"cascade_id": cid}, timeout=3)
    if err:
        sys.stderr.write(f"CancelCascadeInvocation error: {err}\n")
        return False
    return True

def handle_user_interaction(cid, trajectory_id, step_index, confirm=True, command="", answer="", selected_option=None, interaction_type="runCommand"):
    interaction = {
        "trajectoryId": trajectory_id,
        "stepIndex": int(step_index)
    }
    if interaction_type == "askQuestion" or answer or selected_option is not None:
        chosen = answer if answer else (str(selected_option) if selected_option is not None else "")
        interaction["askQuestion"] = {
            "selectedOption": chosen,
            "answer": chosen
        }
    elif interaction_type == "filePermission":
        interaction["filePermission"] = {
            "confirm": bool(confirm)
        }
    elif interaction_type == "permission":
        interaction["permission"] = {
            "grant": bool(confirm)
        }
    else:
        interaction["runCommand"] = {
            "confirm": bool(confirm),
            "proposedCommandLine": command,
            "submittedCommandLine": command
        }

    payload = {
        "cascade_id": cid,
        "interaction": interaction
    }
    res, err = call_language_server_rpc("exa.language_server_pb.LanguageServerService/HandleCascadeUserInteraction", payload, timeout=3)
    if err:
        sys.stderr.write(f"HandleCascadeUserInteraction error: {err}\n")
        if answer:
            return dispatch_to_language_server(cid, answer)
        return False
    return True

def get_permission_preset():
    config_file = os.path.join(CONFIG_DIR, "config.json")
    if os.path.exists(config_file):
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                d = json.load(f)
                return d.get("userSettings", {}).get("permissionPreset", "AGENT_PERMISSION_PRESET_TURBO")
        except Exception:
            pass
    return "AGENT_PERMISSION_PRESET_TURBO"

def set_permission_preset(preset_name):
    valid_presets = {
        "AGENT_PERMISSION_PRESET_TURBO": "Turbo",
        "AGENT_PERMISSION_PRESET_REQUEST_REVIEW": "Request Review",
        "AGENT_PERMISSION_PRESET_AUTO": "Auto",
        "AGENT_PERMISSION_PRESET_VETTED": "Vetted",
        "AGENT_PERMISSION_PRESET_DEFAULT": "Default",
    }
    if preset_name not in valid_presets:
        return False
    try:
        call_language_server_rpc("exa.language_server_pb.LanguageServerService/SetPermissionPreset", {"preset": preset_name}, timeout=1.5)
    except Exception:
        pass

    config_file = os.path.join(CONFIG_DIR, "config.json")
    if os.path.exists(config_file):
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                d = json.load(f)
            d.setdefault("userSettings", {})["permissionPreset"] = preset_name
            tmp = config_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2)
            os.replace(tmp, config_file)
            return True
        except Exception as e:
            sys.stderr.write(f"set_permission_preset error: {e}\n")
    return False

# -----------------------------------------------------------------------------
# Comprehensive Antigravity Settings & Usage Inspector
# -----------------------------------------------------------------------------
SETTINGS_RPC_CACHE = None
SETTINGS_RPC_CACHE_TIME = 0

def _read_local_config_json():
    config_file = os.path.join(CONFIG_DIR, "config.json")
    if os.path.exists(config_file):
        try:
            with open(config_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def _write_local_config_json(data):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    config_file = os.path.join(CONFIG_DIR, "config.json")
    tmp = config_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, config_file)

def _fetch_settings_rpcs(force=False):
    global SETTINGS_RPC_CACHE, SETTINGS_RPC_CACHE_TIME
    now = time.time()
    if not force and SETTINGS_RPC_CACHE and (now - SETTINGS_RPC_CACHE_TIME) < 15:
        return SETTINGS_RPC_CACHE

    def _call(method):
        raw, err = call_language_server_rpc(f"exa.language_server_pb.LanguageServerService/{method}", {}, timeout=2.5)
        return raw

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futs = {
            "models": pool.submit(get_live_models_data, force),
            "quota": pool.submit(_call, "RetrieveUserQuotaSummary"),
            "mcp": pool.submit(_call, "GetMcpServerStates"),
            "plugins": pool.submit(_call, "GetAllPlugins"),
            "skills": pool.submit(_call, "GetAllSkills"),
            "rules": pool.submit(_call, "GetAllRules"),
        }
        for k, fut in futs.items():
            try:
                results[k] = fut.result(timeout=4)
            except Exception:
                results[k] = None

    SETTINGS_RPC_CACHE = results
    SETTINGS_RPC_CACHE_TIME = time.time()
    return results

def get_antigravity_settings(force=False):
    cfg = _read_local_config_json()
    us = cfg.get("userSettings", {})
    cfg_plugins = cfg.get("plugins", {})
    rpcs = _fetch_settings_rpcs(force=force)

    models_data = rpcs.get("models") or get_live_models_data(force=False)
    raw_quota = (rpcs.get("quota") or {}).get("response", {})

    # Format MCP server states (merging RPC live state with mcp_config.json fallback)
    mcp_servers = []
    seen_mcp = set()
    for st in (rpcs.get("mcp") or {}).get("states", []):
        spec = st.get("spec") or {}
        name = spec.get("serverName") or ""
        if name:
            seen_mcp.add(name)
            mcp_servers.append({
                "name": name,
                "url": spec.get("serverUrl") or spec.get("command") or "",
                "isGlobal": bool(spec.get("isGlobal", True)),
                "status": st.get("status") or "UNKNOWN",
                "error": st.get("error") or "",
            })

    mcp_cfg_file = os.path.join(CONFIG_DIR, "mcp_config.json")
    if os.path.exists(mcp_cfg_file):
        try:
            with open(mcp_cfg_file, "r", encoding="utf-8") as f:
                mc = json.load(f).get("mcpServers", {})
            for name, spec in mc.items():
                if name not in seen_mcp:
                    mcp_servers.append({
                        "name": name,
                        "url": spec.get("url") or spec.get("command") or "",
                        "isGlobal": True,
                        "status": "CONFIGURED",
                        "error": "",
                    })
        except Exception:
            pass

    # Format Plugins
    plugins_list = []
    seen_plugins = set()
    for p in (rpcs.get("plugins") or {}).get("plugins", []):
        name = p.get("name") or ""
        if not name:
            continue
        seen_plugins.add(name)
        enabled = bool(cfg_plugins.get(name, {}).get("enabled", True))
        plugins_list.append({
            "name": name,
            "description": p.get("description") or "",
            "isGlobal": bool(p.get("isGlobal", True)),
            "enabled": enabled,
            "sidecars": [sc.get("sidecarId") for sc in p.get("sidecars", []) if sc.get("sidecarId")],
        })
    for name, pdata in cfg_plugins.items():
        if name not in seen_plugins:
            plugins_list.append({
                "name": name,
                "description": "",
                "isGlobal": True,
                "enabled": bool(pdata.get("enabled", True)),
                "sidecars": [],
            })

    # Format Skills (deduplicated)
    skills_list = []
    seen_skills = set()
    for s in (rpcs.get("skills") or {}).get("skills", []):
        name = s.get("name") or ""
        if name and name not in seen_skills:
            seen_skills.add(name)
            path = s.get("path") or ""
            source = "builtin" if "/builtin/" in path else ("custom" if "/.gemini/config/" in path else "workspace")
            skills_list.append({
                "name": name,
                "description": s.get("description") or "",
                "source": source,
            })

    # Format Rules
    rules_list = []
    for r in (rpcs.get("rules") or {}).get("memories", []):
        mid = r.get("memoryId") or "rule"
        txt = (r.get("textMemory") or {}).get("content") or ""
        first_line = next((ln.strip("# ").strip() for ln in txt.splitlines() if ln.strip()), mid)
        rules_list.append({
            "id": mid,
            "title": first_line[:80],
            "source": r.get("source") or "",
            "global": bool((r.get("scope") or {}).get("globalScope") is not None),
        })

    grants = us.get("globalPermissionGrants", {}).get("allow", [])

    return {
        "account": models_data.get("account", {}),
        "defaultModel": models_data.get("default_model", "MODEL_PLACEHOLDER_M525"),
        "models": models_data.get("models", []),
        "quota": {
            "groups": raw_quota.get("groups", []),
            "description": raw_quota.get("description", ""),
        },
        "userSettings": {
            "permissionPreset": us.get("permissionPreset", "AGENT_PERMISSION_PRESET_TURBO"),
            "autoExecutionPolicy": us.get("autoExecutionPolicy", "CASCADE_COMMANDS_AUTO_EXECUTION_EAGER"),
            "nonWorkspaceFileAccessPolicy": us.get("nonWorkspaceFileAccessPolicy", "AGENT_SETTING_POLICY_ALLOW"),
            "enableTerminalSandbox": bool(us.get("enableTerminalSandbox", False)),
            "useAiCredits": bool(us.get("useAiCredits", False)),
            "remoteControlHostname": us.get("remoteControlHostname", ""),
            "themeMode": us.get("themeMode", "THEME_MODE_DARK"),
            "globalAllowGrants": grants,
        },
        "mcpServers": mcp_servers,
        "plugins": plugins_list,
        "skills": skills_list,
        "rules": rules_list,
        "mobile": {
            "lsVersion": models_data.get("ls_version", "2.35.1"),
            "publicUrl": os.environ.get("AGY_PUBLIC_URL", ""),
            "port": PORT,
            "pushSubscriptionsCount": len(load_subscriptions()),
            "vapidConfigured": bool(VAPID_PUBLIC_KEY),
            "syncedAt": int(time.time()),
        }
    }

def update_antigravity_settings(updates):
    if not isinstance(updates, dict):
        return False, "Invalid settings payload"

    cfg = _read_local_config_json()
    us = cfg.setdefault("userSettings", {})

    if "permissionPreset" in updates:
        preset = str(updates["permissionPreset"])
        if not set_permission_preset(preset):
            return False, f"Invalid permissionPreset: {preset}"
        cfg = _read_local_config_json()
        us = cfg.setdefault("userSettings", {})

    valid_auto_exec = {
        "CASCADE_COMMANDS_AUTO_EXECUTION_EAGER",
        "CASCADE_COMMANDS_AUTO_EXECUTION_AUTO",
        "CASCADE_COMMANDS_AUTO_EXECUTION_OFF",
        "CASCADE_COMMANDS_AUTO_EXECUTION_PROCEED_IN_SANDBOX",
    }
    if "autoExecutionPolicy" in updates:
        val = str(updates["autoExecutionPolicy"])
        if val not in valid_auto_exec:
            return False, f"Invalid autoExecutionPolicy: {val}"
        us["autoExecutionPolicy"] = val

    valid_non_ws = {
        "AGENT_SETTING_POLICY_ALLOW",
        "AGENT_SETTING_POLICY_ASK",
        "AGENT_SETTING_POLICY_DENY",
    }
    if "nonWorkspaceFileAccessPolicy" in updates:
        val = str(updates["nonWorkspaceFileAccessPolicy"])
        if val not in valid_non_ws:
            return False, f"Invalid nonWorkspaceFileAccessPolicy: {val}"
        us["nonWorkspaceFileAccessPolicy"] = val

    if "enableTerminalSandbox" in updates:
        us["enableTerminalSandbox"] = bool(updates["enableTerminalSandbox"])

    if "useAiCredits" in updates:
        us["useAiCredits"] = bool(updates["useAiCredits"])

    if "removeGlobalGrant" in updates:
        rule = str(updates["removeGlobalGrant"])
        allow_list = us.setdefault("globalPermissionGrants", {}).setdefault("allow", [])
        if rule in allow_list:
            allow_list.remove(rule)

    if "pluginToggle" in updates and isinstance(updates["pluginToggle"], dict):
        pname = str(updates["pluginToggle"].get("name", ""))
        penabled = bool(updates["pluginToggle"].get("enabled", True))
        if pname:
            cfg.setdefault("plugins", {}).setdefault(pname, {})["enabled"] = penabled

    try:
        _write_local_config_json(cfg)
    except Exception as e:
        return False, f"Failed writing config.json: {e}"

    try:
        call_language_server_rpc("exa.language_server_pb.LanguageServerService/SetUserSettings", {"userSettings": us}, timeout=1.5)
    except Exception:
        pass

    return True, "ok"

def create_antigravity_project(name, folder_path=""):
    clean_name = re.sub(r"[\\/\x00]+", " ", str(name or "")).strip()[:80]
    if not clean_name:
        return None, "Folder name is required"

    if folder_path and str(folder_path).strip():
        expanded = os.path.realpath(os.path.expanduser(str(folder_path).strip()))
        if not expanded.startswith(os.path.realpath(HOME_DIR)):
            return None, "Folder path must be inside your home directory"
        target_dir = expanded
    else:
        base_dir = os.path.join(HOME_DIR, "Documents")
        rpc_dir, _ = call_language_server_rpc("exa.language_server_pb.LanguageServerService/GetDefaultProjectDir", {}, timeout=1.5)
        if rpc_dir and rpc_dir.get("defaultProjectDirUri", "").startswith("file://"):
            parsed_uri = urllib.parse.unquote(rpc_dir["defaultProjectDirUri"][7:])
            if parsed_uri and parsed_uri.startswith(HOME_DIR):
                base_dir = parsed_uri
        safe_folder = re.sub(r"[^A-Za-z0-9._ -]+", "_", clean_name).strip() or "NewProject"
        target_dir = os.path.join(base_dir, safe_folder)

    for pat in BLOCKED_PATH_PATTERNS:
        if pat.search(target_dir):
            return None, "Disallowed target directory"

    try:
        os.makedirs(target_dir, exist_ok=True)
        os.makedirs(CONFIG_PROJECTS_DIR, exist_ok=True)
    except Exception as e:
        return None, f"Failed creating folder: {e}"

    pid = str(uuid.uuid4())
    folder_uri = Path(target_dir).resolve().as_uri()
    proj_obj = {
        "id": pid,
        "name": clean_name,
        "projectResources": {
            "resources": [
                {"folderUri": folder_uri}
            ]
        },
        "permissionGrants": {"v2Migrated": True},
        "settings": {},
        "isWorkspaceOnly": False,
    }

    try:
        call_language_server_rpc("exa.language_server_pb.LanguageServerService/CreateProject", {"project": proj_obj}, timeout=2.5)
    except Exception:
        pass

    pfile = os.path.join(CONFIG_PROJECTS_DIR, f"{pid}.json")
    if not os.path.exists(pfile):
        try:
            tmp = pfile + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(proj_obj, f, indent=2)
            os.replace(tmp, pfile)
        except Exception as e:
            return None, f"Failed saving project config: {e}"

    return {"id": pid, "name": clean_name, "folder_path": target_dir, "folder_uri": folder_uri}, None

def create_native_conversation(title="New Conversation", initial_prompt="Hello Antigravity", project_id=""):
    prompt_text = (initial_prompt or "").strip() or (title or "").strip() or "Hello Antigravity"
    if project_id and project_id != "direct" and UUID_RE.match(str(project_id)):
        pfile = os.path.join(CONFIG_PROJECTS_DIR, f"{project_id}.json")
        workspace_uris = []
        if os.path.exists(pfile):
            try:
                with open(pfile, "r", encoding="utf-8") as f:
                    pdata = json.load(f)
                for res in pdata.get("projectResources", {}).get("resources", []):
                    if res.get("folderUri"):
                        workspace_uris.append(res["folderUri"])
            except Exception:
                pass
        if workspace_uris:
            payload = {
                "workspace_uris": workspace_uris,
                "items": [{"text": prompt_text}],
            }
            raw, err = call_language_server_rpc("exa.language_server_pb.LanguageServerService/StartCascade", payload, timeout=6)
            if raw and (raw.get("cascadeId") or raw.get("cascade_id")):
                return raw.get("cascadeId") or raw.get("cascade_id")

    if os.path.exists(AGENTAPI_BIN):
        try:
            cmd = [AGENTAPI_BIN, "new-conversation", f"--title={title}", prompt_text]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if res.returncode == 0:
                parsed = json.loads(res.stdout)
                cid = parsed.get("response", {}).get("newConversation", {}).get("conversationId")
                if cid:
                    return cid
        except Exception as e:
            sys.stderr.write(f"agentapi new-conversation failed: {e}\n")
    return None

# -----------------------------------------------------------------------------
# Push Notifications & Background Monitor
# -----------------------------------------------------------------------------
def load_subscriptions():
    if os.path.exists(SUBSCRIPTIONS_FILE):
        try:
            with open(SUBSCRIPTIONS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return []

def save_subscription_to_file(sub_data):
    subs = load_subscriptions()
    endpoint = sub_data.get("endpoint")
    if not endpoint:
        return
    subs = [s for s in subs if s.get("endpoint") != endpoint]
    subs.append(sub_data)
    try:
        with open(SUBSCRIPTIONS_FILE, "w", encoding="utf-8") as f:
            json.dump(subs, f, indent=2)
    except Exception as e:
        sys.stderr.write(f"save_subscription error: {e}\n")

def send_web_push_to_devices(title, body, click_url="/"):
    subs = load_subscriptions()
    if not subs or not os.path.exists(VAPID_PRIVATE_KEY):
        return
    try:
        from pywebpush import webpush, WebPushException
        valid_subs = []
        for sub in subs:
            try:
                webpush(
                    subscription_info=sub,
                    data=json.dumps({"title": title, "body": body, "url": click_url}),
                    vapid_private_key=VAPID_PRIVATE_KEY,
                    vapid_claims={"sub": VAPID_ADMIN_EMAIL}
                )
                valid_subs.append(sub)
            except WebPushException as ex:
                if ex.response and ex.response.status_code in (404, 410):
                    continue
                valid_subs.append(sub)
            except Exception:
                valid_subs.append(sub)
        if len(valid_subs) != len(subs):
            with open(SUBSCRIPTIONS_FILE, "w", encoding="utf-8") as f:
                json.dump(valid_subs, f, indent=2)
    except ImportError:
        pass
    except Exception as e:
        sys.stderr.write(f"send_web_push error: {e}\n")

RUNNING_SESSION_TRACKER = {}
COMPLETED_NOTIFICATIONS = []
TRACKER_LOCK = threading.Lock()
TRACKER_INITIALIZED = False

def background_session_monitor():
    global TRACKER_INITIALIZED
    while True:
        try:
            time.sleep(2.0)
            rows = get_session_db_rows()
            ls_statuses = get_ls_trajectory_statuses()
            now = time.time()

            active_dict = {}
            for cid, parent_cid, title, aname, pid, mtime, status, not_fully_idle in rows:
                if parent_cid or not title:
                    continue
                busy = is_session_busy(cid, rows=rows, ls_statuses=ls_statuses)
                if busy:
                    active_dict[cid] = title

            with TRACKER_LOCK:
                if not TRACKER_INITIALIZED:
                    for cid, title in active_dict.items():
                        RUNNING_SESSION_TRACKER[cid] = {"title": title, "start": now, "notified_waiting": False}
                    TRACKER_INITIALIZED = True
                    continue

                for cid, title in active_dict.items():
                    if cid not in RUNNING_SESSION_TRACKER:
                        RUNNING_SESSION_TRACKER[cid] = {"title": title, "start": now, "notified_waiting": False}
                    else:
                        item = RUNNING_SESSION_TRACKER[cid]
                        if not item.get("notified_waiting"):
                            steps, _, _ = _get_tail_trajectory_steps(cid)
                            if steps:
                                last_step = steps[-1]
                                if last_step.get("status") == "CORTEX_STEP_STATUS_WAITING" or last_step.get("requestedInteraction"):
                                    item["notified_waiting"] = True
                                    send_web_push_to_devices(
                                        "⚠️ Permission Required",
                                        f"Task '{title}' is waiting for your approval.",
                                        click_url=f"/?cid={cid}"
                                    )

                finished = []
                for cid, info in list(RUNNING_SESSION_TRACKER.items()):
                    if cid not in active_dict:
                        finished.append((cid, info))
                        del RUNNING_SESSION_TRACKER[cid]

            for cid, info in finished:
                title = info.get("title") or "Antigravity Task"
                notif = {
                    "id": cid,
                    "title": title,
                    "finished_at": time.strftime("%H:%M:%S", time.localtime()),
                    "url": f"/?cid={cid}"
                }
                with TRACKER_LOCK:
                    COMPLETED_NOTIFICATIONS.append(notif)
                    if len(COMPLETED_NOTIFICATIONS) > 20:
                        COMPLETED_NOTIFICATIONS.pop(0)

                send_web_push_to_devices(
                    "✅ Antigravity: Task Complete",
                    f"Finished: {title}",
                    click_url=f"/?cid={cid}"
                )

                with SESSION_QUEUE_LOCK:
                    q = SESSION_TASK_QUEUES.get(cid, [])
                    if q:
                        next_item = q.pop(0)
                        save_task_queue(SESSION_TASK_QUEUES)
                        next_text = next_item.get("text", "")
                        next_model = next_item.get("model")
                        if next_text:
                            threading.Thread(target=dispatch_to_language_server, args=(cid, next_text, next_model), daemon=True).start()

        except Exception as e:
            sys.stderr.write(f"Session monitor loop error: {e}\n")

t_monitor = threading.Thread(target=background_session_monitor, daemon=True)
t_monitor.start()

# -----------------------------------------------------------------------------
# Sidebar & Project Discovery
# -----------------------------------------------------------------------------
def get_sidebar_data():
    projects_map = {}
    projects = {}

    # 1. Discover projects from Antigravity configuration directory
    if os.path.exists(CONFIG_PROJECTS_DIR):
        for pfile in sorted(glob.glob(os.path.join(CONFIG_PROJECTS_DIR, "*.json")), key=os.path.getmtime, reverse=True):
            try:
                with open(pfile, "r", encoding="utf-8") as f:
                    d = json.load(f)
                    pid = d.get("id")
                    pname = d.get("name")
                    if not pid or not pname:
                        continue
                    if "swarm/swarm_board" in pname.lower():
                        continue
                    projects_map[pid] = pname
                    if pname not in projects:
                        projects[pname] = []
            except Exception:
                pass

    # 2. Resilient fallback: Discover project names from workspace_uris in DB
    try:
        conn = sqlite3.connect(DB_PATH, timeout=2)
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT project_id, workspace_uris FROM conversation_summaries WHERE project_id IS NOT NULL AND project_id != '' AND project_id != 'outside-of-project';")
        for pid, w_uris in cur.fetchall():
            if pid not in projects_map and w_uris:
                try:
                    uris = json.loads(w_uris)
                    if uris and isinstance(uris, list) and uris[0]:
                        import urllib.parse
                        folder = urllib.parse.unquote(uris[0].rstrip("/").split("/")[-1])
                        if folder and folder.lower() not in ["", "tmp"]:
                            projects_map[pid] = folder
                            if folder not in projects:
                                projects[folder] = []
                except Exception:
                    pass
        conn.close()
    except Exception:
        pass

    # Ensure baseline projects are always present
    if "f3f20f71-a409-4161-ac5d-116889595842" not in projects_map:
        projects_map["f3f20f71-a409-4161-ac5d-116889595842"] = "Crack"
    if "Crack" not in projects:
        projects["Crack"] = []

    if "aba80587-400a-4a54-9cbe-83c46a015c4f" not in projects_map:
        projects_map["aba80587-400a-4a54-9cbe-83c46a015c4f"] = "NexSpace"
    if "NexSpace" not in projects:
        projects["NexSpace"] = []

    conversations = []
    direct_conversations = []
    running_sessions = []

    all_rows = get_session_db_rows()
    ls_statuses = get_ls_trajectory_statuses()

    for cid, parent_cid, title, aname, pid, mtime, status, not_fully_idle in all_rows:
        if parent_cid:
            continue
        clean_title = (title or "").strip()
        if not clean_title:
            clean_title = "Untitled Session"

        pname = projects_map.get(pid)
        is_working = is_session_busy(cid, rows=all_rows, ls_statuses=ls_statuses)

        rel_time = "1m"
        if mtime:
            try:
                norm_m = mtime.strip().replace("Z", "+00:00")
                dt = datetime.fromisoformat(norm_m)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                elapsed_sec = max(0, int(time.time() - dt.timestamp()))
                if elapsed_sec < 3600:
                    rel_time = f"{max(1, int(elapsed_sec / 60))}m"
                elif elapsed_sec < 86400:
                    rel_time = f"{int(elapsed_sec / 3600)}h"
                else:
                    rel_time = f"{int(elapsed_sec / 86400)}d"
            except Exception:
                pass

        is_standalone = (not pname or pname == "outside-of-project" or pid == "outside-of-project")
        resolved_pname = "Direct Conversations" if is_standalone else pname

        item = {
            "id": cid,
            "short_id": cid[:8],
            "title": clean_title,
            "mtime": mtime,
            "rel_time": rel_time,
            "is_working": is_working,
            "project_name": resolved_pname,
            "is_direct": is_standalone
        }
        if is_working:
            running_sessions.append({
                "id": cid,
                "title": clean_title,
                "project_name": resolved_pname
            })

        if is_standalone:
            direct_conversations.append(item)
            conversations.append(item)
        else:
            if resolved_pname not in projects:
                projects[resolved_pname] = []
            projects[resolved_pname].append(item)

    # Attach Direct Conversations as a first-class folder
    if direct_conversations:
        projects["Direct Conversations"] = direct_conversations

    with TRACKER_LOCK:
        recent_notifs = list(COMPLETED_NOTIFICATIONS[-8:])

    return {
        "projects": projects,
        "project_ids": {pname: pid for pid, pname in projects_map.items()},
        "conversations": conversations,
        "running_sessions": running_sessions,
        "completed_notifications": recent_notifs,
        "app_build_id": str(int(os.path.getmtime(__file__)))
    }

# -----------------------------------------------------------------------------
# HTTP Request Handler & Security Middleware
# -----------------------------------------------------------------------------
class AntigravityMobileHandler(BaseHTTPRequestHandler):

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, HEAD")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def send_response_data(self, content, content_type="application/json; charset=utf-8", status=200, extra_headers=None):
        if isinstance(content, str):
            raw = content.encode("utf-8")
        elif isinstance(content, (dict, list)):
            raw = json.dumps(content).encode("utf-8")
        elif isinstance(content, bytes):
            raw = content
        else:
            raw = str(content).encode("utf-8")

        accept_encoding = self.headers.get("Accept-Encoding", "")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS, HEAD")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Connection", "close")

        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)

        if "gzip" in accept_encoding and len(raw) > 200:
            compressed = gzip.compress(raw, compresslevel=6)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(compressed)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(compressed)
        else:
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

    def is_authenticated(self):
        auth_header = self.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
            if token == AUTH_TOKEN:
                return True

        cookie_header = self.headers.get("Cookie", "")
        if cookie_header:
            for c in cookie_header.split(";"):
                c = c.strip()
                if c.startswith("agy_session="):
                    val = c[12:].strip()
                    if verify_session_cookie(val):
                        return True

        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        token_arg = params.get("token", [""])[0]
        if token_arg and token_arg == AUTH_TOKEN:
            return True

        return False

    def validate_safe_path(self, path):
        if not path:
            return None
        real = os.path.realpath(path)
        for pattern in BLOCKED_PATH_PATTERNS:
            if pattern.search(real):
                return None
        is_allowed = any(real.startswith(r) for r in ALLOWED_ROOTS)
        if not is_allowed:
            return None
        if not os.path.isfile(real):
            return None
        return real

    def parse_multipart_body(self, max_bytes=16000000):
        ctype = self.headers.get("Content-Type", "")
        clen = int(self.headers.get("Content-Length", 0))
        if clen > max_bytes:
            raise ValueError("Payload too large")
        raw_body = self.rfile.read(clen)

        m = re.search(r"boundary=(.+)", ctype)
        if not m:
            raise ValueError("No boundary found")
        boundary = m.group(1).encode("utf-8")
        parts = raw_body.split(b"--" + boundary)

        fields = {}
        files = []
        for p in parts:
            if not p or p == b"--\r\n" or p == b"--":
                continue
            head_and_body = p.split(b"\r\n\r\n", 1)
            if len(head_and_body) != 2:
                continue
            head, body = head_and_body
            body = body.rstrip(b"\r\n")
            head_str = head.decode("utf-8", errors="ignore")

            cd_match = re.search(r'Content-Disposition: form-data; name="([^"]+)"(?:; filename="([^"]+)")?', head_str)
            if cd_match:
                name = cd_match.group(1)
                filename = cd_match.group(2)
                if filename:
                    safe_name = re.sub(r'[^a-zA-Z0-9_.-]', '_', os.path.basename(filename))
                    files.append({
                        "name": name,
                        "filename": safe_name,
                        "content": body
                    })
                else:
                    fields[name] = body.decode("utf-8", errors="ignore")
        return fields, files

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        # 1. Public Assets
        if parsed.path == "/manifest.json":
            with open(os.path.join(BASE_DIR, "static/manifest.json"), "rb") as f:
                self.send_response_data(f.read(), "application/manifest+json")
            return

        if parsed.path == "/sw.js":
            with open(os.path.join(BASE_DIR, "static/sw.js"), "rb") as f:
                self.send_response_data(f.read(), "application/javascript")
            return

        if parsed.path in ("/icon-192.png", "/icon-512.png") or parsed.path.startswith("/static/"):
            rel = parsed.path.lstrip("/")
            if rel in ("icon-192.png", "icon-512.png"):
                rel = os.path.join("static", rel)
            target = os.path.realpath(os.path.join(BASE_DIR, rel))
            if target.startswith(os.path.realpath(os.path.join(BASE_DIR, "static"))) and os.path.isfile(target):
                mime, _ = mimetypes.guess_type(target)
                with open(target, "rb") as f:
                    self.send_response_data(f.read(), mime or "application/octet-stream")
                return
            self.send_error(404, "Static file not found")
            return

        # 2. Login Page & Setup Token Pairing
        if parsed.path == "/login":
            token_arg = params.get("token", [""])[0]
            if token_arg and token_arg == AUTH_TOKEN:
                cookie = generate_session_cookie(AUTH_TOKEN)
                self.send_response(302)
                self.send_header("Set-Cookie", f"agy_session={cookie}; HttpOnly; SameSite=Lax; Max-Age=2592000; Path=/")
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return

            login_template = os.path.join(BASE_DIR, "templates/login.html")
            if os.path.exists(login_template):
                with open(login_template, "rb") as f:
                    self.send_response_data(f.read(), "text/html; charset=utf-8")
                return
            self.send_error(404, "Login template missing")
            return

        # 3. Authentication Check
        if not self.is_authenticated():
            if parsed.path.startswith("/api/"):
                self.send_response_data({"error": "Unauthorized"}, status=401)
                return
            self.send_response(302)
            self.send_header("Location", "/login")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            return

        # 4. Authenticated API Endpoints
        if parsed.path == "/api/models":
            force = (params.get("force", ["0"])[0] == "1")
            self.send_response_data(get_live_models_data(force=force))
            return

        if parsed.path == "/api/settings":
            force = (params.get("force", ["0"])[0] == "1")
            self.send_response_data(get_antigravity_settings(force=force))
            return

        if parsed.path == "/api/sidebar":
            self.send_response_data(get_sidebar_data())
            return

        if parsed.path == "/api/messages":
            cid = params.get("cid", [""])[0]
            client_etag = self.headers.get("If-None-Match") or params.get("etag", [""])[0]
            data = get_clean_conversation(cid, client_etag=client_etag)
            if data.get("unchanged"):
                self.send_response(304)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", "0")
                self.send_header("Connection", "close")
                self.end_headers()
                return
            extra = {}
            if data.get("etag"):
                extra["ETag"] = data["etag"]
            self.send_response_data(data, extra_headers=extra)
            return

        if parsed.path == "/api/subagents":
            cid = params.get("cid", [""])[0]
            self.send_response_data({"subagents": get_subagents_for_session(cid)})
            return

        if parsed.path == "/api/artifacts":
            cid = params.get("cid", [""])[0]
            self.send_response_data({"artifacts": get_artifacts_for_session(cid)})
            return

        if parsed.path == "/api/artifact_content":
            cid = params.get("cid", [""])[0]
            fname = params.get("file", [""])[0]
            if not UUID_RE.match(cid):
                self.send_error(400, "Invalid conversation ID format")
                return
            safe_name = os.path.basename(fname)
            brain_cid = os.path.realpath(os.path.join(BRAIN_DIR, cid))
            target = os.path.realpath(os.path.join(brain_cid, safe_name))
            if not target.startswith(brain_cid) or not os.path.isfile(target):
                self.send_error(403, "Access denied")
                return
            valid = self.validate_safe_path(target)
            if not valid:
                self.send_error(403, "Access denied")
                return
            with open(valid, "rb") as f:
                self.send_response_data(f.read(), "text/plain; charset=utf-8")
            return

        if parsed.path == "/api/image_preview":
            raw_path = params.get("path", [""])[0]
            if not raw_path:
                self.send_error(400, "Missing path")
                return
            valid = self.validate_safe_path(raw_path)
            if not valid:
                self.send_error(403, "Access denied")
                return
            allowed_preview_roots = (os.path.realpath(UPLOADS_DIR), os.path.realpath(BRAIN_DIR))
            if not any(valid.startswith(r) for r in allowed_preview_roots):
                self.send_error(403, "Access denied")
                return
            ext = os.path.splitext(valid)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"):
                self.send_error(403, "Disallowed image format")
                return
            mime, _ = mimetypes.guess_type(valid)
            with open(valid, "rb") as f:
                self.send_response_data(f.read(), mime or "image/png")
            return

        if parsed.path == "/api/permission_mode":
            preset = get_permission_preset()
            labels = {
                "AGENT_PERMISSION_PRESET_TURBO": "Turbo",
                "AGENT_PERMISSION_PRESET_REQUEST_REVIEW": "Review",
                "AGENT_PERMISSION_PRESET_AUTO": "Auto"
            }
            self.send_response_data({
                "preset": preset,
                "label": labels.get(preset, "Turbo")
            })
            return

        if parsed.path == "/api/vapid_public_key":
            self.send_response_data({"publicKey": VAPID_PUBLIC_KEY})
            return

        # 5. Main App Shell (GET /)
        if parsed.path == "/":
            index_path = os.path.join(BASE_DIR, "templates/index.html")
            if not os.path.exists(index_path):
                self.send_error(404, "Template index.html not found")
                return
            with open(index_path, "r", encoding="utf-8") as f:
                html = f.read()

            sidebar_data = get_sidebar_data()
            html = html.replace("/* __INITIAL_SIDEBAR_DATA__ */", f"window.__INITIAL_SIDEBAR_DATA__ = {json.dumps(sidebar_data)};")
            self.send_response_data(html, "text/html; charset=utf-8")
            return

        self.send_error(404, "Endpoint not found")

    def do_POST(self):
        parsed = urlparse(self.path)

        # 1. Login Endpoint
        if parsed.path == "/api/login":
            clen = int(self.headers.get("Content-Length", 0))
            if clen > 4096:
                self.send_error(400, "Bad Request")
                return
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            submitted_pin = str(body.get("pin", "")).strip()
            submitted_token = str(body.get("token", "")).strip()

            if submitted_pin == PIN_CODE or submitted_token == AUTH_TOKEN:
                cookie = generate_session_cookie(submitted_pin or submitted_token)
                headers = {
                    "Set-Cookie": f"agy_session={cookie}; HttpOnly; SameSite=Lax; Max-Age=2592000; Path=/"
                }
                self.send_response_data({"status": "ok"}, extra_headers=headers)
                return
            self.send_response_data({"error": "Invalid PIN or Token"}, status=401)
            return

        # 2. Authentication Check
        if not self.is_authenticated():
            self.send_response_data({"error": "Unauthorized"}, status=401)
            return

        # 3. Authenticated POST endpoints
        if parsed.path == "/api/logout":
            headers = {
                "Set-Cookie": "agy_session=; HttpOnly; SameSite=Lax; Max-Age=0; Path=/"
            }
            self.send_response_data({"status": "logged_out"}, extra_headers=headers)
            return

        if parsed.path == "/api/cancel":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            cid = body.get("cid", "")
            if not cid:
                self.send_error(400, "Missing cid")
                return
            ok = cancel_task_invocation(cid)
            self.send_response_data({"status": "cancelled" if ok else "error", "cid": cid}, status=200 if ok else 500)
            return

        if parsed.path == "/api/permission_mode":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            preset = body.get("preset", "")
            ok = set_permission_preset(preset)
            labels = {
                "AGENT_PERMISSION_PRESET_TURBO": "Turbo",
                "AGENT_PERMISSION_PRESET_REQUEST_REVIEW": "Review",
                "AGENT_PERMISSION_PRESET_AUTO": "Auto"
            }
            self.send_response_data({
                "status": "ok" if ok else "error",
                "preset": preset,
                "label": labels.get(preset, "Turbo")
            }, status=200 if ok else 400)
            return

        if parsed.path == "/api/settings":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8")) if clen > 0 else {}
            ok, msg = update_antigravity_settings(body)
            if not ok:
                self.send_response_data({"status": "error", "error": msg}, status=400)
                return
            self.send_response_data({"status": "ok", "settings": get_antigravity_settings(force=False)})
            return

        if parsed.path == "/api/interaction":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            cid = body.get("cid", "")
            traj_id = body.get("trajectory_id", "")
            step_idx = body.get("step_index", 0)
            confirm = body.get("confirm", True)
            command = body.get("command", "")
            answer = body.get("answer", "")
            selected_option = body.get("selected_option")
            int_type = body.get("type", "runCommand")
            if not cid:
                self.send_error(400, "Missing cid")
                return
            ok = handle_user_interaction(cid, traj_id, step_idx, confirm=confirm, command=command, answer=answer, selected_option=selected_option, interaction_type=int_type)
            self.send_response_data({"status": "ok" if ok else "error"}, status=200 if ok else 500)
            return

        if parsed.path == "/api/save_subscription":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            save_subscription_to_file(body)
            self.send_response_data({"status": "saved"})
            return

        if parsed.path == "/api/send_message":
            ctype = self.headers.get("Content-Type", "")
            image_data_list = []
            cid = ""
            text = ""
            model = None

            if "multipart/form-data" in ctype:
                fields, files = self.parse_multipart_body()
                cid = fields.get("cid", "")
                text = fields.get("text", "")
                model = fields.get("model")
                for f in files:
                    safe_name = f["filename"]
                    save_path = os.path.join(UPLOADS_DIR, f"{int(time.time()*1000)}_{safe_name}")
                    with open(save_path, "wb") as up_f:
                        up_f.write(f["content"])
                    ext = os.path.splitext(safe_name)[1].lower()
                    if ext in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".heic", ".heif"):
                        image_data_list.append({
                            "name": safe_name,
                            "data": base64.b64encode(f["content"]).decode("utf-8")
                        })
                    elif ext in (".m4a", ".mp4", ".aac") and os.path.exists("/usr/bin/afconvert"):
                        wav_path = os.path.splitext(save_path)[0] + ".wav"
                        try:
                            conv = subprocess.run(
                                ["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@16000", save_path, wav_path],
                                capture_output=True, timeout=10
                            )
                            if conv.returncode == 0 and os.path.exists(wav_path):
                                try:
                                    os.remove(save_path)
                                except Exception:
                                    pass
                                save_path = wav_path
                        except Exception:
                            pass
                    text += f"\n[Attachment: {save_path}]"
            else:
                clen = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(clen).decode("utf-8"))
                cid = body.get("cid", "")
                text = body.get("text", "")
                model = body.get("model")

            if not cid or not text:
                self.send_error(400, "Missing cid or text")
                return

            all_rows = get_session_db_rows()
            ls_statuses = get_ls_trajectory_statuses()
            busy = is_session_busy(cid, rows=all_rows, ls_statuses=ls_statuses)

            if busy:
                with SESSION_QUEUE_LOCK:
                    SESSION_TASK_QUEUES.setdefault(cid, []).append({
                        "text": text,
                        "model": model,
                        "queued_at": time.strftime("%H:%M:%S", time.localtime())
                    })
                    save_task_queue(SESSION_TASK_QUEUES)
                self.send_response_data({"status": "queued"})
                return

            ok = dispatch_to_language_server(cid, text, model=model, image_data_list=image_data_list)
            self.send_response_data({"status": "dispatched" if ok else "failed"}, status=200 if ok else 500)
            return

        if parsed.path == "/api/new_project":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8")) if clen > 0 else {}
            name = body.get("name", "")
            folder_path = body.get("folder_path", "")
            proj, err = create_antigravity_project(name=name, folder_path=folder_path)
            if err:
                self.send_response_data({"status": "error", "error": err}, status=400)
                return
            self.send_response_data({"status": "ok", "project": proj, "sidebar": get_sidebar_data()})
            return

        if parsed.path == "/api/new_session":
            clen = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            title = body.get("title", "New Conversation")
            initial_prompt = body.get("prompt", "Hello Antigravity")
            project_id = body.get("project_id", "")
            new_cid = create_native_conversation(title=title, initial_prompt=initial_prompt, project_id=project_id)
            if new_cid:
                self.send_response_data({"status": "ok", "cid": new_cid, "sidebar": get_sidebar_data()})
                return
            self.send_error(500, "Failed to create conversation")
            return

        self.send_error(404, "Endpoint not found")

# -----------------------------------------------------------------------------
# Main Runner
# -----------------------------------------------------------------------------
def run_server():
    server_address = ("0.0.0.0", PORT)
    httpd = ThreadingHTTPServer(server_address, AntigravityMobileHandler)
    print(f"============================================================")
    print(f"Antigravity Mobile Server active on http://0.0.0.0:{PORT}")
    if ENV_JUST_CREATED:
        print(f"Generated fresh .env credentials for your first run:")
        print(f"Auth Token: {AUTH_TOKEN}")
        print(f"PIN Code:   {PIN_CODE}")
        print(f"Pairing:    http://localhost:{PORT}/login?token={AUTH_TOKEN}")
    else:
        print(f"Credentials loaded from .env (run 'cat .env' to view PIN / pairing token)")
    print(f"============================================================")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server.")
        httpd.server_close()

if __name__ == "__main__":
    run_server()
