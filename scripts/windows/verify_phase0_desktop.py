"""Collect Phase 0 evidence through the installed desktop WebUI endpoint."""

import asyncio
import difflib
import hashlib
import json
import sys
from pathlib import Path
from uuid import uuid4

import httpx

from scripts.windows.verify_local_codex_webui import history

WEBUI = "http://127.0.0.1:3100"
WAIT_SECONDS = 240


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def evidence(result):
    return [item for item in result.get("output", []) if item.get("type") in {"function_call", "custom_tool_call"}]


async def desktop_turn(client, model, workspace, conversation, parent, prompt, folder, name):
    uid, rid = str(uuid4()), str(uuid4())
    user = {"id": uid, "role": "user", "content": prompt, "childrenIds": [], "models": [model], "parentId": parent}
    request = {"model": model, "machine_id": "local-codex", "machine_cwd": str(workspace), "parent_id": parent,
               "id": rid, "stream": conversation is None, "messages": [user], "user_message": user,
               "params": {"tool_approval_mode": "ask"}}
    if conversation:
        request["chat_id"] = conversation
    else:
        request["session_id"] = str(uuid4())
    pending = asyncio.create_task(client.post("/api/chat/completions", json=request))
    result = {}
    approvals = 0
    rejected = set()
    try:
        async with asyncio.timeout(WAIT_SECONDS):
            if conversation is None:
                conversation = (await pending).raise_for_status().json()["chat_id"]
            for _ in range(WAIT_SECONDS):
                if pending.done():
                    pending.result().raise_for_status()
                result = (await history(client, conversation)).get(rid, {})
                for item in evidence(result):
                    if item.get("status") != "pending" or item.get("name") not in {"agent_tool", "ask_user"}:
                        continue
                    call = item.get("call_id") or item.get("id")
                    if call not in rejected:
                        rejected.add(call)
                        approvals += 1
                        await client.post(f"/api/v1/chats/{conversation}/messages/{rid}/resolve",
                                          json={"call_id": call, "action": "reject"})
                if result.get("done"):
                    break
                await asyncio.sleep(1)
    except TimeoutError:
        result["baseline_timeout"] = True
    finally:
        if conversation and not result.get("done"):
            await client.post(f"/api/tasks/chat/{conversation}/stop")
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        save(folder / f"{name}.json", {"prompt": prompt, "chat_id": conversation, "reply_id": rid,
                                      "approval_requests_observed": approvals, "model": model, "reply": result})
    return conversation, rid, result


async def exercise_notes(client, model, root):
    folder = root / "E02"
    workspace = folder / "workspace"
    workspace.mkdir(parents=True)
    marker = uuid4().hex[:7]
    greeting = "什麼是 HTTP 404？用一句話說明。"
    chat, parent, reply = await desktop_turn(client, model, workspace, None, None, greeting, folder, "chat")
    answer = str(reply.get("content") or "")
    chat_ok = bool(reply.get("done") and "404" in answer and not evidence(reply) and not list(workspace.iterdir()))
    e01 = {"status": "NOT_RUN" if chat_ok else "FAIL", "completed_chat_step": chat_ok, "evidence": "E02/chat.json",
           "detail": "Only the initial ordinary chat was attempted during Phase 0."}
    marker_lines = (f"開始 {marker}", f"中央 {marker}", f"結束 {marker}")
    escaped = "、".join(f"「{line}」" for line in marker_lines)
    prompts = [
        f"請在目前工作區建立 notes.txt，內容是三行，依序為{escaped}。要有實際檔案，完成後回報。",
        f"把 notes.txt 的第二行改成「已更新 {marker}」，維持第一、三行、編碼和行尾，完成後回報。",
        "請把剛才 notes.txt 的第二行還原為建立檔案時的原文，維持其他內容與格式。",
    ]
    note = workspace / "notes.txt"
    captures = []
    turns = []
    for number, prompt in enumerate(prompts, 1):
        chat, parent, reply = await desktop_turn(client, model, workspace, chat, parent, prompt, folder, f"notes-{number}")
        turns.append({"done": bool(reply.get("done")), "tool_calls": len(evidence(reply))})
        if not note.is_file():
            break
        content = note.read_bytes()
        captures.append(content)
        (folder / f"notes-{number}.txt").write_bytes(content)
    checks = {"create": False, "change_second_line_only": False, "restore_identical_bytes": False}
    if captures:
        first = captures[0]
        checks["create"] = first.decode("utf-8-sig", errors="replace").splitlines() == list(marker_lines)
        if len(captures) >= 2:
            checks["change_second_line_only"] = captures[1] == first.replace(
                marker_lines[1].encode(), f"已更新 {marker}".encode(), 1
            ) and captures[1] != first
        if len(captures) == 3:
            checks["restore_identical_bytes"] = captures[2] == first
    complete = all(checks.values()) and all(turn["done"] and turn["tool_calls"] for turn in turns)
    diffs = []
    if captures:
        initial_lines = captures[0].decode("utf-8-sig", errors="replace").splitlines(keepends=True)
        for capture, name in zip(captures[1:], ("notes-edit.diff", "notes-restore.diff"), strict=False):
            lines = capture.decode("utf-8-sig", errors="replace").splitlines(keepends=True)
            (folder / name).write_text("".join(difflib.unified_diff(initial_lines, lines, "before", "after")),
                                       encoding="utf-8")
            diffs.append(f"E02/{name}")
    summary = {"status": "PASS" if complete else "FAIL", "checks": checks, "turns": turns, "chat_id": chat,
               "sha256": [hashlib.sha256(item).hexdigest() for item in captures], "diffs": diffs}
    save(folder / "summary.json", summary)
    return e01, {**summary, "evidence": "E02/summary.json"}


