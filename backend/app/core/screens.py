"""On a server the API also delivers the built screens (SCREENS_DIR), so both have one address and one version. In development
Vite does it and this is off."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from app.core.config import settings
from app.core.exceptions import NotFoundError

FOREVER = {"Cache-Control": "public, max-age=31536000, immutable"}         # the name of these files changes with their content
ASK = {"Cache-Control": "no-cache"}                                        # after an update the browser takes the new pages at once


def mount(app: FastAPI, folder: str) -> None:
    """After every other address: what is no address of the API and no file is a page of the screens."""
    if not folder:
        return
    root = Path(folder).resolve()
    if not (root / "index.html").is_file():
        raise RuntimeError(f"SCREENS_DIR has no built screens: {folder}")
    api = settings.api_prefix.strip("/")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def screen(path: str):
        if path == api or path.startswith(f"{api}/"):
            raise NotFoundError("There is no such address.")
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            return FileResponse(file, headers=FOREVER if path.startswith("assets/") else ASK)
        if path.startswith("assets/"):
            raise NotFoundError("This page is of an older version. Reload it.")
        return FileResponse(root / "index.html", headers=ASK)
