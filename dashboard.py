
import os
import secrets
import urllib.parse
import urllib.request
import json

from flask import (
    Flask,
    redirect,
    request,
    session,
    render_template_string,
    url_for,
    abort
)
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

app.secret_key = os.getenv("DASHBOARD_SECRET")

if not app.secret_key:
    raise RuntimeError("DASHBOARD_SECRET is missing from environment variables.")

CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
REDIRECT_URI = os.getenv(
    "DISCORD_REDIRECT_URI",
    "http://localhost:5000/callback"
)

BOT_INVITE_URL = os.getenv("BOT_INVITE_URL", "#")

if not CLIENT_ID or not CLIENT_SECRET:
    raise RuntimeError("Discord OAuth2 credentials are missing.")

API_BASE = "https://discord.com/api/v10"

# Access tokens stay in server memory.
# Users must sign in again after a dashboard restart.
user_tokens = {}

SHELL = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{{ title }} | Penitent</title>
<style>
* {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
}

body {
    background: #09090d;
    color: #ededf2;
    font-family: Arial, sans-serif;
    min-height: 100vh;
}

.navbar {
    height: 72px;
    border-bottom: 1px solid #25252e;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 7%;
}

.brand {
    font-size: 21px;
    font-weight: 800;
    letter-spacing: 3px;
}

.brand span {
    color: #b84b4b;
}

.nav-link {
    color: #aaaab5;
    text-decoration: none;
    font-size: 14px;
}

.container {
    max-width: 1100px;
    margin: 65px auto;
    padding: 0 24px;
}

h1 {
    font-size: 34px;
    margin-bottom: 12px;
}

.subtitle {
    color: #9999a6;
    line-height: 1.6;
    margin-bottom: 35px;
}

.card {
    background: #121219;
    border: 1px solid #292933;
    border-radius: 13px;
    padding: 25px;
    margin-bottom: 20px;
}

.button {
    display: inline-block;
    background: #9f343b;
    color: white;
    text-decoration: none;
    border: none;
    padding: 13px 20px;
    border-radius: 7px;
    font-weight: bold;
    cursor: pointer;
}

.button:hover {
    background: #b7434b;
}

.grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 17px;
}

.server {
    background: #15151e;
    border: 1px solid #292933;
    padding: 22px;
    border-radius: 12px;
}

.server h3 {
    margin-bottom: 12px;
    overflow-wrap: anywhere;
}

.server p {
    color: #9999a6;
    font-size: 13px;
    margin-bottom: 18px;
}

.muted {
    color: #9999a6;
}

.footer {
    text-align: center;
    color: #777782;
    padding: 40px 15px;
    font-size: 12px;
}

.error {
    color: #ff7777;
    margin-bottom: 18px;
}

@media(max-width: 600px) {
    .container {
        margin-top: 40px;
    }

    h1 {
        font-size: 27px;
    }
}
</style>
</head>

<body>
<nav class="navbar">
    <div class="brand">PENITENT <span>CONTROL</span></div>
    <a class="nav-link" href="{{ url_for('home') }}">Home</a>
</nav>

<main class="container">
    {{ body|safe }}
</main>

<footer class="footer">
    PENITENT CONTROL PANEL · MODERATION AND SECURITY
</footer>
</body>
</html>
"""


def api_request(endpoint, token=None, method="GET", data=None):
    url = API_BASE + endpoint

    headers = {
        "User-Agent": "Penitent Dashboard",
    }

    if token:
        headers["Authorization"] = f"Bearer {token}"

    body = None

    if data is not None:
        body = urllib.parse.urlencode(data).encode()

        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(
        url,
        data=body,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read().decode())

    except Exception:
        return None


def get_current_user():
    auth_id = session.get("auth_id")

    if not auth_id:
        return None

    return user_tokens.get(auth_id)


def render_page(title, body, **context):
    return render_template_string(
        SHELL,
        title=title,
        body=render_template_string(body, **context)
    )


HOME_TEMPLATE = """
<section class="card">
    <h1>Control your server.</h1>
    <p class="subtitle">
        A central dashboard for Penitent moderation and server security.
        Sign in with Discord to manage your servers.
    </p>

    {% if user %}
        <p class="subtitle">
            Signed in as <strong>{{ user.username }}</strong>
        </p>
        <a class="button" href="{{ url_for('dashboard') }}">
            Open Dashboard
        </a>
    {% else %}
        <a class="button" href="{{ url_for('login') }}">
            Login with Discord
        </a>
    {% endif %}
