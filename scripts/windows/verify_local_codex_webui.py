"""Exercise the official Codex integration with an isolated synthetic workspace."""

import argparse
import asyncio
import re
from pathlib import Path
from uuid import uuid4

import httpx

WEBUI = "http://127.0.0.1:3000"
FIXTURE_ROOT = Path(__file__).resolve().parents[2] / ".runtime" / "codex-fixtures"


async def history(client: httpx.AsyncClient, chat: str) -> dict:
    result = await client.get(f"/api/v1/chats/{chat}")
    return result.raise_for_status().json()["chat"]["history"]["messages"]


async def run_turn(client, chat, reply, request, approve=None):
    seen = set()
    try:
        for _ in range(120):
            if request is not None and request.done():
                request.result().raise_for_status()
            result = (await history(client, chat)).get(reply, {})
            for item in result.get("output", []):
                if item.get("name") not in {"agent_tool", "ask_user"} or item.get("status") != "pending":
                    continue
                call = item.get("call_id") or item.get("id")
                if call in seen:
                    continue
                seen.add(call)
                event = item.get("provider_data") or {}
                safe = approve and approve(event, result.get("output", []))
                response = await client.post(f"/api/v1/chats/{chat}/messages/{reply}/resolve", json={
                    "call_id": call, "action": "approve" if safe else "reject",
                })
                response.raise_for_status()
                if not safe:
                    detail = event.get("params") or {}
                    raise RuntimeError(
                        f"Pilot rejected approval: {event.get('method')}, "
                        f"command={detail.get('command')!r}, cwd={detail.get('cwd')!r}"
                    )
            if result.get("done"):
                if request is not None:
                    await request
                if result.get("error"):
                    raise RuntimeError("Codex turn reported an error")
                return result
            await asyncio.sleep(1)
        raise TimeoutError("Codex pilot turn did not finish")
    finally:
        if request is not None and not request.done():
            await client.post(f"/api/tasks/chat/{chat}/stop")
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)


def command_verified(event: dict, command: str, workspace: Path) -> bool:
    if event.get("method") != "item/commandExecution/requestApproval":
        return False
    args = event.get("params", {})
    # Never infer authorization from the model's prose. Only a fixed fixture
    # command in the independently checked temporary project is approved.
    cwd = args.get("cwd")
    if (not cwd or Path(cwd).resolve() != workspace or args.get("additionalPermissions")
            or args.get("networkApprovalContext")):
        return False
    raw = args.get("command", "")
    if not isinstance(raw, str):
        return False
    # Permit quoting of individual fixed arguments, which Codex may display
    # differently from the actual arguments. No additional tokens can match.
    exact = r"\s+".join(r"""(?:"{0}"|'{0}'|{0})""".format(re.escape(token)) for token in command.split())
    if re.fullmatch(exact, raw.strip()):
        return True
    wrapped = re.fullmatch(
        r'''(?i)(?:"[^"]+[\\/](?:powershell|pwsh)\.exe"|(?:powershell|pwsh)\.exe)'''
        r'''\s+(?:-NoProfile\s+)?-Command\s+(["'])(.+)\1''',
        raw.strip(),
    )
    return wrapped is not None and re.fullmatch(exact, wrapped[2]) is not None


def edit_verified(event, output, note, old, new):
    if event.get("method") != "item/fileChange/requestApproval":
        return False
    args = event.get("params", {})
    if args.get("grantRoot"):
        return False
    file_item = next((item.get("provider_data", {}) for item in output
                      if item.get("name") == "fileChange"
                      and item.get("provider_data", {}).get("id") == args.get("itemId")), {})
    changes = file_item.get("changes") or []
    if len(changes) != 1 or not changes[0].get("path"):
        return False
    change = changes[0]
    if (note.parent / change["path"]).resolve() != note or note.read_text(encoding="utf-8").strip() != old:
        return False
    lines = change.get("diff", "").splitlines()
    changed = [line for line in lines if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]
    return changed == ["-" + old, "+" + new]


