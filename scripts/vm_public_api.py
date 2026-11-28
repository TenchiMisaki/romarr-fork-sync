"""Authenticate only the VM publisher's HTTPS reads of the two public repositories."""

import base64
from contextvars import ContextVar
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit
import urllib.request

from scripts.acceptance_receipts import AcceptanceReceiptBlocked

_API = "https://api.github.com"
_FORK = "/repos/TenchiMisaki/romarr"
_UPSTREAM = "/repos/BlizzHacker/romarr"
_REPOSITORY_ID = 1450491734
_PERMISSIONS = {"actions": "read", "contents": "read", "metadata": "read"}
_token = ContextVar("vm_public_api_token", default=None)


class _RejectRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise AcceptanceReceiptBlocked("Unexpected GitHub API redirect")


def _base64url(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=")


def _request(path, bearer, payload=None):
    headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {bearer}",
               "X-GitHub-Api-Version": "2026-03-10"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(_API + path, data=data, headers=headers)
    with urllib.request.build_opener(_RejectRedirects()).open(request, timeout=15) as response:
        raw = response.read(64_001)
        if len(raw) > 64_000:
            raise AcceptanceReceiptBlocked("GitHub credential response exceeds limit")
    return json.loads(raw)


def enable_vm_public_reads(credentials):
    """Mint a read-only, fork-scoped token and keep it in this process."""
    try:
        config = json.loads((credentials / "repair-app.json").read_text(encoding="utf-8"))
        app_id = config["app_id"]
        installation_id = config["installation_id"]
        if (type(app_id) is not int or app_id <= 0
                or type(installation_id) is not int or installation_id <= 0):
            raise AcceptanceReceiptBlocked("Invalid VM GitHub App identity")
        now = int(time.time())
        claims = json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}).encode("ascii")
        unsigned = _base64url(b'{"alg":"RS256","typ":"JWT"}') + b"." + _base64url(claims)
        result = subprocess.run(
            ["/usr/bin/openssl", "dgst", "-sha256", "-sign", str(credentials / "repair-app.pem")],
            input=unsigned, capture_output=True, check=True, timeout=10,
        )
        jwt = (unsigned + b"." + _base64url(result.stdout)).decode("ascii")
        installation = _request(_FORK + "/installation", jwt)
        if (installation["id"] != installation_id or installation["app_id"] != app_id
                or installation["account"]["login"] != "TenchiMisaki"
                or installation["repository_selection"] != "selected"):
            raise AcceptanceReceiptBlocked("Unexpected VM GitHub App installation")
        reply = _request(f"/app/installations/{installation_id}/access_tokens", jwt,
                         {"repository_ids": [_REPOSITORY_ID], "permissions": _PERMISSIONS})
        token = reply["token"]
        if (reply["permissions"] != _PERMISSIONS or not isinstance(token, str)
                or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token)):
            raise AcceptanceReceiptBlocked("Invalid read-only GitHub App token response")
        repos = _request("/installation/repositories", token)
        if repos["total_count"] != 1 or [row["id"] for row in repos["repositories"]] != [_REPOSITORY_ID]:
            raise AcceptanceReceiptBlocked("VM GitHub App token scope differs")
        _token.set(token)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise AcceptanceReceiptBlocked("VM GitHub read credential could not be verified") from None


def authenticate_public_read(req):
    """Attach the scoped token only to fixed public GitHub API GET requests."""
    token = _token.get()
    if token is None or req.has_header("Authorization") or req.get_method() != "GET":
        return req
    target = urlsplit(req.full_url)
    if (target.scheme != "https" or target.netloc != "api.github.com"
            or not any(target.path == root or target.path.startswith(root + "/")
                       for root in (_FORK, _UPSTREAM))):
        return req
    headers = dict(req.header_items())
    headers["Authorization"] = "Bearer " + token
    return urllib.request.Request(req.full_url, headers=headers, method="GET")
