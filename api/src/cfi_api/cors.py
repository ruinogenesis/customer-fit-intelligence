"""Calls from the ordering app's web build, served from another origin (T601).

A browser lets a page call this API from another origin only if the API's
answers say that origin may: CORS. The dashboard needs none, as Firebase
Hosting serves it and the API from one origin; the ordering app's web build
runs elsewhere (on dev, `flutter run -d chrome --web-port 5050`). APP_ORIGINS
lists the origins allowed, separated by spaces: each answer to one of them
names it in Access-Control-Allow-Origin, and a preflight (OPTIONS) also
lists the methods and headers it may send. Who may call what is still
cfi_api.access's to decide: this only lets the browser make the call.
"""

from flask import Flask, Response, request

METHODS = "GET, POST"
HEADERS = "Authorization, Content-Type"
MAX_AGE = 3600  # seconds a browser may keep a preflight's answer


def allow_origins(app: Flask, origins: object) -> None:
    """Answer the origins in APP_ORIGINS (None: none).

    Raises TypeError for a setting that is not text, and ValueError for an
    origin that is not scheme://host[:port], with nothing after it.
    """
    if origins is None:
        return
    if not isinstance(origins, str):
        raise TypeError("APP_ORIGINS must be text: origins separated by spaces")
    allowed = frozenset(origins.split())
    for origin in allowed:
        scheme, _, rest = origin.partition("://")
        if scheme not in ("http", "https") or not rest or "/" in rest:
            raise ValueError(f"{origin!r} is not an origin such as https://example.com")

    @app.after_request
    def answer(response: Response) -> Response:
        origin = request.headers.get("Origin")
        response.vary.add("Origin")
        if origin in allowed:
            response.headers["Access-Control-Allow-Origin"] = origin
            if request.method == "OPTIONS":
                response.headers["Access-Control-Allow-Methods"] = METHODS
                response.headers["Access-Control-Allow-Headers"] = HEADERS
                response.headers["Access-Control-Max-Age"] = str(MAX_AGE)
        return response
