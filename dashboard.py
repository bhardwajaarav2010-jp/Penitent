
import os
import secrets
import sqlite3
import requests

from functools import wraps
from flask import (
    Flask, request, redirect, url_for, session,
    render_template_string, flash
)
from dotenv import load_dotenv

load_dotenv()

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)

app.secret_key = os.getenv("DASHBOARD_SECRET")
if not app.secret_key:
    raise RuntimeError("DASHBOARD_SECRET is missing from environment variables.")

CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
REDIRECT_URI = os.getenv(
    "DISCORD_REDIRECT_URI",
    "http://localhost:5000/callback"
)
DATABASE_PATH = os.getenv(
    "DATABASE_PATH",
    "database/penitent.db"
)
BOT_INVITE_URL = os.getenv("BOT_INVITE_URL", "#")
PORT = int(os.getenv("PORT", "5000"))
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=COOKIE_SECURE,
    MAX_CONTENT_LENGTH=2 * 1024 * 1024
)

DISCORD_API = "https://discord.com/api/v10"

# OAuth tokens are held in memory.
# Users will need to log in again after a dashboard restart.
user_tokens = {}


# --------------------------------------------------
# DATABASE
# --------------------------------------------------

def get_connection():
    folder = os.path.dirname(DATABASE_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)

    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def ensure_column(connection, table, column, definition):
    existing = [
        row["name"]
        for row in connection.execute(
            f"PRAGMA table_info({table})"
        ).fetchall()
    ]

    if column not in existing:
        connection.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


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
            created_at TEXT
        )
    """)

    ensure_column(connection, "guild_config", "log_channel", "INTEGER")
    ensure_column(connection, "guild_config", "mod_log_channel", "INTEGER")
    ensure_column(connection, "guild_config", "security_log_channel", "INTEGER")
    ensure_column(connection, "guild_config", "quarantine_role", "INTEGER")
    ensure_column(connection, "guild_config", "prefix", "TEXT DEFAULT '?'")

    connection.execute("""
        CREATE TABLE IF NOT EXISTS automod_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 1,
            anti_spam INTEGER DEFAULT 1,
            anti_links INTEGER DEFAULT 0,
            anti_mentions INTEGER DEFAULT 1,
            max_mentions INTEGER DEFAULT 5
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS antiraid_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            join_threshold INTEGER DEFAULT 5,
            join_window INTEGER DEFAULT 10,
            lockdown_active INTEGER DEFAULT 0
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS antinuke_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            action_threshold INTEGER DEFAULT 3,
            action_window INTEGER DEFAULT 10
        )
    """)

    connection.commit()
    connection.close()


initialize_dashboard_database()


# --------------------------------------------------
# DISCORD API
# --------------------------------------------------

def discord_request(endpoint, token=None, bot_auth=False, method="GET", data=None):
    headers = {}

    if bot_auth:
        if not DISCORD_TOKEN:
            raise RuntimeError("DISCORD_TOKEN is missing.")
        headers["Authorization"] = f"Bot {DISCORD_TOKEN}"
    elif token:
        headers["Authorization"] = f"Bearer {token}"

    headers["Content-Type"] = "application/json"

    response = requests.request(
        method,
        f"{DISCORD_API}{endpoint}",
        headers=headers,
        json=data,
        timeout=15
    )

    if response.status_code == 204:
        return None

    if not response.ok:
        raise RuntimeError(
            f"Discord API returned {response.status_code}: "
            f"{response.text[:300]}"
        )

    return response.json()


def get_user_guilds():
    user_id = session.get("user_id")
    token = user_tokens.get(user_id)

    if not token:
        return []

    return discord_request("/users/@me/guilds", token=token)


def get_manageable_guild(guild_id):
    guilds = get_user_guilds()

    for guild in guilds:
        if str(guild["id"]) != str(guild_id):
            continue

        permissions = int(guild.get("permissions", 0))

        # Administrator = 0x8
        # Manage Guild = 0x20
        if permissions & 0x8 or permissions & 0x20:
            return guild

    return None


def get_bot_guild(guild_id):
    try:
        return discord_request(
            f"/guilds/{guild_id}",
            bot_auth=True
        )
    except Exception:
        return None


def get_bot_channels(guild_id):
    return discord_request(
        f"/guilds/{guild_id}/channels",
        bot_auth=True
    )


def get_bot_roles(guild_id):
    return discord_request(
        f"/guilds/{guild_id}/roles",
        bot_auth=True
    )


# --------------------------------------------------
# AUTHENTICATION
# --------------------------------------------------

def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapper


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def validate_csrf():
    submitted = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")

    if not expected or not secrets.compare_digest(submitted, expected):
        raise ValueError("Invalid form token. Refresh the page and try again.")


@app.route("/")
def index():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    return render_template_string("""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Penitent</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body {
                margin: 0;
                min-height: 100vh;
                display: grid;
                place-items: center;
                background: #09090d;
                color: #eeeeF2;
                font-family: Arial, sans-serif;
            }
            .card {
                width: min(420px, 85%);
                padding: 40px;
                background: #13131a;
                border: 1px solid #292934;
                border-radius: 16px;
                text-align: center;
            }
            h1 { letter-spacing: 5px; }
            p { color: #9999a8; line-height: 1.6; }
            a {
                display: inline-block;
                margin-top: 20px;
                padding: 13px 22px;
                background: #dedee8;
                color: #111116;
                border-radius: 8px;
                text-decoration: none;
                font-weight: bold;
            }
        </style>
    </head>
    <body>
        <div class="card">
            <h1>PENITENT</h1>
            <p>Moderation and security dashboard.</p>
            <a href="{{ url_for('login') }}">Login with Discord</a>
        </div>
    </body>
    </html>
    """)


@app.route("/login")
def login():
    if not CLIENT_ID or not CLIENT_SECRET:
        return "Discord OAuth credentials are not configured.", 500

    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state

    url = (
        "https://discord.com/oauth2/authorize"
        f"?client_id={CLIENT_ID}"
        "&response_type=code"
        "&scope=identify%20guilds"
        f"&redirect_uri={requests.utils.quote(REDIRECT_URI, safe='')}"
        f"&state={state}"
    )

    return redirect(url)


@app.route("/callback")
def callback():
    error = request.args.get("error")
    if error:
        return f"Discord login failed: {error}", 400

    code = request.args.get("code")
    state = request.args.get("state")

    if not code or not state:
        return "Missing OAuth information.", 400

    expected_state = session.get("oauth_state")

    if not expected_state or not secrets.compare_digest(
        state, expected_state
    ):
        return "Invalid OAuth state.", 400

    token_response = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15
    )

    if not token_response.ok:
        return "Could not complete Discord login.", 400

    token_data = token_response.json()
    access_token = token_data.get("access_token")

    user = discord_request("/users/@me", token=access_token)

    session.clear()
    session["user_id"] = str(user["id"])
    session["username"] = user["username"]
    session["avatar"] = user.get("avatar")

    user_tokens[str(user["id"])] = access_token

    csrf_token()
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    user_id = session.get("user_id")

    if user_id:
        user_tokens.pop(user_id, None)

    session.clear()
    return redirect(url_for("index"))


# --------------------------------------------------
# DATABASE CONFIG HELPERS
# --------------------------------------------------

def ensure_guild_rows(guild_id):
    connection = get_connection()

    connection.execute(
        "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)",
        (guild_id,)
    )
    connection.execute(
        "INSERT OR IGNORE INTO automod_config (guild_id) VALUES (?)",
        (guild_id,)
    )
    connection.execute(
        "INSERT OR IGNORE INTO antiraid_config (guild_id) VALUES (?)",
        (guild_id,)
    )
    connection.execute(
        "INSERT OR IGNORE INTO antinuke_config (guild_id) VALUES (?)",
        (guild_id,)
    )

    connection.commit()
    connection.close()


def get_server_config(guild_id):
    ensure_guild_rows(guild_id)
    connection = get_connection()

    row = connection.execute(
        "SELECT * FROM guild_config WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    connection.close()
    return dict(row) if row else {}


def get_automod_config(guild_id):
    ensure_guild_rows(guild_id)
    connection = get_connection()

    row = connection.execute(
        "SELECT * FROM automod_config WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    connection.close()
    return dict(row) if row else {}


def get_antiraid_config(guild_id):
    ensure_guild_rows(guild_id)
    connection = get_connection()

    row = connection.execute(
        "SELECT * FROM antiraid_config WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    connection.close()
    return dict(row) if row else {}


def get_antinuke_config(guild_id):
    ensure_guild_rows(guild_id)
    connection = get_connection()

    row = connection.execute(
        "SELECT * FROM antinuke_config WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    connection.close()
    return dict(row) if row else {}


# --------------------------------------------------
# DASHBOARD LAYOUT
# --------------------------------------------------

BASE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>{{ title }} | Penitent</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        * { box-sizing: border-box; }
        body {
            margin: 0;
            background: #09090d;
            color: #ededf2;
            font-family: Arial, sans-serif;
        }
        header {
            padding: 18px 5%;
            background: #111117;
            border-bottom: 1px solid #282832;
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 15px;
        }
        .brand {
            font-size: 19px;
            font-weight: bold;
            letter-spacing: 4px;
        }
        header a, nav a {
            color: #b9b9c8;
            text-decoration: none;
        }
        main {
            width: min(1050px, 92%);
            margin: 35px auto;
        }
        nav {
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            margin-bottom: 25px;
        }
        nav a {
            padding: 10px 13px;
            border: 1px solid #292934;
            border-radius: 8px;
            background: #14141c;
        }
        nav a:hover { background: #22222e; }
        .card {
            background: #13131b;
            border: 1px solid #292934;
            border-radius: 12px;
            padding: 22px;
            margin-bottom: 18px;
        }
        h1 { font-size: 26px; }
        h2 { font-size: 18px; margin-top: 0; }
        p, .muted { color: #a3a3b2; line-height: 1.5; }
        label {
            display: block;
            margin: 16px 0 7px;
            color: #c9c9d4;
        }
        input, select {
            width: 100%;
            padding: 12px;
            background: #09090f;
            border: 1px solid #343440;
            color: white;
            border-radius: 7px;
        }
        input[type=checkbox] { width: auto; }
        button, .button {
            display: inline-block;
            margin-top: 17px;
            padding: 11px 17px;
            border: 0;
            border-radius: 7px;
            background: #dedee8;
            color: #111116;
            font-weight: bold;
            cursor: pointer;
            text-decoration: none;
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
            gap: 14px;
        }
        .stat {
            background: #0e0e14;
            border: 1px solid #292934;
            border-radius: 9px;
            padding: 17px;
        }
        .stat strong {
            display: block;
            font-size: 23px;
            margin-top: 8px;
        }
        .status-on { color: #8dd7a2; }
        .status-off { color: #d58b8b; }
        .notice {
            padding: 12px;
            border-radius: 7px;
            background: #20202b;
            margin-bottom: 12px;
        }
        .flash { color: #e8c58b; }
        footer {
            text-align: center;
            color: #686878;
            padding: 30px;
        }
        @media(max-width: 600px) {
            header { align-items: flex-start; }
            main { margin-top: 22px; }
            .card { padding: 17px; }
        }
    </style>
</head>
<body>
<header>
    <div class="brand">PENITENT</div>
    <div>
        {% if username %}
            {{ username }} · <a href="{{ url_for('logout') }}">Logout</a>
        {% endif %}
    </div>
</header>
<main>
    {% if guild_id %}
    <nav>
        <a href="{{ url_for('server_page', guild_id=guild_id) }}">Overview</a>
        <a href="{{ url_for('logs_page', guild_id=guild_id) }}">Logging</a>
        <a href="{{ url_for('automod_page', guild_id=guild_id) }}">AutoMod</a>
        <a href="{{ url_for('antiraid_page', guild_id=guild_id) }}">Anti-Raid</a>
        <a href="{{ url_for('security_page', guild_id=guild_id) }}">Security</a>
        <a href="{{ url_for('quarantine_page', guild_id=guild_id) }}">Quarantine</a>
    </nav>
    {% endif %}

    {% for message in get_flashed_messages() %}
        <div class="notice flash">{{ message }}</div>
    {% endfor %}

    {{ body|safe }}
</main>
<footer>Penitent · Moderation and Security</footer>
</body>
</html>
"""


def render_page(title, body, **context):
    context["title"] = title
    context["username"] = session.get("username")
    return render_template_string(
        BASE_TEMPLATE,
        body=render_template_string(body, **context),
        **context
    )


def check_server_access(guild_id):
    guild = get_manageable_guild(guild_id)

    if not guild:
        return None, "You do not have permission to manage this server."

    bot_guild = get_bot_guild(guild_id)

    if not bot_guild:
        return None, "Penitent is not in this server."

    return guild, None


# --------------------------------------------------
# SERVER LIST
# --------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():
    try:
        guilds = get_user_guilds()
    except Exception as error:
        return f"Could not load your Discord servers: {error}", 500

    manageable = []

    for guild in guilds:
        permissions = int(guild.get("permissions", 0))

        if permissions & 0x8 or permissions & 0x20:
            manageable.append(guild)

    body = """
    <h1>Your Servers</h1>
    <p>Select a server to manage its Penitent configuration.</p>

    {% for guild in guilds %}
        <div class="card">
            <h2>{{ guild.name }}</h2>
            <p>Server ID: {{ guild.id }}</p>
            <a class="button"
               href="{{ url_for('server_page', guild_id=guild.id) }}">
               Manage Server
            </a>
        </div>
    {% else %}
        <div class="card">
            <p>No manageable servers were found.</p>
        </div>
    {% endfor %}
    """

    return render_page("Servers", body, guilds=manageable)


# --------------------------------------------------
# SERVER OVERVIEW
# --------------------------------------------------

@app.route("/server/<guild_id>")
@login_required
def server_page(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    automod = get_automod_config(guild_id)
    antiraid = get_antiraid_config(guild_id)
    antinuke = get_antinuke_config(guild_id)
    config = get_server_config(guild_id)

    body = """
    <h1>{{ guild.name }}</h1>
    <p>Penitent server control panel.</p>

    <div class="grid">
        <div class="stat">
            AutoMod
            <strong class="{{ 'status-on' if automod.enabled else 'status-off' }}">
                {{ 'Enabled' if automod.enabled else 'Disabled' }}
            </strong>
        </div>
        <div class="stat">
            Anti-Raid
            <strong class="{{ 'status-on' if antiraid.enabled else 'status-off' }}">
                {{ 'Enabled' if antiraid.enabled else 'Disabled' }}
            </strong>
        </div>
        <div class="stat">
            Anti-Nuke
            <strong class="{{ 'status-on' if antinuke.enabled else 'status-off' }}">
                {{ 'Enabled' if antinuke.enabled else 'Disabled' }}
            </strong>
        </div>
        <div class="stat">
            Quarantine Role
            <strong>{{ 'Configured' if config.quarantine_role else 'Not configured' }}</strong>
        </div>
    </div>

    <div class="card">
        <h2>Server configuration</h2>
        <p>General logs: {{ config.log_channel or 'Not configured' }}</p>
        <p>Moderation logs: {{ config.mod_log_channel or 'Not configured' }}</p>
        <p>Security logs: {{ config.security_log_channel or 'Not configured' }}</p>
        <p>Quarantine role ID: {{ config.quarantine_role or 'Not configured' }}</p>
    </div>
    """

    return render_page(
        "Server Overview",
        body,
        guild_id=guild_id,
        guild=guild,
        automod=automod,
        antiraid=antiraid,
        antinuke=antinuke,
        config=config
    )


# --------------------------------------------------
# LOGGING SETTINGS
# --------------------------------------------------

@app.route("/server/<guild_id>/logs")
@login_required
def logs_page(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    try:
        channels = get_bot_channels(guild_id)
    except Exception as exception:
        return f"Could not retrieve channels: {exception}", 500

    channels = [
        channel for channel in channels
        if channel.get("type") == 0
    ]

    config = get_server_config(guild_id)

    body = """
    <h1>Logging Settings</h1>
    <div class="card">
        <form method="POST" action="{{ url_for('save_logs', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            {% for key, label in [
                ('log_channel', 'General Log Channel'),
                ('mod_log_channel', 'Moderation Log Channel'),
                ('security_log_channel', 'Security Log Channel')
            ] %}
                <label>{{ label }}</label>
                <select name="{{ key }}">
                    <option value="">Disabled</option>
                    {% for channel in channels %}
                        <option value="{{ channel.id }}"
                            {% if config[key] and config[key]|string == channel.id|string %}
                            selected
                            {% endif %}>
                            #{{ channel.name }}
                        </option>
                    {% endfor %}
                </select>
            {% endfor %}

            <button type="submit">Save Logging Settings</button>
        </form>
    </div>
    """

    return render_page(
        "Logging",
        body,
        guild_id=guild_id,
        channels=channels,
        config=config,
        csrf=csrf_token()
    )


@app.route("/server/<guild_id>/logs/save", methods=["POST"])
@login_required
def save_logs(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    try:
        validate_csrf()

        values = {}
        for key in ("log_channel", "mod_log_channel", "security_log_channel"):
            raw = request.form.get(key, "").strip()
            values[key] = int(raw) if raw else None

        connection = get_connection()
        connection.execute("""
            INSERT OR IGNORE INTO guild_config (guild_id)
            VALUES (?)
        """, (guild_id,))

        connection.execute("""
            UPDATE guild_config
            SET log_channel = ?,
                mod_log_channel = ?,
                security_log_channel = ?
            WHERE guild_id = ?
        """, (
            values["log_channel"],
            values["mod_log_channel"],
            values["security_log_channel"],
            guild_id
        ))

        connection.commit()
        connection.close()

        flash("Logging settings saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("logs_page", guild_id=guild_id))


# --------------------------------------------------
# AUTOMOD SETTINGS
# --------------------------------------------------

@app.route("/server/<guild_id>/automod")
@login_required
def automod_page(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    config = get_automod_config(guild_id)

    body = """
    <h1>AutoMod Settings</h1>
    <div class="card">
        <form method="POST"
              action="{{ url_for('save_automod', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            <label>
                <input type="checkbox" name="enabled"
                    {% if config.enabled %}checked{% endif %}>
                Enable AutoMod
            </label>

            <label>
                <input type="checkbox" name="anti_spam"
                    {% if config.anti_spam %}checked{% endif %}>
                Anti-Spam
            </label>

            <label>
                <input type="checkbox" name="anti_links"
                    {% if config.anti_links %}checked{% endif %}>
                Anti-Links
            </label>

            <label>
                <input type="checkbox" name="anti_mentions"
                    {% if config.anti_mentions %}checked{% endif %}>
                Anti-Mention
            </label>

            <label>Maximum Mentions</label>
            <input type="number" name="max_mentions"
                   min="1" max="50" value="{{ config.max_mentions }}">

            <button type="submit">Save AutoMod Settings</button>
        </form>
    </div>
    """

    return render_page(
        "AutoMod",
        body,
        guild_id=guild_id,
        config=config,
        csrf=csrf_token()
    )


@app.route("/server/<guild_id>/automod/save", methods=["POST"])
@login_required
def save_automod(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    try:
        validate_csrf()

        max_mentions = int(request.form.get("max_mentions", 5))

        if not 1 <= max_mentions <= 50:
            raise ValueError("Maximum mentions must be between 1 and 50.")

        values = (
            int("enabled" in request.form),
            int("anti_spam" in request.form),
            int("anti_links" in request.form),
            int("anti_mentions" in request.form),
            max_mentions,
            guild_id
        )

        connection = get_connection()
        connection.execute("""
            INSERT OR IGNORE INTO automod_config (guild_id)
            VALUES (?)
        """, (guild_id,))

        connection.execute("""
            UPDATE automod_config
            SET enabled = ?,
                anti_spam = ?,
                anti_links = ?,
                anti_mentions = ?,
                max_mentions = ?
            WHERE guild_id = ?
        """, values)

        connection.commit()
        connection.close()

        flash("AutoMod settings saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("automod_page", guild_id=guild_id))


# --------------------------------------------------
# ANTI-RAID SETTINGS
# --------------------------------------------------

@app.route("/server/<guild_id>/antiraid")
@login_required
def antiraid_page(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    config = get_antiraid_config(guild_id)

    body = """
    <h1>Anti-Raid Settings</h1>
    <div class="card">
        <form method="POST"
              action="{{ url_for('save_antiraid', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            <label>
                <input type="checkbox" name="enabled"
                    {% if config.enabled %}checked{% endif %}>
                Enable Anti-Raid
            </label>

            <label>Join Threshold</label>
            <input type="number" name="join_threshold"
                   min="2" max="100" value="{{ config.join_threshold }}">

            <label>Join Window (seconds)</label>
            <input type="number" name="join_window"
                   min="5" max="300" value="{{ config.join_window }}">

            <button type="submit">Save Anti-Raid Settings</button>
        </form>
    </div>

    <div class="card">
        <h2>Lockdown status</h2>
        <p>
            {{ 'Lockdown is marked active' if config.lockdown_active
               else 'No active lockdown is recorded' }}
        </p>
        <p class="muted">
            This page does not change channel permissions or activate lockdown.
            Use the bot's lockdown commands for that operation.
        </p>
    </div>
    """

    return render_page(
        "Anti-Raid",
        body,
        guild_id=guild_id,
        config=config,
        csrf=csrf_token()
    )


@app.route("/server/<guild_id>/antiraid/save", methods=["POST"])
@login_required
def save_antiraid(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    try:
        validate_csrf()

        threshold = int(request.form.get("join_threshold", 5))
        window = int(request.form.get("join_window", 10))

        if not 2 <= threshold <= 100:
            raise ValueError("Join threshold must be between 2 and 100.")

        if not 5 <= window <= 300:
            raise ValueError("Join window must be between 5 and 300 seconds.")

        connection = get_connection()
        connection.execute("""
            INSERT OR IGNORE INTO antiraid_config (guild_id)
            VALUES (?)
        """, (guild_id,))

        connection.execute("""
            UPDATE antiraid_config
            SET enabled = ?,
                join_threshold = ?,
                join_window = ?
            WHERE guild_id = ?
        """, (
            int("enabled" in request.form),
            threshold,
            window,
            guild_id
        ))

        connection.commit()
        connection.close()

        flash("Anti-Raid settings saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("antiraid_page", guild_id=guild_id))


# --------------------------------------------------
# SECURITY OVERVIEW
# --------------------------------------------------

@app.route("/server/<guild_id>/security")
@login_required
def security_page(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    automod = get_automod_config(guild_id)
    antiraid = get_antiraid_config(guild_id)
    antinuke = get_antinuke_config(guild_id)
    server_config = get_server_config(guild_id)

    body = """
    <h1>Security Overview</h1>
    <p>Review the security systems configured for {{ guild.name }}.</p>

    <div class="grid">
        <div class="stat">
            AutoMod
            <strong class="{{ 'status-on' if automod.enabled else 'status-off' }}">
                {{ 'Enabled' if automod.enabled else 'Disabled' }}
            </strong>
            <p>Spam: {{ 'On' if automod.anti_spam else 'Off' }}</p>
            <p>Links: {{ 'On' if automod.anti_links else 'Off' }}</p>
            <p>Mentions: {{ 'On' if automod.anti_mentions else 'Off' }}</p>
        </div>

        <div class="stat">
            Anti-Raid
            <strong class="{{ 'status-on' if antiraid.enabled else 'status-off' }}">
                {{ 'Enabled' if antiraid.enabled else 'Disabled' }}
            </strong>
            <p>Threshold: {{ antiraid.join_threshold }}</p>
            <p>Window: {{ antiraid.join_window }} seconds</p>
            <p>Lockdown: {{ 'Active' if antiraid.lockdown_active else 'Inactive' }}</p>
        </div>

        <div class="stat">
            Anti-Nuke
            <strong class="{{ 'status-on' if antinuke.enabled else 'status-off' }}">
                {{ 'Enabled' if antinuke.enabled else 'Disabled' }}
            </strong>
            <p>Action threshold: {{ antinuke.action_threshold }}</p>
            <p>Action window: {{ antinuke.action_window }} seconds</p>
        </div>

        <div class="stat">
            Quarantine
            <strong class="{{ 'status-on' if server_config.quarantine_role else 'status-off' }}">
                {{ 'Configured' if server_config.quarantine_role else 'Not configured' }}
            </strong>
            <p>Role ID: {{ server_config.quarantine_role or 'None' }}</p>
        </div>
    </div>

    <div class="card">
        <h2>Security log destination</h2>
        <p>
            {{ server_config.security_log_channel or
               'No security log channel configured' }}
        </p>
        <a class="button"
           href="{{ url_for('logs_page', guild_id=guild_id) }}">
           Configure Logging
        </a>
    </div>

    <div class="card">
        <h2>Important</h2>
        <p>
            This overview displays stored configuration. It does not prove
            that Discord permissions, bot intents, or hosting connectivity
            are working correctly.
        </p>
    </div>
    """

    return render_page(
        "Security Overview",
        body,
        guild_id=guild_id,
        guild=guild,
        automod=automod,
        antiraid=antiraid,
        antinuke=antinuke,
        server_config=server_config
    )


# --------------------------------------------------
# QUARANTINE SETTINGS
# --------------------------------------------------

@app.route("/server/<guild_id>/quarantine")
@login_required
def quarantine_page(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    try:
        roles = get_bot_roles(guild_id)
    except Exception as exception:
        return f"Could not retrieve server roles: {exception}", 500

    config = get_server_config(guild_id)

    # Exclude @everyone and managed integration/bot roles.
    usable_roles = [
        role for role in roles
        if role.get("name") != "@everyone"
        and not role.get("managed", False)
    ]

    body = """
    <h1>Quarantine Settings</h1>

    <div class="card">
        <h2>Quarantine Role</h2>
        <p>
            Select the role Penitent should assign when a member is quarantined.
            The bot must have Manage Roles permission, and its highest role
            must be above the selected role.
        </p>

        <form method="POST"
              action="{{ url_for('save_quarantine', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            <label>Select Quarantine Role</label>
            <select name="quarantine_role">
                <option value="">No role selected</option>

                {% for role in roles %}
                    <option value="{{ role.id }}"
                        {% if config.quarantine_role
                              and config.quarantine_role|string == role.id|string %}
                            selected
                        {% endif %}>
                        {{ role.name }}
                    </option>
                {% endfor %}
            </select>

            <button type="submit">Save Quarantine Role</button>
        </form>
    </div>

    <div class="card">
        <h2>Channel Permissions</h2>
        <p>
            The dashboard only saves the role selection. It does not change
            channel permissions automatically.
        </p>
        <p>
            Configure the selected role's channel permissions in Discord.
            Make sure quarantined members cannot use the channels or features
            your server intends to restrict.
        </p>
    </div>
    """

    return render_page(
        "Quarantine",
        body,
        guild_id=guild_id,
        roles=usable_roles,
        config=config,
        csrf=csrf_token()
    )


@app.route("/server/<guild_id>/quarantine/save", methods=["POST"])
@login_required
def save_quarantine(guild_id):
    guild, error = check_server_access(guild_id)

    if error:
        return error, 403

    try:
        validate_csrf()

        raw_role_id = request.form.get("quarantine_role", "").strip()
        role_id = int(raw_role_id) if raw_role_id else None

        if role_id is not None:
            roles = get_bot_roles(guild_id)
            valid_role_ids = {
                int(role["id"])
                for role in roles
                if role.get("name") != "@everyone"
                and not role.get("managed", False)
            }

            if role_id not in valid_role_ids:
                raise ValueError("That role is not a valid selectable server role.")

        connection = get_connection()

        connection.execute("""
            INSERT OR IGNORE INTO guild_config (guild_id)
            VALUES (?)
        """, (guild_id,))

        connection.execute("""
            UPDATE guild_config
            SET quarantine_role = ?
            WHERE guild_id = ?
        """, (role_id, guild_id))

        connection.commit()
        connection.close()

        flash("Quarantine role saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("quarantine_page", guild_id=guild_id))


# --------------------------------------------------
# ERROR HANDLERS
# --------------------------------------------------

@app.errorhandler(404)
def not_found(error):
    return "Page not found.", 404


@app.errorhandler(500)
def server_error(error):
    return "An internal dashboard error occurred.", 500


# --------------------------------------------------
# STARTUP
# --------------------------------------------------

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False
    )
