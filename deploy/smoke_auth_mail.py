"""Local SMTP sink for isolated signup smoke; never relays messages."""

from email.parser import BytesParser
from email.utils import getaddresses
import json
from pathlib import Path
import socketserver
from threading import Lock

mail_lock = Lock()


class SMTP(socketserver.StreamRequestHandler):
    def handle(self):
        def reply(value):
            self.wfile.write((value + "\r\n").encode())
            self.wfile.flush()

        reply("220 synthetic smoke SMTP")
        while line := self.rfile.readline():
            command = line.decode().strip().upper()
            if command.startswith(("EHLO", "HELO")):
                reply("250 synthetic")
            elif command == "DATA":
                reply("354 send message")
                lines = []
                while (line := self.rfile.readline()) and line != b".\r\n":
                    lines.append(line[1:] if line.startswith(b"..") else line)
                raw = b"".join(lines)
                message = BytesParser().parsebytes(raw)
                # Concurrent synthetic worker mail must not replace a signup code.
                with mail_lock:
                    path = Path("/state/auth-mail.json")
                    messages = json.loads(path.read_text()) if path.exists() else {}
                    for _, recipient in getaddresses(message.get_all("To", [])):
                        messages[recipient] = raw.decode()
                    temporary = path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(messages), encoding="utf-8")
                    temporary.replace(path)
                reply("250 stored locally")
            elif command == "QUIT":
                reply("221 bye")
                return
            else:
                reply("250 OK")


with socketserver.ThreadingTCPServer(("0.0.0.0", 1025), SMTP) as server:
    server.serve_forever()
