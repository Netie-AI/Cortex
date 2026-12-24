"""The sign-in gate as it is after the join: the lines that ``docs/COMPANY_APP_7.md`` gives the joiner, and nothing else.

Until they are in ``signin.py``, the tests put them there for themselves. Once they are, ``joined`` changes nothing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

from starlette.responses import RedirectResponse

from CortexOS.crew import signin

APP_FILE = re.compile(r"/apps/[a-z0-9-]{3,48}/~[A-Za-z0-9_-]{32}/.*")
WORDS = "four plain words here"


def joined(patch: Any) -> None:
    patch.setattr(signin, "PARTS", tuple(dict.fromkeys((*signin.PARTS, "/crew/apps", "/apps"))))
    if hasattr(signin, "_APP_FILE"):
        return
    was = signin.Gate._refusal

    def refusal(scope: Any, headers: Any, host: str, method: str, path: str, person: Any) -> Any:
        if method in signin.SAFE and APP_FILE.fullmatch(path) and not scope.get("root_path"):
            return None  # its own files: the pass in the address is the key, a sandbox sends no cookie
        no = was(scope, headers, host, method, path, person)
        if person is None and method == "GET" and path.startswith("/apps/") and isinstance(no, RedirectResponse):
            return RedirectResponse(f"/signin?to={quote(path, safe='')}", 303, {"Cache-Control": "no-store"})
        return no

    patch.setattr(signin.Gate, "_refusal", staticmethod(refusal))


def people(folder: Path, patch: Any) -> tuple[signin.SigninStore, dict[str, str]]:
    """Olga (owner), Ben and Ann (members) and Vic (viewer), each with the cookie of a session."""
    patch.setenv("CREW_SIGNIN", "1")
    patch.setattr(signin, "SCRYPT_N", 2**10)
    patch.setattr(signin, "SCRYPT_P", 1)
    store = signin.SigninStore(folder)
    code = store.new_setup_code()
    first = store.setup(code, "Olga Owner", "olga@x.example", WORDS, "here")
    out = {"olga": first}
    for name, role in (("ben", "member"), ("ann", "member"), ("vic", "viewer")):
        link = store.make_link(first.id, role)
        out[name] = store.join(link["token"], f"{name.title()} {role.title()}", f"{name}@x.example", WORDS)[0]
    # A viewer starts without Money and then has no apps at all (test_crew_trust). Vic was given it, so the viewer's other rules are what is asked.
    store.set_rights(out["vic"].id, money=True)
    return store, {k: store.open_session(p)[0] for k, p in out.items()}
