"""Upload one file through the media API, the way the website will (M§8), and print the result.

    python scripts/upload_media.py photo.jpg --api https://.../api/v1 --token <access token>
    python scripts/upload_media.py photo.jpg --tour <tour id>      # and add it to a draft tour

Works in both modes: a direct upload posts the form to the bucket, a proxy upload PUTs the file
to the API. The token is an access token, as `POST /auth/login` returns it; TOKEN works too.
"""

import argparse
import mimetypes
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

mimetypes.add_type("image/webp", ".webp")


def upload(
    api: str, token: str, path: Path, purpose: str, tour: str | None, timeout: float = 30.0
) -> dict[str, Any]:
    data = path.read_bytes()
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    auth = {"Authorization": f"Bearer {token}"}
    with httpx.Client(timeout=60) as http:
        created = http.post(
            f"{api}/media/uploads",
            headers=auth | {"Idempotency-Key": str(uuid.uuid4())},
            json={
                "purpose": purpose,
                "filename": path.name,
                "content_type": content_type,
                "size_bytes": len(data),
            },
        )
        _check(created)
        media_id, target = created.json()["media_id"], created.json()["upload"]
        print(f"created {media_id} ({target['mode']} upload)")
        if target["method"] == "POST":
            sent = http.post(
                target["url"],
                data=target["fields"],
                files={"file": (path.name, data, content_type)},
            )
            _check(sent)
            _check(http.post(f"{api}/media/{media_id}/complete", headers=auth))
        else:
            root = api.split("/api/", 1)[0]
            _check(http.put(root + target["url"], headers=auth, content=data))
        print("sent; waiting for processing", end="", flush=True)
        wait, deadline = 0.5, time.monotonic() + timeout
        while True:
            item = http.get(f"{api}/media/{media_id}", headers=auth)
            _check(item)
            body: dict[str, Any] = item.json()
            if body["status"] in ("ready", "failed") or time.monotonic() > deadline:
                break
            print(".", end="", flush=True)
            time.sleep(wait)
            wait = min(wait * 2, 4)
        print()
        if tour and body["status"] == "ready":
            added = http.post(
                f"{api}/provider/tours/{tour}/images",
                headers=auth,
                json={"media_id": media_id, "alt_text": path.stem},
            )
            _check(added)
            print(f"added to tour {tour} as image {added.json()['id']}")
        return body


def _check(response: httpx.Response) -> None:
    if response.is_error:
        sys.exit(
            f"{response.request.method} {response.request.url}: {response.status_code} "
            f"{response.text[:500]}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--api", default=os.environ.get("API", "http://localhost:8000/api/v1"))
    parser.add_argument("--token", default=os.environ.get("TOKEN"))
    parser.add_argument("--purpose", default="tour_photo")
    parser.add_argument("--tour", help="a draft tour of yours to add the photo to")
    args = parser.parse_args()
    if not args.token:
        sys.exit("Give --token (or TOKEN): an access token from POST /auth/login.")
    body = upload(args.api.rstrip("/"), args.token, args.file, args.purpose, args.tour)
    print(f"status: {body['status']}" + (f" ({body['error_code']})" if body["error_code"] else ""))
    for name, url in body["urls"].items():
        print(f"  {name}: {url}")


if __name__ == "__main__":
    main()
