"""Real HTTPS authentication-rejection fixture for the scoped Git subprocess."""
import argparse
import asyncio
import json
import ssl
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from local_ai import git_tools

CERTIFICATE = """
from datetime import datetime, timedelta, UTC
from ipaddress import ip_address
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Local AI Git Test")])
now = datetime.now(UTC)
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).serial_number(x509.random_serial_number())
        .public_key(key.public_key()).not_valid_before(now - timedelta(minutes=2)).not_valid_after(now + timedelta(hours=1))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True).sign(key, hashes.SHA256()))
Path("cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
Path("key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                             serialization.NoEncryption()))
"""


async def run(python: Path) -> dict:
    with TemporaryDirectory(prefix="local-ai-git-auth-") as temporary:
        root = Path(temporary)
        await asyncio.to_thread(subprocess.run, [str(python), "-c", CERTIFICATE], cwd=root, check=True, timeout=15)
        requests: list[tuple[str, bool]] = []

        class RequireAuth(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.path, "Authorization" in self.headers))
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="fixture"')
                self.end_headers()

            def log_message(self, _message, *_args):
                pass

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(root / "cert.pem", root / "key.pem")
        server = ThreadingHTTPServer(("127.0.0.1", 0), RequireAuth)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            result = await git_tools.git(root, "-c", "credential.helper=", "-c", "http.sslBackend=openssl",
                                         "-c", f"http.sslCAInfo={root / 'cert.pem'}",
                                         "ls-remote", f"https://127.0.0.1:{server.server_port}/fixture.git")
        finally:
            server.shutdown()
            server.server_close()
            worker.join()
        assert not result["verified"] and result["exit_code"] != 0
        assert requests and not any(credential for _, credential in requests), result["stderr"]
        assert "terminal prompts disabled" in result["stderr"].lower() or "authentication failed" in result["stderr"].lower()
        return {"status": "PASS", "actual_http_status": 401, "git_exit_code": result["exit_code"],
                "requests": len(requests), "credentials_submitted": False, "diagnostic": result["stderr"].strip()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--certificate-python", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(asyncio.run(run(args.certificate_python)), indent=2), encoding="utf-8")
