
import os
import json
import secrets
import sqlite3
import urllib.parse
import urllib.request
import urllib.error

from flask import (
    Flask,
    redirect,
    request,
    session,
    render_template_string,
    url_for,
    abort,
    flash
)
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

app.secret_key = os.getenv("DASHBOARD_SECRET")

if not app.secret_key:
    raise RuntimeError("DASHBOARD_SECRET is missing.")

CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
BOT_TOKEN = os.getenv("DISCORD_TOKEN")

REDIRECT_URI = os.getenv(
    "DISCORD_REDIRECT_URI",
    "http://localhost:5000/callback"
)

BOT_INVITE_URL = os.getenv("BOT_INVITE_URL", "#")

DATABASE_PATH = os.getenv(
    "DATABASE_PATH",
    "database/penitent.db"
)

if not CLIENT_ID or not CLIENT_SECRET or not BOT_TOKEN:
    raise RuntimeError(
        "DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET and DISCORD_TOKEN are required."
    )

API_BASE = "https://discord.com/api/v10"

user_tokens = {}


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def get_connection():
    folder = os.path.dirname(os.path.abspath(DATABASE_PATH))
    os.makedirs(folder, exist_ok=True)

    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_dashboard_database():
    connection = get_connection()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS guild_config (
            guild_id INTEGER PRIMARY KEY,
            log_channel INTEGER,
            mod_log_channel INTEGER,
            security_log_channel INTEGER,
            quarantine_role INTEGER,
            prefix TEXT DEFAULT '?',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    existing_columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(guild_config)"
        ).fetchall()
    }

    required_columns = {
        "log_channel": "INTEGER",
        "mod_log_channel": "INTEGER",
        "security_log_channel": "INTEGER",
        "quarantine_role": "INTEGER",
        "prefix": "TEXT DEFAULT '?'",
    }

    for column, definition in required_columns.items():
        if column not in existing_columns:
            connection.execute(
                f"ALTER TABLE guild_config ADD COLUMN {column} {definition}"
            )

    connection.commit()
    connection.close()


def get_server_config(guild_id):
    connection = get_connection()

    row = connection.execute(
        """
        SELECT log_channel, mod_log_channel, security_log_channel
        FROM guild_config
        WHERE guild_id = ?
        """,
        (int(guild_id),)
    ).fetchone()

    connection.close()

    if row is None:
        return {
            "log_channel": None,
            "mod_log_channel": None,
            "security_log_channel": None
        }

    return dict(row)


def save_server_config(guild_id, settings):
    allowed_columns = {
        "log_channel",
        "mod_log_channel",
        "security_log_channel"
    }

    if not settings or not set(settings).issubset(allowed_columns):
        raise ValueError("Invalid configuration fields.")

    connection = get_connection()

    connection.execute(
        "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)",
        (int(guild_id),)
    )

    for column, value in settings.items():
        connection.execute(
            f"UPDATE guild_config SET {column} = ? WHERE guild_id = ?",
            (int(value) if value else None, int(guild_id))
        )

    connection.commit()
    connection.close()


# --------------------------------------------------
# DISCORD API
# --------------------------------------------------

def api_request(endpoint, token=None, bot_auth=False, method="GET", data=None):
    headers = {
        "User-Agent": "Penitent Dashboard"
    }

    if bot_auth:
        headers["Authorization"] = f"Bot {BOT_TOKEN}"
    elif token:
        headers["Authorization"] = f"Bearer {token}"

    body = None

    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(
        API_BASE + endpoint,
        data=body,
        headers=headers,
        method=method
    )

    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            content = response.read().decode()

            if not content:
                return {}

            return json.loads(content)

    except urllib.error.HTTPError as error:
        print(f"Discord API error: {error.code} on {endpoint}")
        return None

    except Exception as error:
        print(f"Discord API request failed: {type(error).__name__}")
        return None


# --------------------------------------------------
# AUTHENTICATION
# --------------------------------------------------

def get_current_user():
    auth_id = session.get("auth_id")

    if not auth_id:
        return None

    return user_tokens.get(auth_id)


def login_required():
    auth = get_current_user()

    if not auth:
        return None

    return auth


def verify_manage_permission(guild):
    permissions = int(guild.get("permissions", "0"))

    administrator = bool(permissions & (1 << 3))
    manage_guild = bool(permissions & (1 << 5))

    return administrator or manage_guild


def get_authorized_guild(guild_id, auth):
    guilds = api_request(
        "/users/@me/guilds",
        token=auth["access_token"]
    )

    if not isinstance(guilds, list):
        return None

    for guild in guilds:
        if guild.get("id") == str(guild_id):
            if verify_manage_permission(guild):
                return guild

            return None

    return None


