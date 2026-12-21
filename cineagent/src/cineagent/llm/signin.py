"""Local OAuth client with optional Windows browser persistence."""

import base64
import hashlib
import json
import os
import secrets
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import RLock
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt

from . import credentials

ISSUER = "https://auth.openai.com"
ACCOUNTS = ISSUER + "/api/accounts/"
RESOURCE = "https://api.openai.com/v1"
DYNAMIC = "dynamic_agent_client"
DIRECT = "chatgpt.tokens.use.direct"
SCOPES = "openid profile email offline_access resource.invoke " + DIRECT
CALLBACK = "/auth/callback"


class PlanError(Exception):
    """Safe diagnostics for the interactive client, never include response bodies."""


class InvalidGrant(PlanError):
    """Refresh authorization is no longer valid."""


def auth_event(message):
    if os.getenv("CINE_TRACE") == "1":
        print(f"[Auth] {message}", flush=True)


def authorization(host, client, redirect, state, nonce, verifier, consent=False):
    digest = hashlib.sha256(verifier.encode()).digest()
    params = {
        "client_id": client or DYNAMIC,
        "ext_agent_host_id": host,
        "response_type": "code",
        "redirect_uri": redirect,
        "scope": SCOPES,
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
    }
    if not client:
        params["agent_name_hint"] = "CineAgent"
    if consent:
        params["prompt"] = "consent"
    return ACCOUNTS + "authorize?" + urlencode(params)


def validate_callback(query, state, client):
    params = parse_qs(query, keep_blank_values=True)
    if params.get("state") != [state]:
        raise PlanError("Sign-in state mismatch.")
    if "error" in params:
        raise PlanError(
            "Authorization was declined or unavailable. Check the selected account."
        )
    ids = params.get("client_id", [client])
    codes = params.get("code", [])
    if (
        len(ids) != 1
        or not ids[0]
        or ids[0] == DYNAMIC
        or (client and ids[0] != client)
    ):
        raise PlanError("Invalid client registration.")
    if len(codes) != 1 or not codes[0]:
        raise PlanError("Missing or ambiguous authorization code.")
    return ids[0], codes[0]


class Callback(BaseHTTPRequestHandler):
    timeout = 4

    def log_message(self, *args):
        # Even a standard access log would retain the authorization code.
        pass

    def do_GET(self):
        url = urlsplit(self.path)
        if self.headers.get("Host") != self.server.host or url.path != CALLBACK:
            self.send_error(404)
            return
        try:
            self.server.result = validate_callback(
                url.query, self.server.state, self.server.client
            )
            message = "Sign-in response received. Return to the CineAgent window to complete setup."
            self.send_response(200)
        except PlanError as exc:
            if parse_qs(url.query).get("state") == [self.server.state]:
                self.server.result = exc
            message = str(exc)
            self.send_response(400)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(message.encode())


def browser_code(host, client, nonce, verifier, consent, cancelled=None):
    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.host = "127.0.0.1:" + str(server.server_port)
        server.client = client
        server.state = secrets.token_urlsafe(32)
        server.result = None
        server.timeout = 1
        redirect = "http://" + server.host + CALLBACK
        url = authorization(
            host, client, redirect, server.state, nonce, verifier, consent
        )
        if not webbrowser.open(url):
            raise PlanError(
                "Could not open the default browser. Check browser settings and retry."
            )
        deadline = time.monotonic() + 600
        while server.result is None:
            if cancelled and cancelled.is_set():
                raise PlanError("Sign-in cancelled.")
            if time.monotonic() >= deadline:
                raise PlanError("Browser sign-in timed out. Start again.")
            server.handle_request()
        if isinstance(server.result, PlanError):
            raise server.result
        issued, code = server.result
        return issued, code, redirect


def identity(token, client, nonce):
    """Pin issuer and JWKS location. Never follow a key URL from the token."""
    keys = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=15)
    key = keys.get_signing_key_from_jwt(token)
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        issuer=ISSUER,
        audience=client,
        options={"require": ["exp", "sub", "nonce", "iss", "aud"]},
    )
    if claims["nonce"] != nonce or claims.get("azp", client) != client:
        raise PlanError("Identity verification failed.")
    return hashlib.sha256(claims["sub"].encode()).hexdigest()


def exchange(client, **grant):
    r = httpx.post(
        ACCOUNTS + "oauth/token",
        data={"client_id": client, "resource": RESOURCE, **grant},
        timeout=20,
    )
    if r.status_code != 200:
        if r.status_code in (400, 401):
            try:
                error = r.json().get("error")
            except (ValueError, AttributeError):
                error = None
            if isinstance(error, dict):
                error = error.get("code")
            if r.status_code == 401 or error in (
                "invalid_grant",
                "refresh_token_expired",
                "refresh_token_revoked",
                "refresh_token_reused",
            ):
                raise InvalidGrant("Please sign in again.")
        raise PlanError(
            f"Credential exchange failed (HTTP {r.status_code}). Please sign in again."
        )
    return r.json()


