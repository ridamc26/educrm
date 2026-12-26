"""Small local servers that speak the providers' protocols, so live code is really exercised."""
import json
import socketserver
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer


class FakeApi:
    """Records requests and answers like Meta or Exotel."""

    def __init__(self, answers):
        self.requests, self.answers = [], answers
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
                kind = self.headers["Content-Type"]
                body = json.loads(raw) if "json" in kind else dict(urllib.parse.parse_qsl(raw))
                fake.requests.append({"path": self.path, "body": body, "auth": self.headers["Authorization"]})
                status, answer = next((a for part, a in fake.answers.items() if part in self.path), (404, {}))
                data = json.dumps(answer).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _Lines(socketserver.StreamRequestHandler):
    def say(self, line):
        self.wfile.write((line + "\r\n").encode())

    def hear(self):
        return self.rfile.readline().decode("utf-8", "replace").rstrip("\r\n")


class FakeMail:
    """One mailbox with SMTP and IMAP on two ports."""

    def __init__(self, inbox=()):
        self.sent, self.inbox, self.seen = [], list(inbox), set()
        fake = self

        class Smtp(_Lines):
            def handle(self):
                self.say("220 fake")
                while line := self.hear():
                    word = line.split()[0].upper()
                    if word == "DATA":
                        self.say("354 go")
                        data = []
                        while (part := self.hear()) != ".":
                            data.append(part)
                        fake.sent.append("\n".join(data))
                        self.say("250 ok")
                    elif word == "QUIT":
                        self.say("221 bye")
                        return
                    else:
                        self.say("250 fake" if word in ("EHLO", "HELO") else "250 ok")

        class Imap(_Lines):
            def handle(self):
                self.say("* OK fake IMAP4rev1")
                while line := self.hear():
                    tag, word, *rest = line.split(" ", 2)
                    word, rest = word.upper(), rest[0] if rest else ""
                    if word == "CAPABILITY":
                        self.say("* CAPABILITY IMAP4rev1")
                    elif word == "SELECT":
                        self.say(f"* {len(fake.inbox)} EXISTS")
                    elif word == "SEARCH":
                        self.say("* SEARCH " + " ".join(str(i + 1) for i in range(len(fake.inbox)) if i not in fake.seen))
                    elif word == "FETCH":
                        i = int(rest.split()[0])
                        raw = fake.inbox[i - 1]
                        self.wfile.write(f"* {i} FETCH (RFC822 {{{len(raw)}}}\r\n".encode() + raw + b")\r\n")
                    elif word == "STORE":
                        fake.seen.add(int(rest.split()[0]) - 1)
                    elif word == "LOGOUT":
                        self.say("* BYE")
                        self.say(f"{tag} OK done")
                        return
                    self.say(f"{tag} OK done")

        class Server(socketserver.ThreadingTCPServer):
            allow_reuse_address, daemon_threads = True, True

        self.servers = [Server(("127.0.0.1", 0), h) for h in (Smtp, Imap)]
        self.smtp, self.imap = (f"127.0.0.1:{s.server_address[1]}" for s in self.servers)
        for s in self.servers:
            threading.Thread(target=s.serve_forever, daemon=True).start()

    def close(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()
