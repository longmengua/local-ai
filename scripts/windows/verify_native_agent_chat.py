"""Check actual ACP tool events via the same saved chats as Open WebUI."""
import argparse
import re
import time
import uuid

import httpx

MACHINE = "local-windows-agent"
CASES = (
    ("local-ai/pyproject.toml",
     "What Python version does the Local AI project require? Check its pyproject.toml.", r"3\.12"),
    ("local-ai/deployment/open-webui.compose.yml",
     "What port does Local AI publish for Open WebUI in deployment/open-webui.compose.yml?", "3000"),
)
LUMIX_CASES = (
    ("LumiX/README.md", "Read the LumiX README. What frontend framework does it list?", "React"),
    ("LumiX/LUMIX_CTO_CEO_PROGRESS_REPORT.html",
     "幫我看一下LUMIX專案目前開發進度到哪", "外部.{0,45}(送[單单]|Binance)"),
    ("LumiX/LUMIX_CTO_CEO_PROGRESS_REPORT.html",
     ("幫我看lumix專案進度", "專案整體的概況，我記得有一個HTML",
      "應該是在user/project 你找看看"), "外部.{0,45}(送[單单]|Binance)"),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--include-lumix", action="store_true", help="Check the sibling LumiX repository as well.")
    args = parser.parse_args()
    with httpx.Client(base_url="http://127.0.0.1:3000", trust_env=False, timeout=65) as client:
        auth = client.post("/api/v1/auths/signin", json={
            "email": "local-ai-smoke@example.com", "password": "synthetic-check",
        }).raise_for_status().json()
        client.headers["Authorization"] = f"Bearer {auth['token']}"
        models = client.get("/api/models", params={"machine_id": MACHINE}).raise_for_status().json()["data"]
        model = next(entry["id"] for entry in models if entry["id"].startswith(f"agent:{MACHINE}:opencode:"))
        for path, question, expected in (LUMIX_CASES + CASES if args.include_lumix else CASES):
            turns = (question,) if isinstance(question, str) else question
            user_ids = [str(uuid.uuid4()) for _ in turns]
            reply_ids = [str(uuid.uuid4()) for _ in turns]
            messages = [
                {"id": user_id, "role": "user", "content": turn, "childrenIds": [], "models": [model],
                 "parentId": reply_ids[index - 1] if index else None}
                for index, (turn, user_id) in enumerate(zip(turns, user_ids))
            ]
            first = messages[0]
            saved = client.post("/api/v1/chats/new", json={"chat": {
                "title": f"Native agent verification: {path}", "models": [model], "machine_id": MACHINE,
                "history": {"messages": {first["id"]: first}, "currentId": first["id"]}, "messages": [first],
            }}).raise_for_status().json()["id"]
            reply_id = reply_ids[0]
            reads = []
            try:
                for message, reply_id in zip(messages, reply_ids):
                    client.post("/api/chat/completions", json={
                        "model": model, "machine_id": MACHINE, "chat_id": saved, "id": reply_id,
                        "stream": False, "messages": [message], "user_message": message,
                    }).raise_for_status()
                    for _ in range(30):
                        chat = client.get(f"/api/v1/chats/{saved}").raise_for_status().json()["chat"]
                        reply = chat["history"]["messages"].get(reply_id, {})
                        if reply.get("done"):
                            break
                        time.sleep(1)
                    assert reply.get("done"), (path, "turn did not finish")
                    reads.extend(
                        location.get("path", "").replace("\\", "/")
                        for item in reply.get("output", [])
                        if item.get("name") == "read" and item.get("status") == "completed"
                        and not item.get("provider_data", {}).get("rawOutput", {}).get("error")
                        for location in item.get("provider_data", {}).get("locations", [])
                    )
                assert reply.get("done") and any(item.casefold().endswith(path.casefold()) for item in reads), (
                    path, reads, [(item.get("name"), item.get("status")) for item in reply.get("output", [])],
                )
                answer = reply.get("content", "")
                assert re.search(expected, answer, flags=re.IGNORECASE), (
                    path, "answer lacked expected evidence", answer[:400],
                )
                print(f"PASS {path} ({len(turns)} turns)", flush=True)
            finally:
                chat = client.get(f"/api/v1/chats/{saved}").raise_for_status().json()["chat"]
                users = {item["id"] for item in chat["history"]["messages"].values() if item["role"] == "user"}
                if users and users <= set(user_ids):
                    if not chat["history"]["messages"].get(reply_id, {}).get("done"):
                        client.post(f"/api/tasks/chat/{saved}/stop").raise_for_status()
                    client.delete(f"/api/v1/chats/{saved}").raise_for_status()


if __name__ == "__main__":
    main()
