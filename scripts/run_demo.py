"""Serve the precomputed demo locally without the inference services."""
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import json,os

class Portal(SimpleHTTPRequestHandler):
    def do_GET(self):
        url=urlsplit(self.path)
        if url.path=="/studies":
            self.send_response(302)
            self.send_header("Location","/portal/?"+url.query)
            self.end_headers()
        elif url.path=="/auth/session":
            self.send_response(401)
            self.end_headers()
        elif url.path=="/workspace/config":
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"registration":True}).encode())
        elif url.path.startswith("/portal/"):
            self.path=self.path[len("/portal"):]
            super().do_GET()
        else:
            self.send_error(404)

root=Path(__file__).resolve().parents[1]/"web"/"out"
ThreadingHTTPServer(("127.0.0.1",int(os.getenv("PORTAL_TEST_PORT","3000"))),lambda *args:Portal(*args,directory=root)).serve_forever()
