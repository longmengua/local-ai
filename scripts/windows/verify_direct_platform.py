"""Run Chrome DOM and native window probes without giving them real user data."""

import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

from local_ai.events import Journal
from local_ai.tools import (
    Args,
    BrowserDownload,
    BrowserFill,
    BrowserTarget,
    BrowserUrl,
    Command,
    ProcessId,
    WindowControl,
    WindowFill,
    WindowTarget,
    WorkspaceTools,
    digest,
)


async def browser_fixture(tools, workspace):
    marker = uuid4().hex[:12]
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def send(self, content, attachment=False):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            if attachment:
                self.send_header("Content-Disposition", 'attachment; filename="fixture.txt"')
            self.end_headers()
            self.wfile.write(content.encode())

        def do_GET(self):
            if self.path == "/download":
                self.send(marker, attachment=True)
            else:
                self.send('<form method="post"><input name="code" id="code"><button id="submit">送出</button></form>'
                          '<a id="download" href="/download">下載</a><p>' + marker + '</p>')

        def do_POST(self):
            data = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            seen.append(data)
            self.send('<p>已收到 ' + marker + '</p><a id="download" href="/download">下載</a>')

        def log_message(self, _message, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/"
        opened = await tools.browser_navigate(BrowserUrl(url=url), False)
        assert opened["http_status"] == 200 and marker in opened["text"]
        assert (await tools.browser_fill(BrowserFill(selector="#code", value=marker), False))["verified"]
        await tools.browser_click(BrowserTarget(selector="#submit"), False)
        observed = await tools.browser_read(Args(), False)
        assert seen == ["code=" + marker] and "已收到 " + marker in observed["text"]
        result = await tools.browser_download(BrowserDownload(selector="#download", path="download.txt"), False)
        assert result["verified"] and digest((workspace / "download.txt").read_bytes()) == digest(marker.encode())
        return {"status": "PASS", "dom_verified": True, "server_received": True, "sha256": result["after_sha256"]}
    finally:
        await tools.browser.close()
        await asyncio.to_thread(server.shutdown)
        server.server_close()


async def windows_fixture(tools, workspace):
    script = workspace / "test-window.ps1"
    proof = workspace / "value.txt"
    marker = uuid4().hex[:12]
    script.write_text("""
Add-Type -AssemblyName PresentationFramework
[xml]$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Title="Local AI synthetic UI fixture" Width="360" Height="190" Topmost="True">
  <StackPanel Margin="20">
    <TextBox AutomationProperties.AutomationId="ProbeEntry" />
    <Button AutomationProperties.AutomationId="ProbeRead" Content="Store" Margin="0,12,0,0" />
  </StackPanel>
</Window>
"@
$window = [Windows.Markup.XamlReader]::Load([Xml.XmlNodeReader]::new($xaml))
$entry = $window.Content.Children[0]
$button = $window.Content.Children[1]
$button.Add_Click({ [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'value.txt'), $entry.Text); $window.Title = 'Value stored' })
$window.Add_ContentRendered({ $null = $window.Activate(); $null = $entry.Focus() })
[void]$window.ShowDialog()
""", encoding="utf-8-sig")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    started = await tools.start(Command(executable=str(shell), arguments=["-NoProfile", "-STA", "-ExecutionPolicy",
                                                                          "RemoteSigned", "-File", str(script)]), False)
    identifier = ProcessId(process_id=started["process_id"])
    try:
        for _ in range(20):
            found = await tools.window_find(identifier, False)
            if found["verified"]:
                break
            await asyncio.sleep(.25)
        assert found["verified"], "No window for the owned process"
        target = WindowTarget(process_id=identifier.process_id, handle=found["handle"])
        view = await tools.window_read(target, False)
        (workspace / "uia-controls.json").write_text(json.dumps(view, ensure_ascii=False, indent=2), encoding="utf-8")
        entries = [row for row in view["controls"] if row["type"] == "ControlType.Edit" and row["id"]]
        buttons = [row for row in view["controls"] if row["name"] == "Store" and row["id"]]
        assert len(entries) == len(buttons) == 1, "Expected one edit and one Store control with automation IDs"
        entry, button = entries[0], buttons[0]
        assert (await tools.window_focus(target, False))["verified"], "Windows did not grant foreground focus"
        filled = await tools.window_fill(WindowFill(**target.model_dump(), control_id=entry["id"], value=marker), False)
        assert filled["verified"], "UI Automation did not return the expected textbox value"
        await tools.window_invoke(WindowControl(**target.model_dump(), control_id=button["id"]), False)
        for _ in range(20):
            if proof.exists():
                break
            await asyncio.sleep(.1)
        assert proof.read_text() == marker, "Independent proof file differed from the submitted value"
        return {"status": "PASS", "uia": True, "independent_sha256": digest(proof.read_bytes())}
    finally:
        await tools.stop_all()


async def main(root):
    workspace = root / "surface-fixture"
    workspace.mkdir()
    state = root / "surface-state"
    tools = WorkspaceTools(workspace, Journal(state / "probe.sqlite3"), "surface", state)
    outcomes = {}
    for label, case in (("chrome", browser_fixture), ("windows_uia", windows_fixture)):
        try:
            outcomes[label] = await case(tools, workspace)
        except Exception as error:  # noqa: BLE001 - preserve independent test evidence for both platforms
            outcomes[label] = {"status": "FAIL", "reason": f"{type(error).__name__}: {error}"}
        (root / "platform.json").write_text(json.dumps(outcomes, ensure_ascii=False, indent=2), encoding="utf-8")
    return int(any(item["status"] != "PASS" for item in outcomes.values()))


if __name__ == "__main__":
    sys.exit(asyncio.run(main(Path(sys.argv[1]).resolve())))