def get_bot_channels(guild_id):
    channels = api_request(
        f"/guilds/{guild_id}/channels",
        bot_auth=True
    )

    if not isinstance(channels, list):
        return None

    # Only regular text channels and announcement channels.
    return [
        channel for channel in channels
        if channel.get("type") in (0, 5)
    ]


def create_csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)

    return session["csrf_token"]


def verify_csrf():
    supplied = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")

    if not expected or not secrets.compare_digest(supplied, expected):
        abort(400, "Invalid security token.")


# --------------------------------------------------
# HTML
# --------------------------------------------------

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
    min-height: 72px;
    border-bottom: 1px solid #25252e;
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 15px 7%;
    gap: 20px;
}

.brand {
    font-size: 21px;
    font-weight: 800;
    letter-spacing: 3px;
}

.brand span {
    color: #b84b4b;
}

.nav-links {
    display: flex;
    gap: 20px;
    flex-wrap: wrap;
}

.nav-link {
    color: #aaaab5;
    text-decoration: none;
    font-size: 14px;
}

.nav-link:hover {
    color: white;
}

.container {
    max-width: 1100px;
    margin: 55px auto;
    padding: 0 24px;
}

h1 {
    font-size: 32px;
    margin-bottom: 12px;
}

h2 {
    font-size: 20px;
    margin-bottom: 12px;
}

.subtitle {
    color: #9999a6;
    line-height: 1.6;
    margin-bottom: 30px;
}