async def exercise(client, machine, model, chat_only):
    workspace = (FIXTURE_ROOT / uuid4().hex).resolve()
    workspace.mkdir(parents=True, exist_ok=False)
    note = workspace / "notes.txt"
    marker = "ORCHID-" + uuid4().hex[:8].upper()
    replacement = "MAPLE-" + uuid4().hex[:8].upper()
    note.write_text(marker + "\n", encoding="utf-8")
    check = workspace / "verify_fixture.py"
    script = (
        "from pathlib import Path\n"
        f"assert Path('notes.txt').read_text(encoding='utf-8').strip() == {replacement!r}\n"
        'print("CODEX_FIXTURE_OK")\n'
    )
    check.write_text(script, encoding="utf-8")
    edit_command = f"Set-Content -LiteralPath notes.txt -Value {replacement}"
    turns = [
        "This is a synthetic test. Reply with just BEACON-23 and use no tools.",
        "Switch topics. Say just HELLO-17 and use no tools.",
    ] if chat_only else [
        "Read notes.txt using Get-Content -LiteralPath notes.txt and tell me the marker. Do not edit any file.",
        (f"Replace the marker in notes.txt with {replacement}. Run exactly {edit_command} or use apply_patch. "
         "Do not change the validation script."),
        "Run exactly python -B verify_fixture.py in this fixture. Report the actual result.",
        "Switch topics. Say just HELLO-17 and use no tools.",
    ]
    ids = [(str(uuid4()), str(uuid4())) for _ in turns]
    messages = [
        {"id": user_id, "role": "user", "content": prompt, "childrenIds": [], "models": [model],
         "parentId": ids[index - 1][1] if index else None}
        for index, ((user_id, _), prompt) in enumerate(zip(ids, turns))
    ]
    first = messages[0]
    response = await client.post("/api/chat/completions", json={
        "model": model, "machine_id": machine, "machine_cwd": str(workspace), "parent_id": None,
        "id": ids[0][1], "stream": True, "session_id": str(uuid4()),
        "messages": [first], "user_message": first, "params": {"tool_approval_mode": "ask"},
    })
    chat = response.raise_for_status().json()["chat_id"]
    try:
        for index, ((_, reply), message) in enumerate(zip(ids, messages)):
            request = None
            if index:
                request = asyncio.create_task(client.post("/api/chat/completions", json={
                    "model": model, "machine_id": machine, "chat_id": chat, "id": reply,
                    "stream": False, "messages": [message], "user_message": message,
                    "params": {"tool_approval_mode": "ask"},
                }))
            def allow_read(event, _output):
                return command_verified(event, "Get-Content -LiteralPath notes.txt", workspace)

            def allow_edit(event, output):
                return (allow_read(event, output) or edit_verified(event, output, note, marker, replacement) or
                        (note.read_text(encoding="utf-8").strip() == marker
                         and command_verified(event, edit_command, workspace)))

            def allow_test(event, _output):
                return (allow_read(event, _output) or
                        (note.read_text(encoding="utf-8").strip() == replacement
                        and check.read_text(encoding="utf-8") == script
                        and command_verified(event, "python -B verify_fixture.py", workspace)))

            approval = {0: allow_read, 1: allow_edit, 2: allow_test}.get(index) if not chat_only else None
            result = await run_turn(client, chat, reply, request, approval)
            content = (result.get("content") or "").strip()
            calls = [item for item in result.get("output", []) if item.get("type") == "function_call"]
            completed = [item for item in calls if item.get("status") == "completed"]
            if chat_only or index == 3:
                expected = ("BEACON-23" if index == 0 else "HELLO-17") if chat_only else "HELLO-17"
                assert expected in content and not calls, "Latest conversational request failed"
            elif index == 0:
                assert marker in content and completed, "No actual read exposed the fixture marker"
            elif index == 1:
                assert completed and note.read_text(encoding="utf-8").strip() == replacement, "No verified edit"
                assert check.read_text(encoding="utf-8") == script, "Validation script changed"
            else:
                assert any(item.get("provider_data", {}).get("exitCode") == 0 and
                           "CODEX_FIXTURE_OK" in item["provider_data"].get("aggregatedOutput", "")
                           for item in completed), "No completed validation command"
            print(f"PASS WebUI Codex turn {index + 1} ({len(completed)} completed tools)", flush=True)
    finally:
        users = {item["id"] for item in (await history(client, chat)).values() if item["role"] == "user"}
        if users and users <= {user_id for user_id, _ in ids}:
            await client.post(f"/api/tasks/chat/{chat}/stop")
            (await client.delete(f"/api/v1/chats/{chat}")).raise_for_status()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", default="local-codex-pilot")
    parser.add_argument("--terminal-port", type=int, help="Register a loopback Codex test terminal before verification.")
    parser.add_argument("--chat-only", action="store_true")
    args = parser.parse_args()
    async with httpx.AsyncClient(base_url=WEBUI, trust_env=False, timeout=130) as client:
        auth = await client.post("/api/v1/auths/signin", json={
            "email": "local-ai-smoke@example.com", "password": "synthetic-check",
        })
        client.headers["Authorization"] = "Bearer " + auth.raise_for_status().json()["token"]
        if args.terminal_port:
            state = FIXTURE_ROOT.parent / f"codex-terminal-{args.terminal_port}"
            key = (state / "open-terminal-key.txt").read_text(encoding="utf-8").strip()
            settings = "/api/v1/configs/machines"
            active = (await client.get(settings)).raise_for_status().json()["MACHINE_CONNECTIONS"] or []
            entries = [row for row in active if row.get("id") != args.machine]
            entries.append({
                "id": args.machine, "name": "Windows Codex (verification)",
                "url": f"http://host.docker.internal:{args.terminal_port}", "key": key,
                "auth_type": "bearer", "config": {"access_grants": []},
            })
            (await client.post(settings, json={"MACHINE_CONNECTIONS": entries})).raise_for_status()
        models = (await client.get("/api/models", params={"machine_id": args.machine})).raise_for_status().json()["data"]
        model = next(item["id"] for item in models if item["id"].startswith(f"agent:{args.machine}:codex:"))
        for _ in range(1 if args.chat_only else 2):
            await exercise(client, args.machine, model, args.chat_only)


if __name__ == "__main__":
    asyncio.run(main())