</section>
"""


@app.route("/")
def home():
    user = get_current_user()

    return render_page(
        "Home",
        HOME_TEMPLATE,
        user=user
    )


@app.route("/login")
def login():
    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state

    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": "identify guilds",
        "state": state
    }

    authorization_url = (
        "https://discord.com/oauth2/authorize?"
        + urllib.parse.urlencode(params)
    )

    return redirect(authorization_url)


@app.route("/callback")
def callback():
    if request.args.get("error"):
        return "Discord authorization was cancelled.", 400

    returned_state = request.args.get("state")
    expected_state = session.pop("oauth_state", None)

    if not expected_state or not secrets.compare_digest(
        returned_state or "",
        expected_state
    ):
        abort(400, "Invalid OAuth state.")

    code = request.args.get("code")

    if not code:
        return "Missing authorization code.", 400

    token_data = api_request(
        "/oauth2/token",
        method="POST",
        data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI
        }
    )

    if not token_data or "access_token" not in token_data:
        return "Discord authentication failed.", 400

    access_token = token_data["access_token"]

    user = api_request("/users/@me", token=access_token)

    if not user or "id" not in user:
        return "Unable to retrieve your Discord profile.", 400

    auth_id = secrets.token_urlsafe(32)

    user_tokens[auth_id] = {
        "access_token": access_token,
        "username": user.get("username", "Unknown"),
        "user_id": user["id"]
    }

    session.clear()
    session["auth_id"] = auth_id

    return redirect(url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    auth = get_current_user()

    if not auth:
        return redirect(url_for("login"))

    guilds = api_request(
        "/users/@me/guilds",
        token=auth["access_token"]
    )

    if guilds is None:
        return "Unable to retrieve your Discord servers. Please log in again.", 502

    manageable_guilds = []

    for guild in guilds:
        permissions = int(guild.get("permissions", "0"))

        # Administrator = bit 3
        # Manage Guild = bit 5
        can_manage = bool(
            permissions & (1 << 3) or
            permissions & (1 << 5)
        )

        if can_manage:
            manageable_guilds.append(guild)

    manageable_guilds.sort(
        key=lambda guild: guild.get("name", "").lower()
    )

    return render_page(
        "Dashboard",
        DASHBOARD_TEMPLATE,
        username=auth["username"],
        guilds=manageable_guilds,
        bot_invite=BOT_INVITE_URL
    )


DASHBOARD_TEMPLATE = """
<h1>Server Dashboard</h1>

<p class="subtitle">
    Welcome back, {{ username }}.
    Select a server to continue.
</p>

{% if guilds %}
<div class="grid">
    {% for guild in guilds %}
    <div class="server">
        <h3>{{ guild.name }}</h3>
        <p>Server ID: {{ guild.id }}</p>

        <a class="button" href="{{ url_for('server', guild_id=guild.id) }}">
            Manage Server
        </a>
    </div>
    {% endfor %}
</div>
{% else %}
<div class="card">
    <p class="muted">
        No manageable servers were found on this Discord account.
    </p>
</div>
{% endif %}

<div style="margin-top:30px">
    <a class="nav-link" href="{{ url_for('logout') }}">Logout</a>
</div>
"""


@app.route("/server/<guild_id>")
def server(guild_id):
    auth = get_current_user()

    if not auth:
        return redirect(url_for("login"))

    guilds = api_request(
        "/users/@me/guilds",
        token=auth["access_token"]
    )

    if guilds is None:
        return "Unable to verify server access.", 502

    selected = None

    for guild in guilds:
        if guild.get("id") == guild_id:
            permissions = int(guild.get("permissions", "0"))

            can_manage = bool(
                permissions & (1 << 3) or
                permissions & (1 << 5)
            )

            if can_manage:
                selected = guild

            break

    if not selected:
        abort(403, "You do not have permission to manage this server.")

    return render_page(
        "Server",
        SERVER_TEMPLATE,
        guild=selected,
        bot_invite=BOT_INVITE_URL
    )


SERVER_TEMPLATE = """
<h1>{{ guild.name }}</h1>

<p class="subtitle">
    Server configuration for Penitent.
</p>

<div class="card">
    <h3>Bot Connection</h3>
    <p class="muted" style="margin:12px 0 20px">
        The dashboard foundation is ready. Bot configuration controls
        will be added in the next stage.
    </p>

    <a class="button" href="{{ bot_invite }}">
        Invite Penitent
    </a>
</div>

<div class="card">
    <h3>Server Information</h3>
    <p class="muted" style="margin-top:12px">
        Server ID: {{ guild.id }}
    </p>
</div>

<a class="nav-link" href="{{ url_for('dashboard') }}">
    Back to servers
</a>
"""


@app.route("/logout")
def logout():
    auth_id = session.pop("auth_id", None)

    if auth_id:
        user_tokens.pop(auth_id, None)

    session.clear()

    return redirect(url_for("home"))


if __name__ == "__main__":
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=(
            os.getenv("COOKIE_SECURE", "true").lower() == "true"
        ),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024
    )

    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False
    )