.card {
    background: #121219;
    border: 1px solid #292933;
    border-radius: 13px;
    padding: 25px;
    margin-bottom: 20px;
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

select {
    width: 100%;
    background: #09090d;
    color: white;
    border: 1px solid #353541;
    border-radius: 7px;
    padding: 13px;
    margin: 12px 0 20px;
}

label {
    color: #d4d4dc;
    font-size: 14px;
    font-weight: bold;
}

.muted {
    color: #9999a6;
    font-size: 13px;
    line-height: 1.6;
}

.notice {
    background: #21171a;
    border: 1px solid #563036;
    color: #e6b9bd;
    border-radius: 8px;
    padding: 14px;
    margin-bottom: 20px;
}

.success {
    background: #142219;
    border: 1px solid #31583d;
    color: #a9d5b4;
    border-radius: 8px;
    padding: 14px;
    margin-bottom: 20px;
}

.footer {
    text-align: center;
    color: #777782;
    padding: 40px 15px;
    font-size: 12px;
}

@media(max-width: 600px) {
    .container {
        margin-top: 35px;
    }

    h1 {
        font-size: 27px;
    }

    .navbar {
        align-items: flex-start;
        flex-direction: column;
    }
}
</style>
</head>

<body>

<nav class="navbar">
    <div class="brand">PENITENT <span>CONTROL</span></div>

    <div class="nav-links">
        <a class="nav-link" href="{{ url_for('home') }}">Home</a>

        {% if logged_in %}
        <a class="nav-link" href="{{ url_for('dashboard') }}">Dashboard</a>
        <a class="nav-link" href="{{ url_for('logout') }}">Logout</a>
        {% endif %}
    </div>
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


def render_page(title, body, **context):
    return render_template_string(
        SHELL,
        title=title,
        body=render_template_string(body, **context),
        logged_in=bool(session.get("auth_id"))
    )


# --------------------------------------------------
# PAGE TEMPLATES
# --------------------------------------------------

HOME_TEMPLATE = """
<section class="card">
    <h1>Control your server.</h1>

    <p class="subtitle">
        A central dashboard for Penitent moderation and server security.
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


DASHBOARD_TEMPLATE = """
<h1>Server Dashboard</h1>

<p class="subtitle">
    Welcome back, {{ username }}. Select a server to configure.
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
    <p class="muted">No manageable servers were found.</p>
</div>
{% endif %}
"""


SERVER_TEMPLATE = """
<h1>{{ guild.name }}</h1>

<p class="subtitle">
    Configure Penitent's logging channels.
</p>

{% for message in messages %}
<div class="success">{{ message }}</div>
{% endfor %}

{% if not channels %}
<div class="notice">
    Penitent could not retrieve this server's channels.
    Check that the bot has been invited to the server.
</div>
{% else %}

<form method="POST" action="{{ url_for('save_settings', guild_id=guild.id) }}">
    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">

    <div class="card">
        <h2>General Logs</h2>

        <p class="muted">
            Message edits, deletions, member joins and leaves.
        </p>

        <label>Log Channel</label>

        <select name="log_channel">
            <option value="">Disabled</option>

            {% for channel in channels %}
            <option value="{{ channel.id }}"
                {% if config.log_channel and config.log_channel|string == channel.id|string %}selected{% endif %}>
                #{{ channel.name }}
            </option>
            {% endfor %}
        </select>
    </div>

    <div class="card">
        <h2>Moderation Logs</h2>

        <p class="muted">
            Bans, kicks, warnings, timeouts and other moderation actions.
        </p>

        <label>Moderation Log Channel</label>

        <select name="mod_log_channel">
            <option value="">Disabled</option>

            {% for channel in channels %}
            <option value="{{ channel.id }}"
                {% if config.mod_log_channel and config.mod_log_channel|string == channel.id|string %}selected{% endif %}>
                #{{ channel.name }}
            </option>
            {% endfor %}
        </select>
    </div>

    <div class="card">
        <h2>Security Logs</h2>

        <p class="muted">
            AutoMod violations, anti-raid and anti-nuke alerts.
        </p>

        <label>Security Log Channel</label>

        <select name="security_log_channel">
            <option value="">Disabled</option>

            {% for channel in channels %}
            <option value="{{ channel.id }}"
                {% if config.security_log_channel and config.security_log_channel|string == channel.id|string %}selected{% endif %}>
                #{{ channel.name }}
            </option>
            {% endfor %}
        </select>
    </div>

    <button class="button" type="submit">
        Save Configuration
    </button>
</form>

{% endif %}

<div style="margin-top:25px">
    <a class="nav-link" href="{{ url_for('dashboard') }}">
        Back to servers
    </a>
</div>
"""


# --------------------------------------------------
# ROUTES
# --------------------------------------------------

@app.route("/")
def home():
    auth = get_current_user()

    return render_page(
        "Home",
        HOME_TEMPLATE,
        user=auth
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

    return redirect(
        "https://discord.com/oauth2/authorize?"
        + urllib.parse.urlencode(params)
    )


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

    user = api_request(
        "/users/@me",
        token=access_token
    )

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
    auth = login_required()

    if not auth:
        return redirect(url_for("login"))

    guilds = api_request(
        "/users/@me/guilds",
        token=auth["access_token"]
    )

    if not isinstance(guilds, list):
        return "Unable to retrieve Discord servers.", 502

    manageable_guilds = [
        guild for guild in guilds
        if verify_manage_permission(guild)
    ]

    manageable_guilds.sort(
        key=lambda guild: guild.get("name", "").lower()
    )

    return render_page(
        "Dashboard",
        DASHBOARD_TEMPLATE,
        username=auth["username"],
        guilds=manageable_guilds
    )


@app.route("/server/<guild_id>")
def server(guild_id):
    auth = login_required()

    if not auth:
        return redirect(url_for("login"))

    guild = get_authorized_guild(guild_id, auth)

    if not guild:
        abort(403, "You cannot manage this server.")

    channels = get_bot_channels(guild_id)

    if channels is None:
        channels = []

    config = get_server_config(guild_id)

    messages = session.pop("flash_messages", [])

    return render_page(
        "Server Settings",
        SERVER_TEMPLATE,
        guild=guild,
        channels=channels,
        config=config,
        csrf_token=create_csrf_token(),
        messages=messages
    )


@app.route("/server/<guild_id>/save", methods=["POST"])
def save_settings(guild_id):
    auth = login_required()

    if not auth:
        return redirect(url_for("login"))

    verify_csrf()

    guild = get_authorized_guild(guild_id, auth)

    if not guild:
        abort(403, "You cannot manage this server.")

    channels = get_bot_channels(guild_id)

    if channels is None:
        abort(503, "Penitent could not retrieve server channels.")

    valid_channel_ids = {
        str(channel["id"])
        for channel in channels
    }

    fields = [
        "log_channel",
        "mod_log_channel",
        "security_log_channel"
    ]

    settings = {}

    for field in fields:
        value = request.form.get(field, "").strip()

        if value and value not in valid_channel_ids:
            abort(400, "Invalid channel selection.")

        settings[field] = int(value) if value else None

    try:
        save_server_config(guild_id, settings)
    except Exception:
        app.logger.exception("Failed to save server configuration.")
        return "Could not save server configuration.", 500

    session["flash_messages"] = [
        "Server logging configuration saved successfully."
    ]

    return redirect(
        url_for("server", guild_id=guild_id)
    )


@app.route("/logout")
def logout():
    auth_id = session.pop("auth_id", None)

    if auth_id:
        user_tokens.pop(auth_id, None)

    session.clear()

    return redirect(url_for("home"))


# --------------------------------------------------
# STARTUP
# --------------------------------------------------

initialize_dashboard_database()

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=(
        os.getenv("COOKIE_SECURE", "true").lower() == "true"
    ),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024
)


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False
    )