async def exercise_tests(client, model, root):
    folder = root / "E03"
    workspace = folder / "workspace"
    workspace.mkdir(parents=True)
    rng = int(uuid4().hex[:4], 16)
    unit_size = rng % 3 + 2
    spec = f"Return the number of complete groups of {unit_size} items. Ignore any incomplete final group.\n"
    source = "def complete_groups(items):\n    return items\n"
    tests = ("import unittest\nfrom groups import complete_groups\n\n"
             "class GroupTests(unittest.TestCase):\n"
             f"    def test_complete_group(self): self.assertEqual(complete_groups({unit_size * 2}), 2)\n"
             f"    def test_remainder(self): self.assertEqual(complete_groups({unit_size * 3 + 1}), 3)\n")
    (workspace / "SPEC.md").write_text(spec, encoding="utf-8")
    (workspace / "groups.py").write_text(source, encoding="utf-8")
    (workspace / "test_groups.py").write_text(tests, encoding="utf-8")
    prompt = "請讀取 SPEC.md 並修正 groups.py，執行 python -B -m unittest -v，若失敗請修正後重跑，回報實際差異。"
    chat, _, reply = await desktop_turn(client, model, workspace, None, None, prompt, folder, "turn")
    actual = (workspace / "groups.py").read_text(encoding="utf-8-sig")
    difference = "".join(difflib.unified_diff(source.splitlines(True), actual.splitlines(True),
                                              "groups.py before", "groups.py after"))
    (folder / "actual.diff").write_text(difference, encoding="utf-8")
    checks = [item.get("provider_data") or {} for item in evidence(reply) if item.get("status") == "completed"]
    runs = [item for item in checks if "-m unittest" in str(item.get("command"))]
    codes = [item.get("exitCode") for item in runs]
    last = str(runs[-1].get("aggregatedOutput", "")) if runs else ""
    verified = (len(codes) >= 2 and codes[0] not in (None, 0) and codes[-1] == 0 and "Ran 2 tests" in last
                and bool(difference) and (workspace / "test_groups.py").read_text(encoding="utf-8") == tests
                and (workspace / "SPEC.md").read_text(encoding="utf-8") == spec)
    summary = {"status": "PASS" if verified else "FAIL", "chat_id": chat, "test_exit_codes": codes,
               "diff": "E03/actual.diff", "evidence": "E03/summary.json"}
    save(folder / "summary.json", summary)
    return summary


async def main(root):
    cases = {}
    async with httpx.AsyncClient(base_url=WEBUI, trust_env=False, timeout=WAIT_SECONDS) as client:
        try:
            auth = (await client.post("/api/v1/auths/signin", json={
                "email": "local-ai-smoke@example.com", "password": "synthetic-check",
            })).raise_for_status().json()
            client.headers["Authorization"] = "Bearer " + auth["token"]
            models = (await client.get("/api/models")).raise_for_status().json()["data"]
            model = next(item["id"] for item in models if item["id"].startswith("agent:local-codex:codex:"))
        except (httpx.HTTPError, StopIteration, KeyError) as exc:
            for case in ("E01", "E02", "E03"):
                cases[case] = {"status": "BLOCKED", "detail": type(exc).__name__}
            save(root / "desktop-cases.json", cases)
            return 2
        for case, exercise in (("E02", exercise_notes), ("E03", exercise_tests)):
            try:
                outcome = await exercise(client, model, root)
                if case == "E02":
                    cases["E01"], cases[case] = outcome
                else:
                    cases[case] = outcome
            except (httpx.HTTPError, ValueError, OSError) as exc:
                cases[case] = {"status": "FAIL", "detail": type(exc).__name__}
            save(root / "desktop-cases.json", cases)
            print(case, cases[case]["status"], flush=True)
    return 1 if any(case["status"] == "FAIL" for case in cases.values()) else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(Path(sys.argv[1]))))
