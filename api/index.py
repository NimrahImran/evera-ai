"""Vercel entry point: Vercel runs this file as a Python serverless function."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


NOT_FOUND = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Page not found · Evera</title>
<link rel="icon" href="/icon-192.png" type="image/svg+xml"></head>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#0A0B0E;color:#F3F1EC;font-family:Inter,system-ui,sans-serif;text-align:center">
<div><img src="/icon-192.png" alt="" width="56" height="56"><h1 style="font-size:32px;margin:18px 0 8px">This page doesn't exist</h1>
<p style="color:#A7A9B2;margin:0 0 24px">The link may be wrong or the page has moved.</p>
<a href="/" style="background:#C9A35C;color:#111;padding:12px 22px;border-radius:999px;text-decoration:none;font-weight:600">Back to Evera</a></div>
</body></html>""".encode()


def _build():
    """Wrap the FastAPI app so the request path always starts with /api.
    The FastAPI object stays inside this function, so Vercel uses the wrapper."""
    from evera.app import app as inner

    async def asgi(scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path") or "/"
            if path.startswith("/api/index.py"):
                path = path[len("/api/index.py"):] or "/"
                if not path.startswith("/api"):
                    path = "/api" + path
            if not path.startswith("/api/") and path != "/api":
                # Not an API call and not a static file: show a friendly page instead of JSON.
                await send({"type": "http.response.start", "status": 404,
                            "headers": [(b"content-type", b"text/html; charset=utf-8")]})
                await send({"type": "http.response.body", "body": NOT_FOUND})
                return
            scope = {**scope, "path": path, "raw_path": path.encode(), "root_path": ""}
        await inner(scope, receive, send)

    return asgi


app = _build()
