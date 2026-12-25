"""Isolated loopback preview. Hand off sign-in and old links to the unchanged portal."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
from pathlib import Path

class Preview(SimpleHTTPRequestHandler):
    def list_directory(self, path):
        self.send_error(404)

    def log_message(self, *args):
        pass

    def send_head(self):
        url=urlsplit(self.path)
        target=None
        if url.path in ("/", "/portal"):
            target="/portal/"
        elif url.path in ("/portal/sign-in","/portal/sign-in/") or (
                url.path=="/portal/" and set(parse_qs(url.query,keep_blank_values=True)) &
                {"expired","page","status","study","sid","subject","job"}):
            target="http://localhost:3000/portal/"
        elif url.path in ("/studies","/worklist","/upload"):
            target="http://localhost:3000"+url.path
        if target:
            self.send_response(302)
            self.send_header("Location",target+("?" + url.query if url.query else ""))
            self.end_headers()
            return None
        if not url.path.startswith("/portal/"):
            self.send_error(404)
            return None
        self.path=self.path[len("/portal"):]
        return super().send_head()

    def end_headers(self):
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
        super().end_headers()

if __name__=="__main__":
    assert Path("/site/index.html").is_file()
    ThreadingHTTPServer(("0.0.0.0",8000),lambda *args: Preview(*args,directory="/site")).serve_forever()