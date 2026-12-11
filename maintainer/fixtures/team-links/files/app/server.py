"""Server-rendered team links portal."""
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer

from app.forms import parse_form_body
from app.links import LinkStore, LinkValidationError

DEFAULT_STORE = LinkStore()


def render_links_page(store, error=None):
    items_html = "".join(
        f'<li class="link-item"><a href="{item["url"]}">{item["title"]}</a></li>'
        for item in store.list_links()
    )
    error_html = f'<p role="alert">{error}</p>' if error else ""
    return (
        '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
        "<title>Shared links – Team portal</title></head>"
        '<body><header><nav aria-label="Main"><ul>'
        '<li><a href="/">Home</a></li><li><a href="/links">Shared links</a></li>'
        "</ul></nav></header>"
        "<main><h1>Shared links</h1>"
        f"{error_html}"
        '<form method="post" action="/links">'
        '<label>Title <input name="title" required></label>'
        '<label>URL <input name="url" required></label>'
        '<button type="submit">Add link</button>'
        "</form>"
        f"<ul>{items_html}</ul></main></body></html>"
    )


def handle_request(store, method, path, body=""):
    """Dispatch an HTTP request and return (status_code, headers_dict, body_text)."""
    if method == "GET" and path == "/":
        html = (
            '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            "<title>Home – Team portal</title></head>"
            '<body><header><nav aria-label="Main"><ul>'
            '<li><a href="/">Home</a></li><li><a href="/links">Shared links</a></li>'
            "</ul></nav></header>"
            f"<main><h1>Home</h1><p>{escape('Welcome to the team portal.')}</p></main></body></html>"
        )
        return 200, {"Content-Type": "text/html; charset=utf-8"}, html
    if method == "GET" and path == "/links":
        return 200, {"Content-Type": "text/html; charset=utf-8"}, render_links_page(store)
    if method == "POST" and path == "/links":
        form = parse_form_body(body)
        try:
            store.add(form.get("title", ""), form.get("url", ""))
        except LinkValidationError as exc:
            return 400, {"Content-Type": "text/html; charset=utf-8"}, render_links_page(store, str(exc))
        return 303, {"Location": "/links"}, ""
    return 404, {"Content-Type": "text/plain; charset=utf-8"}, "Not Found"


class Handler(BaseHTTPRequestHandler):
    store = DEFAULT_STORE

    def do_GET(self):
        status, headers, text = handle_request(self.store, "GET", self.path)
        self._send(status, headers, text)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        status, headers, text = handle_request(self.store, "POST", self.path, raw)
        self._send(status, headers, text)

    def _send(self, status, headers, text):
        data = text.encode("utf-8")
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
