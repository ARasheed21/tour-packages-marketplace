"""GET /docs: the API's documentation, with "Try it out".

It is also served from the website's address, where a script could act as the signed-in visitor.
So the page may only run one exact version of Swagger UI, which the browser checks by its hash,
and may only talk to the API it came from. A new version needs new hashes:
`npm pack swagger-ui-dist@<version>`, then `openssl dgst -sha384 -binary <file> | base64`."""

import base64
import hashlib
import json

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

_VERSION = "5.36.0"
_FROM = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{_VERSION}"
_SCRIPT_HASH = "sha384-fUpRgC19yPykTqzdrUbdAg8NTiu16NEKf9U12J+IJWCg8/1mEI8f2+PEIz60Wyd+"
_STYLE_HASH = "sha384-z/AtSaOHGn5MJ5auAHXUypohywlIWLBZo1jeGmhdpVIbCnFhxAH92cwdV41oyINc"


def install_api_docs(app: FastAPI) -> None:
    start = (
        f"SwaggerUIBundle({{url: {json.dumps(app.openapi_url)}, dom_id: '#swagger-ui', "
        "deepLinking: true, presets: [SwaggerUIBundle.presets.apis]});"
    )
    start_hash = base64.b64encode(hashlib.sha256(start.encode()).digest()).decode()
    policy = (
        f"default-src 'none'; script-src {_FROM}/swagger-ui-bundle.js 'sha256-{start_hash}'; "
        f"style-src {_FROM}/swagger-ui.css 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{app.title}</title>
<link rel="stylesheet" href="{_FROM}/swagger-ui.css"
  integrity="{_STYLE_HASH}" crossorigin="anonymous">
</head>
<body>
<div id="swagger-ui"></div>
<script src="{_FROM}/swagger-ui-bundle.js"
  integrity="{_SCRIPT_HASH}" crossorigin="anonymous"></script>
<script>{start}</script>
</body>
</html>
"""

    @app.get("/docs", include_in_schema=False)
    async def docs() -> HTMLResponse:
        return HTMLResponse(page, headers={"Content-Security-Policy": policy})
