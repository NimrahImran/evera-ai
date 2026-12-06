"""Vercel entry point: Vercel runs this file as a Python serverless function."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _build():
    """Wrap the FastAPI app so the request path always starts with /api.
    The FastAPI object stays inside this function, so Vercel uses the wrapper."""
    from evera.app import app as inner

    async def asgi(scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path") or "/"
            if path.startswith("/api/index.py"):
                path = path[len("/api/index.py"):] or "/"
            if not path.startswith("/api/") and path != "/api":
                path = "/api" + (path if path.startswith("/") else "/" + path)
            scope = {**scope, "path": path, "raw_path": path.encode(), "root_path": ""}
        await inner(scope, receive, send)

    return asgi


app = _build()
