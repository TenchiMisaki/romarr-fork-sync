from urllib.request import Request

from scripts import vm_public_api


def test_vm_read_token_is_only_attached_to_allowed_github_gets():
    old = vm_public_api._token.set("fixture-token")
    try:
        for url in ("https://api.github.com/repos/TenchiMisaki/romarr/actions/runs/42",
                    "https://api.github.com/repos/BlizzHacker/romarr/git/ref/heads/main"):
            request = vm_public_api.authenticate_public_read(Request(url))
            assert request.get_header("Authorization") == "Bearer fixture-token"
        for url in ("http://api.github.com/repos/TenchiMisaki/romarr",
                    "https://api.github.com.evil.example/repos/TenchiMisaki/romarr",
                    "https://api.github.com/repos/TenchiMisaki/romarr-fork-sync"):
            assert not vm_public_api.authenticate_public_read(Request(url)).has_header("Authorization")
        write = Request("https://api.github.com/repos/TenchiMisaki/romarr/git/refs", method="POST")
        assert not vm_public_api.authenticate_public_read(write).has_header("Authorization")
        explicit = Request("https://api.github.com/repos/TenchiMisaki/romarr", headers={"Authorization": "Bearer existing"})
        assert vm_public_api.authenticate_public_read(explicit) is explicit
    finally:
        vm_public_api._token.reset(old)