class Plan:
    def __init__(self, client, subject, tokens):
        self.client = client
        self.account = hashlib.sha256((client + ":" + subject).encode()).hexdigest()
        self.model = None
        self.effort = None
        self.subject = subject
        self.owner = None
        self.lock = RLock()
        self.refresh = self.access = None
        self.expires = 0
        if tokens is not None:
            self.update(tokens)

    @classmethod
    def restored(cls, owner, record):
        plan = cls(record["client"], record["subject"], None)
        plan.owner, plan.refresh, plan.model = owner, record["refresh"], record["model"]
        return plan

    def persist(self, owner):
        with self.lock:
            if credentials.save(
                owner, self.client, self.subject, self.refresh, self.model
            ):
                self.owner = owner
            elif self.owner:
                credentials.delete(owner)
                self.owner = None

    def select(self, model):
        with self.lock:
            if self.model != model:
                self.model = model
                if self.owner:
                    self.persist(self.owner)

    def update(self, tokens):
        if DIRECT not in tokens.get("scope", "").split():
            raise PlanError(
                "Signed in without plan access. Enable sharing in ChatGPT settings or retry with --consent."
            )
        if tokens.get("token_type", "").lower() != "bearer" or not tokens.get(
            "access_token"
        ):
            raise PlanError("No usable access token was granted.")
        self.expires = time.time() + int(tokens["expires_in"])
        self.access = tokens["access_token"]
        self.refresh = tokens.get("refresh_token") or self.refresh

    def invalidate(self):
        with self.lock:
            self.expires = 0
            self.access = self.refresh = None
            if self.owner:
                credentials.delete(self.owner)
                self.owner = None

    def headers(self):
        with self.lock:
            if time.time() >= self.expires - 60:
                if not self.refresh:
                    raise InvalidGrant("Session expired. Please sign in again.")
                try:
                    auth_event("Refreshing ChatGPT session...")
                    tokens = exchange(
                        self.client,
                        grant_type="refresh_token",
                        refresh_token=self.refresh,
                    )
                    if tokens.get("refresh_token"):
                        self.refresh = tokens["refresh_token"]
                        if self.owner:
                            self.persist(self.owner)
                    self.update(tokens)
                except InvalidGrant:
                    auth_event("Authorization expired. Sign in again.")
                    self.invalidate()
                    raise
                except (httpx.HTTPError, ValueError, KeyError, OSError):
                    raise PlanError(
                        "Could not refresh ChatGPT. Try again later."
                    ) from None
            return {"Authorization": "Bearer " + self.access}

    def logout(self):
        with self.lock:
            if self.owner:
                credentials.delete(self.owner)
                self.owner = None
            self._revoke()

    def _revoke(self):
        try:
            if self.refresh:
                r = httpx.post(
                    ACCOUNTS + "oauth/revoke",
                    data={
                        "client_id": self.client,
                        "token": self.refresh,
                        "token_type_hint": "refresh_token",
                    },
                    timeout=15,
                )
                r.raise_for_status()
        except httpx.HTTPError:
            print(
                "Could not confirm revocation. Disconnect CineAgent in ChatGPT settings."
            )
        finally:
            self.access = self.refresh = None
            self.expires = 0


def sign_in(new=False, consent=False, *, interactive=True, cancelled=None):
    """Remember public registrations per workspace, without saving any bearer tokens."""
    config_root = os.getenv("LOCALAPPDATA") or os.getenv("XDG_CONFIG_HOME")
    folder = (
        Path(config_root) if config_root else Path.home() / ".config"
    ) / "CineAgent"
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        pass
    path = folder / "registrations.json"
    saved = {"host": uuid.uuid4().urn, "clients": {}}
    if path.exists():
        try:
            loaded = json.loads(path.read_text())
            if (
                isinstance(loaded, dict)
                and isinstance(loaded.get("clients"), dict)
                and isinstance(loaded.get("host"), str)
            ):
                saved = loaded
        except (ValueError, OSError):
            print("Warning: saved registrations file was unreadable; starting fresh.")

    def save():
        tmp = path.with_suffix("." + uuid.uuid4().hex)
        try:
            tmp.write_text(json.dumps(saved))
            tmp.replace(path)
            if os.name == "posix":
                os.chmod(path, 0o600)
        except OSError:
            print("Could not save registration. Continuing in memory.")

    if not path.exists():
        save()
    clients = saved["clients"]
    client = None
    if len(clients) == 1 and not new:
        client = next(iter(clients))
        print("Using your saved registration. Use --new-account to switch accounts.")
    elif clients and not new and interactive:
        for i, cid in enumerate(clients, 1):
            print(f"{i}. Saved ChatGPT registration ending {cid[-6:]}")
        selected = (
            input(
                "Enter for first registration, number to choose, or N for new account: "
            ).strip()
            or "1"
        )
        if selected.lower() != "n":
            if not selected.isdigit() or not 1 <= int(selected) <= len(clients):
                raise PlanError("Invalid registration selection.")
            client = list(clients)[int(selected) - 1]
    print(
        "Continue with ChatGPT in your browser. Eligible AI requests use your plan or credits."
    )
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    options = {"cancelled": cancelled} if cancelled else {}
    issued, code, redirect = browser_code(
        saved["host"], client, nonce, verifier, consent, **options
    )
    tokens = exchange(
        issued,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri=redirect,
    )
    subject = identity(tokens["id_token"], issued, nonce)
    if issued in clients and clients[issued] != subject:
        raise PlanError("Different account returned. Saved identity was preserved.")
    clients[issued] = subject
    save()
    plan = Plan(issued, subject, tokens)
    if interactive and not saved.get("welcomed"):
        print(
            "You're using your ChatGPT plan. Manage usage and app access in ChatGPT Settings > Usage."
        )
        input("Press Enter to continue. ")
        saved["welcomed"] = True
        save()
    return plan
