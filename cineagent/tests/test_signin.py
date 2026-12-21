"""Exercise the browser callback and signed identities without an OpenAI account."""

import base64
import hashlib
import json
import threading
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from cineagent.llm import llm, signin


def grant():
    return {
        "scope": signin.SCOPES,
        "token_type": "Bearer",
        "expires_in": 3600,
        "access_token": "fake",
        "refresh_token": "rotating",
        "id_token": "identity",
    }


def test_browser_redirect(monkeypatch):
    urls = []
    workers = []

    def launch(url):
        args = parse_qs(urlsplit(url).query)
        urls.append(args)

        def callback():
            httpx.get(
                args["redirect_uri"][0],
                params={
                    "state": args["state"][0],
                    "code": "issued-code",
                    "client_id": "issued",
                },
                trust_env=False,
            )

        t = threading.Thread(target=callback)
        t.start()
        workers.append(t)
        return True

    monkeypatch.setattr(signin.webbrowser, "open", launch)
    issued, code, redirect = signin.browser_code(
        "host", None, "nonce", "verifier", False
    )
    workers[0].join()
    params = urls[0]
    assert params["redirect_uri"] == [redirect] and redirect.startswith(
        "http://127.0.0.1:"
    )
    assert (issued, code) == ("issued", "issued-code")
    assert params["agent_name_hint"] == ["CineAgent"]
    assert params["code_challenge"] == [
        base64.urlsafe_b64encode(hashlib.sha256(b"verifier").digest())
        .decode()
        .rstrip("=")
    ]
    assert "agent_name_hint" not in signin.authorization(
        "host", "issued", redirect, "a", "b", "c"
    )


@pytest.mark.parametrize(
    "query",
    [
        "state=wrong&code=x",
        "state=s&code=x&client_id=other",
        "state=s&error=access_denied",
        "state=s&code=x&code=y",
        "code=x",
    ],
)
def test_reject_callback(query):
    with pytest.raises(signin.PlanError):
        signin.validate_callback(query, "s", "issued")


def test_identity(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    claims = {
        "sub": "user",
        "aud": "client",
        "iss": signin.ISSUER,
        "exp": int(time.time()) + 180,
        "nonce": "random",
    }
    monkeypatch.setattr(
        jwt.PyJWKClient,
        "get_signing_key_from_jwt",
        lambda self, token: jwt.PyJWK.from_json(
            jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())
        ),
    )
    token = jwt.encode(claims, key, algorithm="RS256")
    assert (
        signin.identity(token, "client", "random")
        == hashlib.sha256(b"user").hexdigest()
    )
    with pytest.raises(signin.PlanError):
        signin.identity(token, "client", "wrong")
    with pytest.raises(jwt.InvalidAudienceError):
        signin.identity(token, "other", "random")
    with pytest.raises(jwt.ExpiredSignatureError):
        signin.identity(
            jwt.encode(dict(claims, exp=1), key, algorithm="RS256"), "client", "random"
        )


def test_permissions_and_refresh(monkeypatch):
    with pytest.raises(signin.PlanError):
        signin.Plan("client", "subject", dict(grant(), scope="openid"))
    plan = signin.Plan("client", "subject", dict(grant(), expires_in=1))

    def rotate(client, **args):
        assert client == "client" and args["refresh_token"] == "rotating"
        return dict(grant(), access_token="second", refresh_token="new")

    monkeypatch.setattr(signin, "exchange", rotate)
    assert plan.headers() == {"Authorization": "Bearer second"}
    assert plan.refresh == "new"
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, data, timeout: httpx.Response(
            200, request=httpx.Request("POST", url)
        ),
    )
    plan.logout()
    assert not plan.access and not plan.refresh


def test_registration_reuse(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    seen = []

    def browser(host, client, *args):
        seen.append((host, client))
        return "issued", "code", "redirect"

    monkeypatch.setattr(signin, "browser_code", browser)
    monkeypatch.setattr(signin, "identity", lambda *a: "hashed")
    monkeypatch.setattr(signin, "exchange", lambda *a, **kwargs: grant())
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert signin.sign_in().account == signin.sign_in().account
    assert seen == [(seen[0][0], None), (seen[0][0], "issued")]
    content = (tmp_path / "CineAgent" / "registrations.json").read_text()
    assert "rotating" not in content and "fake" not in content
    monkeypatch.setattr(signin, "identity", lambda *a: "other")
    with pytest.raises(signin.PlanError):
        signin.sign_in()


def test_terminal_stream():
    delta = 'data: {"type":"response.output_text.delta","delta":"answer"}'
    assert (
        llm.read_events([delta, 'data: {"type":"response.completed"}'], "id")
        == "answer"
    )
    for kind in ["response.failed", "response.incomplete", "error", "partial"]:
        with pytest.raises(signin.PlanError):
            llm.read_events([delta, "data: " + json.dumps({"type": kind})], "id")


def test_concurrent_refresh_preserves_unrotated_token(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import Mock

    plan = signin.Plan("client", "subject", dict(grant(), expires_in=0))
    renewed = grant()
    renewed.pop("refresh_token")
    exchange = Mock(return_value=renewed)
    monkeypatch.setattr(signin, "exchange", exchange)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda _: plan.headers(), range(16)))
    exchange.assert_called_once()
    assert plan.refresh == "rotating"
