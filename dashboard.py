
import os
import secrets
import sqlite3
import threading
import time
import requests

from functools import wraps
from dotenv import load_dotenv
from flask import (
    Flask, request, redirect, url_for,
    session, render_template_string, flash
)

load_dotenv()

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)

app.secret_key = os.getenv("DASHBOARD_SECRET")
if not app.secret_key:
    raise RuntimeError("DASHBOARD_SECRET is missing.")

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

PORT = int(os.getenv("SERVER_PORT") or os.getenv("PORT") or "5000")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"

DISCORD_API = "https://discord.com/api/v10"
user_tokens = {}
guild_cache = {}
CACHE_SECONDS = 60

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=COOKIE_SECURE,
    MAX_CONTENT_LENGTH=2 * 1024 * 1024
)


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
    columns = [
        row["name"]
        for row in connection.execute(
            f"PRAGMA table_info({table})"
        ).fetchall()
    ]

    if column not in columns:
        connection.execute(
            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
        )


def initialize_database():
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

    for column, definition in [
        ("log_channel", "INTEGER"),
        ("mod_log_channel", "INTEGER"),
        ("security_log_channel", "INTEGER"),
        ("quarantine_role", "INTEGER"),
        ("prefix", "TEXT DEFAULT '?'")
    ]:
        ensure_column(connection, "guild_config", column, definition)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS automod_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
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
            join_threshold INTEGER DEFAULT 10,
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

    connection.execute("""
        CREATE TABLE IF NOT EXISTS antinuke_protected (
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY (guild_id, user_id)
        )
    """)

    # The bot's Anti-Nuke cog creates and writes to this table.
    # This dashboard does not create a replacement schema for it.

    connection.commit()
    connection.close()


initialize_database()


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


def get_config(table, guild_id):
    allowed = {
        "guild_config",
        "automod_config",
        "antiraid_config",
        "antinuke_config"
    }

    if table not in allowed:
        raise ValueError("Invalid configuration table.")

    ensure_guild_rows(guild_id)
    connection = get_connection()

    row = connection.execute(
        f"SELECT * FROM {table} WHERE guild_id = ?",
        (guild_id,)
    ).fetchone()

    connection.close()
    return dict(row) if row else {}


def get_protected_users(guild_id):
    connection = get_connection()

    rows = connection.execute("""
        SELECT user_id
        FROM antinuke_protected
        WHERE guild_id = ?
        ORDER BY user_id
    """, (guild_id,)).fetchall()

    connection.close()
    return [row["user_id"] for row in rows]


def add_protected_user(guild_id, user_id):
    connection = get_connection()

    connection.execute("""
        INSERT OR IGNORE INTO antinuke_protected (guild_id, user_id)
        VALUES (?, ?)
    """, (guild_id, user_id))

    connection.commit()
    connection.close()


def remove_protected_user(guild_id, user_id):
    connection = get_connection()

    cursor = connection.execute("""
        DELETE FROM antinuke_protected
        WHERE guild_id = ? AND user_id = ?
    """, (guild_id, user_id))

    connection.commit()
    removed = cursor.rowcount > 0
    connection.close()

    return removed


def get_antinuke_events(guild_id, limit=50):
    """Return recent Anti-Nuke events for one server."""
    connection = get_connection()

    try:
        rows = connection.execute("""
            SELECT
                id,
                executor_id,
                target_id,
                action,
                created_at
            FROM antinuke_events
            WHERE guild_id = ?
            ORDER BY id DESC
            LIMIT ?
        """, (guild_id, limit)).fetchall()

        return [dict(row) for row in rows]

    except sqlite3.OperationalError as error:
        # The bot may not have created the table yet.
        if "no such table" in str(error).lower():
            return None
        raise

    finally:
        connection.close()


# --------------------------------------------------
# DISCORD API
# --------------------------------------------------

def discord_request(
    endpoint,
    token=None,
    bot_auth=False,
    method="GET",
    data=None
):
    headers = {}

    if bot_auth:
        if not DISCORD_TOKEN:
            raise RuntimeError("DISCORD_TOKEN is missing.")
        headers["Authorization"] = f"Bot {DISCORD_TOKEN}"

    elif token:
        headers["Authorization"] = f"Bearer {token}"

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
            f"Discord API error {response.status_code}: "
            f"{response.text[:250]}"
        )

    return response.json()


def get_user_guilds():
    user_id = session.get("user_id")
    token = user_tokens.get(user_id)

    if not token:
        return []

    cached = guild_cache.get(user_id)

    if cached and time.time() - cached[0] < CACHE_SECONDS:
        return cached[1]

    guilds = discord_request("/users/@me/guilds", token=token)
    guild_cache[user_id] = (time.time(), guilds)
    return guilds


def get_manageable_guild(guild_id):
    try:
        guilds = get_user_guilds()
    except (RuntimeError, requests.RequestException):
        return None

    for guild in guilds:
        if str(guild["id"]) != str(guild_id):
            continue

        permissions = int(guild.get("permissions", 0))

        if permissions & 0x8 or permissions & 0x20:
            return guild

    return None


def check_server_access(guild_id):
    guild = get_manageable_guild(guild_id)

    if not guild:
        return None, "You do not have permission to manage this server."

    try:
        discord_request(f"/guilds/{guild_id}", bot_auth=True)
    except Exception:
        return None, "Penitent is not in this server or cannot access it."

    return guild, None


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


def get_member(guild_id, user_id):
    return discord_request(
        f"/guilds/{guild_id}/members/{user_id}",
        bot_auth=True
    )


# --------------------------------------------------
# AUTHENTICATION
# --------------------------------------------------

def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        user_id = session.get("user_id")

        # The access token lives in server memory, so a restart means signing in again.
        if not user_id or user_id not in user_tokens:
            session.clear()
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
        raise ValueError("Invalid form token. Refresh and try again.")


@app.route("/")
def index():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))

    return render_template_string("""
    <html>
    <head>
        <title>Penitent</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>
            body {
                background:#09090d;color:#eee;
                font-family:Arial;display:grid;
                place-items:center;min-height:100vh;margin:0
            }
            .card {
                background:#14141c;border:1px solid #292934;
                padding:40px;border-radius:14px;
                text-align:center;width:min(400px,80%)
            }
            a {
                display:inline-block;background:#ddd;color:#111;
                padding:12px 20px;border-radius:7px;
                text-decoration:none;font-weight:bold
            }
        </style>
    </head>
    <body>
        <div class="card">
            <h1>P E N I T E N T</h1>
            <p>Moderation and security dashboard.</p>
            <a href="{{ url_for('login') }}">Login with Discord</a>
        </div>
    </body>
    </html>
    """)


@app.route("/login")
def login():
    if not CLIENT_ID or not CLIENT_SECRET:
        return "Discord OAuth credentials are missing.", 500

    state = secrets.token_urlsafe(32)
    session["oauth_state"] = state

    return redirect(
        "https://discord.com/oauth2/authorize"
        f"?client_id={CLIENT_ID}"
        "&response_type=code"
        "&scope=identify%20guilds"
        f"&redirect_uri={requests.utils.quote(REDIRECT_URI, safe='')}"
        f"&state={state}"
    )


@app.route("/callback")
def callback():
    if request.args.get("error"):
        return "Discord login was cancelled.", 400

    code = request.args.get("code")
    state = request.args.get("state")
    expected = session.pop("oauth_state", None)

    if not code or not state or not expected:
        return "Missing OAuth information.", 400

    if not secrets.compare_digest(state, expected):
        return "Invalid OAuth state.", 400

    response = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI
        },
        headers={
            "Content-Type": "application/x-www-form-urlencoded"
        },
        timeout=15
    )

    if not response.ok:
        return "Discord authentication failed.", 400

    token_data = response.json()
    access_token = token_data.get("access_token")

    user = discord_request("/users/@me", token=access_token)

    session.clear()
    session["user_id"] = str(user["id"])
    session["username"] = user["username"]
    user_tokens[str(user["id"])] = access_token

    csrf_token()
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    user_id = session.get("user_id")

    if user_id:
        user_tokens.pop(user_id, None)
        guild_cache.pop(user_id, None)

    session.clear()
    return redirect(url_for("index"))


# --------------------------------------------------
# PAGE LAYOUT
# --------------------------------------------------

BASE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>{{ title }} | Penitent</title>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <style>
        * { box-sizing:border-box }

        body {
            margin:0;background:#09090d;color:#eee;
            font-family:Arial,sans-serif
        }

        header {
            background:#111117;border-bottom:1px solid #292934;
            padding:18px 5%;display:flex;
            justify-content:space-between;gap:12px
        }

        .brand { letter-spacing:4px;font-weight:bold }

        a { color:#c4c4d1;text-decoration:none }

        main { width:min(1050px,92%);margin:32px auto }

        nav { display:flex;flex-wrap:wrap;gap:9px;margin-bottom:22px }

        nav a {
            background:#15151e;border:1px solid #30303b;
            padding:10px 12px;border-radius:7px
        }

        .card {
            background:#14141c;border:1px solid #2b2b36;
            padding:20px;border-radius:11px;margin-bottom:16px;
            overflow-x:auto
        }

        .grid {
            display:grid;
            grid-template-columns:repeat(auto-fit,minmax(200px,1fr));
            gap:13px
        }

        .stat {
            background:#0e0e15;border:1px solid #292934;
            padding:17px;border-radius:9px
        }

        .stat strong {
            display:block;font-size:22px;margin-top:9px
        }

        .on { color:#8bd4a0 }
        .off { color:#d78b8b }

        p { color:#aaaab8;line-height:1.5 }

        label { display:block;margin:15px 0 7px }

        input,select {
            width:100%;padding:11px;background:#09090f;
            color:white;border:1px solid #373743;border-radius:7px
        }

        input[type=checkbox] { width:auto }

        button,.button {
            display:inline-block;margin-top:17px;padding:11px 16px;
            background:#dedee8;color:#111;border:0;
            border-radius:7px;font-weight:bold;cursor:pointer
        }

        .danger {
            background:#743b42;color:white
        }

        .notice {
            background:#242431;padding:12px;border-radius:7px
        }

        .flash { color:#e9c78c }

        .user-row {
            display:flex;justify-content:space-between;
            align-items:center;gap:12px;flex-wrap:wrap;
            border-bottom:1px solid #30303b;padding:12px 0
        }

        .user-row form { margin:0 }
        .user-row button { margin:0 }

        table {
            width:100%;
            border-collapse:collapse;
            min-width:650px;
            margin-top:12px
        }

        th,td {
            text-align:left;
            padding:13px 10px;
            border-bottom:1px solid #30303b;
            font-size:13px
        }

        th {
            color:#aaaab8;
            font-weight:bold;
            background:#101018
        }

        td { color:#ddd }

        code {
            color:#c4c4d1;
            overflow-wrap:anywhere
        }

        .event-action {
            display:inline-block;
            padding:5px 8px;
            border:1px solid #454553;
            border-radius:5px;
            background:#20202b
        }

        .muted { color:#858594 }

        footer {
            text-align:center;color:#666;padding:30px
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
        <a href="{{ url_for('antinuke_page', guild_id=guild_id) }}">Anti-Nuke</a>
        <a href="{{ url_for('antinuke_history_page', guild_id=guild_id) }}">Nuke History</a>
        <a href="{{ url_for('security_page', guild_id=guild_id) }}">Security</a>
        <a href="{{ url_for('quarantine_page', guild_id=guild_id) }}">Quarantine</a>
        <a href="{{ url_for('protected_page', guild_id=guild_id) }}">Protected Users</a>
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


# --------------------------------------------------
# SERVER LIST AND OVERVIEW
# --------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():
    try:
        guilds = get_user_guilds()
    except Exception as error:
        return f"Could not retrieve servers: {error}", 500

    manageable = []

    for guild in guilds:
        permissions = int(guild.get("permissions", 0))
        if permissions & 0x8 or permissions & 0x20:
            manageable.append(guild)

    body = """
    <h1>Your Servers</h1>
    <p>Select a server to configure Penitent.</p>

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
        <div class="card">No manageable servers found.</div>
    {% endfor %}
    """

    return render_page("Servers", body, guilds=manageable)


@app.route("/server/<guild_id>")
@login_required
def server_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    config = get_config("guild_config", guild_id)
    automod = get_config("automod_config", guild_id)
    antiraid = get_config("antiraid_config", guild_id)
    antinuke = get_config("antinuke_config", guild_id)

    body = """
    <h1>{{ guild.name }}</h1>
    <p>Penitent server control panel.</p>

    <div class="grid">
        <div class="stat">
            AutoMod
            <strong class="{{ 'on' if automod.enabled else 'off' }}">
                {{ 'Enabled' if automod.enabled else 'Disabled' }}
            </strong>
        </div>

        <div class="stat">
            Anti-Raid
            <strong class="{{ 'on' if antiraid.enabled else 'off' }}">
                {{ 'Enabled' if antiraid.enabled else 'Disabled' }}
            </strong>
        </div>

        <div class="stat">
            Anti-Nuke
            <strong class="{{ 'on' if antinuke.enabled else 'off' }}">
                {{ 'Enabled' if antinuke.enabled else 'Disabled' }}
            </strong>
        </div>

        <div class="stat">
            Quarantine
            <strong class="{{ 'on' if config.quarantine_role else 'off' }}">
                {{ 'Configured' if config.quarantine_role else 'Not configured' }}
            </strong>
        </div>
    </div>

    <div class="card">
        <h2>Log destinations</h2>
        <p>General: {{ config.log_channel or 'Not configured' }}</p>
        <p>Moderation: {{ config.mod_log_channel or 'Not configured' }}</p>
        <p>Security: {{ config.security_log_channel or 'Not configured' }}</p>
    </div>
    """

    return render_page(
        "Overview", body, guild_id=guild_id, guild=guild,
        config=config, automod=automod,
        antiraid=antiraid, antinuke=antinuke
    )


# --------------------------------------------------
# LOGGING
# --------------------------------------------------

@app.route("/server/<guild_id>/logs")
@login_required
def logs_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        channels = [
            channel for channel in get_bot_channels(guild_id)
            if channel.get("type") == 0
        ]
    except Exception as error:
        return f"Could not load channels: {error}", 500

    config = get_config("guild_config", guild_id)

    body = """
    <h1>Logging Settings</h1>

    <div class="card">
        <form method="POST" action="{{ url_for('save_logs', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            {% for key, label in [
                ('log_channel', 'General Logs'),
                ('mod_log_channel', 'Moderation Logs'),
                ('security_log_channel', 'Security Logs')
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

            <button type="submit">Save Settings</button>
        </form>
    </div>
    """

    return render_page(
        "Logging", body, guild_id=guild_id,
        channels=channels, config=config, csrf=csrf_token()
    )


@app.route("/server/<guild_id>/logs/save", methods=["POST"])
@login_required
def save_logs(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        validate_csrf()

        keys = ("log_channel", "mod_log_channel", "security_log_channel")
        values = []

        for key in keys:
            raw = request.form.get(key, "").strip()
            values.append(int(raw) if raw else None)

        connection = get_connection()
        connection.execute(
            "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        connection.execute("""
            UPDATE guild_config
            SET log_channel=?, mod_log_channel=?, security_log_channel=?
            WHERE guild_id=?
        """, (*values, guild_id))

        connection.commit()
        connection.close()

        flash("Logging settings saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("logs_page", guild_id=guild_id))


# --------------------------------------------------
# AUTOMOD
# --------------------------------------------------

@app.route("/server/<guild_id>/automod")
@login_required
def automod_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    config = get_config("automod_config", guild_id)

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
                Anti-Mentions
            </label>

            <label>Maximum Mentions</label>
            <input type="number" name="max_mentions" min="1" max="50"
                   value="{{ config.max_mentions }}">

            <button type="submit">Save AutoMod</button>
        </form>
    </div>
    """

    return render_page(
        "AutoMod", body, guild_id=guild_id,
        config=config, csrf=csrf_token()
    )


@app.route("/server/<guild_id>/automod/save", methods=["POST"])
@login_required
def save_automod(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        validate_csrf()

        mentions = int(request.form.get("max_mentions", 5))
        if not 1 <= mentions <= 50:
            raise ValueError("Maximum mentions must be between 1 and 50.")

        connection = get_connection()
        connection.execute(
            "INSERT OR IGNORE INTO automod_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        connection.execute("""
            UPDATE automod_config
            SET enabled=?, anti_spam=?, anti_links=?,
                anti_mentions=?, max_mentions=?
            WHERE guild_id=?
        """, (
            int("enabled" in request.form),
            int("anti_spam" in request.form),
            int("anti_links" in request.form),
            int("anti_mentions" in request.form),
            mentions,
            guild_id
        ))

        connection.commit()
        connection.close()

        flash("AutoMod settings saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("automod_page", guild_id=guild_id))


# --------------------------------------------------
# ANTI-RAID
# --------------------------------------------------

@app.route("/server/<guild_id>/antiraid")
@login_required
def antiraid_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    config = get_config("antiraid_config", guild_id)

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

            <button type="submit">Save Anti-Raid</button>
        </form>
    </div>

    <div class="card">
        <h2>Lockdown status</h2>
        <p>{{ 'Marked active' if config.lockdown_active else 'Inactive' }}</p>
        <p>Use the bot's lockdown commands to change channel permissions.</p>
    </div>
    """

    return render_page(
        "Anti-Raid", body, guild_id=guild_id,
        config=config, csrf=csrf_token()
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
            raise ValueError("Threshold must be between 2 and 100.")

        if not 5 <= window <= 300:
            raise ValueError("Window must be between 5 and 300 seconds.")

        connection = get_connection()
        connection.execute(
            "INSERT OR IGNORE INTO antiraid_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        connection.execute("""
            UPDATE antiraid_config
            SET enabled=?, join_threshold=?, join_window=?
            WHERE guild_id=?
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
# ANTI-NUKE SETTINGS
# --------------------------------------------------

@app.route("/server/<guild_id>/antinuke")
@login_required
def antinuke_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    config = get_config("antinuke_config", guild_id)

    body = """
    <h1>Anti-Nuke Settings</h1>

    <div class="card">
        <form method="POST"
              action="{{ url_for('save_antinuke', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            <label>
                <input type="checkbox" name="enabled"
                    {% if config.enabled %}checked{% endif %}>
                Enable Anti-Nuke Monitoring
            </label>

            <label>Action Threshold</label>
            <input type="number" name="action_threshold"
                   min="2" max="20"
                   value="{{ config.action_threshold }}">

            <label>Detection Window (seconds)</label>
            <input type="number" name="action_window"
                   min="5" max="120"
                   value="{{ config.action_window }}">

            <button type="submit">Save Anti-Nuke Settings</button>
        </form>
    </div>

    <div class="card">
        <h2>Current configuration</h2>
        <p>Status: {{ 'Enabled' if config.enabled else 'Disabled' }}</p>
        <p>Threshold: {{ config.action_threshold }} actions</p>
        <p>Window: {{ config.action_window }} seconds</p>

        <a class="button"
           href="{{ url_for('antinuke_history_page', guild_id=guild_id) }}">
            View Event History
        </a>
    </div>
    """

    return render_page(
        "Anti-Nuke", body, guild_id=guild_id,
        config=config, csrf=csrf_token()
    )


@app.route("/server/<guild_id>/antinuke/save", methods=["POST"])
@login_required
def save_antinuke(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        validate_csrf()

        threshold = int(request.form.get("action_threshold", 3))
        window = int(request.form.get("action_window", 10))

        if not 2 <= threshold <= 20:
            raise ValueError("Threshold must be between 2 and 20.")

        if not 5 <= window <= 120:
            raise ValueError("Window must be between 5 and 120 seconds.")

        connection = get_connection()
        connection.execute(
            "INSERT OR IGNORE INTO antinuke_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        connection.execute("""
            UPDATE antinuke_config
            SET enabled=?, action_threshold=?, action_window=?
            WHERE guild_id=?
        """, (
            int("enabled" in request.form),
            threshold,
            window,
            guild_id
        ))

        connection.commit()
        connection.close()

        flash("Anti-Nuke settings saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("antinuke_page", guild_id=guild_id))


# --------------------------------------------------
# ANTI-NUKE EVENT HISTORY
# --------------------------------------------------

@app.route("/server/<guild_id>/antinuke/history")
@login_required
def antinuke_history_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        events = get_antinuke_events(guild_id, limit=50)
    except Exception as error:
        return f"Could not load Anti-Nuke history: {error}", 500

    body = """
    <h1>Anti-Nuke Event History</h1>

    <p>
        Recent security actions detected by Penitent.
        This page displays up to 50 recorded events.
    </p>

    {% if events is none %}
        <div class="card">
            <h2>History is not initialized</h2>
            <p>
                The antinuke_events table has not been created yet.
                Make sure the latest Anti-Nuke cog is loaded and restart
                the bot.
            </p>
        </div>

    {% elif not events %}
        <div class="card">
            <h2>No recorded events</h2>
            <p>
                No Anti-Nuke events have been recorded for this server yet.
                New matching events will appear here.
            </p>
        </div>

    {% else %}
        <div class="card">
            <div class="grid">
                <div class="stat">
                    Events displayed
                    <strong>{{ events|length }}</strong>
                </div>

                <div class="stat">
                    Monitoring
                    <strong class="{{ 'on' if enabled else 'off' }}">
                        {{ 'Enabled' if enabled else 'Disabled' }}
                    </strong>
                </div>
            </div>

            <table>
                <thead>
                    <tr>
                        <th>Event ID</th>
                        <th>Action</th>
                        <th>Executor</th>
                        <th>Target</th>
                        <th>Timestamp</th>
                    </tr>
                </thead>

                <tbody>
                    {% for event in events %}
                    <tr>
                        <td>#{{ event.id }}</td>
                        <td>
                            <span class="event-action">
                                {{ event.action }}
                            </span>
                        </td>
                        <td>
                            <code>{{ event.executor_id or 'Unknown' }}</code>
                        </td>
                        <td>
                            <code>{{ event.target_id or 'Unknown' }}</code>
                        </td>
                        <td>{{ event.created_at or 'Unknown' }}</td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
        </div>
    {% endif %}

    <a class="button"
       href="{{ url_for('antinuke_page', guild_id=guild_id) }}">
        Back to Anti-Nuke Settings
    </a>
    """

    antinuke_config = get_config("antinuke_config", guild_id)

    return render_page(
        "Anti-Nuke History",
        body,
        guild_id=guild_id,
        events=events,
        enabled=antinuke_config.get("enabled", 0)
    )


# --------------------------------------------------
# PROTECTED USERS
# --------------------------------------------------

@app.route("/server/<guild_id>/protected")
@login_required
def protected_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    protected_ids = get_protected_users(guild_id)
    protected_members = []

    for user_id in protected_ids:
        try:
            member = get_member(guild_id, user_id)
            user = member.get("user", {})

            protected_members.append({
                "id": user_id,
                "name": user.get("global_name")
                        or user.get("username")
                        or str(user_id)
            })

        except Exception:
            protected_members.append({
                "id": user_id,
                "name": "Member unavailable"
            })

    body = """
    <h1>Protected Users</h1>

    <p>
        Protected users are excluded from Penitent's Anti-Nuke response
        checks. Only protect trusted server administrators.
    </p>

    <div class="card">
        <h2>Add a protected user</h2>

        <form method="POST"
              action="{{ url_for('add_protected', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            <label>Discord User ID</label>
            <input type="text" name="user_id"
                   placeholder="Enter the member's Discord ID"
                   inputmode="numeric" required>

            <button type="submit">Add Protection</button>
        </form>

        <p>The user must currently be a member of this server.</p>
    </div>

    <div class="card">
        <h2>Protected members ({{ members|length }})</h2>

        {% for member in members %}
            <div class="user-row">
                <div>
                    <strong>{{ member.name }}</strong>
                    <p>{{ member.id }}</p>
                </div>

                <form method="POST"
                      action="{{ url_for('remove_protected', guild_id=guild_id) }}">
                    <input type="hidden" name="csrf_token" value="{{ csrf }}">
                    <input type="hidden" name="user_id" value="{{ member.id }}">
                    <button class="danger" type="submit">Remove</button>
                </form>
            </div>
        {% else %}
            <p>No protected users have been configured.</p>
        {% endfor %}
    </div>
    """

    return render_page(
        "Protected Users",
        body,
        guild_id=guild_id,
        members=protected_members,
        csrf=csrf_token()
    )


@app.route("/server/<guild_id>/protected/add", methods=["POST"])
@login_required
def add_protected(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        validate_csrf()

        raw_id = request.form.get("user_id", "").strip()

        if not raw_id.isdigit():
            raise ValueError("Enter a valid numeric Discord user ID.")

        user_id = int(raw_id)

        if user_id <= 0:
            raise ValueError("Invalid user ID.")

        member = get_member(guild_id, user_id)

        if not member or not member.get("user"):
            raise ValueError("That user is not a member of this server.")

        if str(user_id) == str(guild.get("owner_id", "")):
            raise ValueError("The server owner is already protected by Anti-Nuke.")

        add_protected_user(guild_id, user_id)
        flash("Protected user added.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("protected_page", guild_id=guild_id))


@app.route("/server/<guild_id>/protected/remove", methods=["POST"])
@login_required
def remove_protected(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        validate_csrf()

        raw_id = request.form.get("user_id", "").strip()

        if not raw_id.isdigit():
            raise ValueError("Invalid user ID.")

        removed = remove_protected_user(guild_id, int(raw_id))

        if removed:
            flash("Protected user removed.")
        else:
            flash("That user was not in the protection list.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("protected_page", guild_id=guild_id))


# --------------------------------------------------
# QUARANTINE
# --------------------------------------------------

@app.route("/server/<guild_id>/quarantine")
@login_required
def quarantine_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        roles = get_bot_roles(guild_id)
    except Exception as error:
        return f"Could not load roles: {error}", 500

    roles = [
        role for role in roles
        if role.get("name") != "@everyone"
        and not role.get("managed", False)
    ]

    config = get_config("guild_config", guild_id)

    body = """
    <h1>Quarantine Settings</h1>

    <div class="card">
        <form method="POST"
              action="{{ url_for('save_quarantine', guild_id=guild_id) }}">
            <input type="hidden" name="csrf_token" value="{{ csrf }}">

            <label>Quarantine Role</label>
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
        <h2>Channel permissions</h2>
        <p>
            This page saves the role selection only. Configure the role's
            channel permissions in Discord.
        </p>
    </div>
    """

    return render_page(
        "Quarantine", body, guild_id=guild_id,
        roles=roles, config=config, csrf=csrf_token()
    )


@app.route("/server/<guild_id>/quarantine/save", methods=["POST"])
@login_required
def save_quarantine(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    try:
        validate_csrf()

        raw_role = request.form.get("quarantine_role", "").strip()
        role_id = int(raw_role) if raw_role else None

        if role_id is not None:
            roles = get_bot_roles(guild_id)

            valid_ids = {
                int(role["id"]) for role in roles
                if role.get("name") != "@everyone"
                and not role.get("managed", False)
            }

            if role_id not in valid_ids:
                raise ValueError("Invalid quarantine role.")

        connection = get_connection()
        connection.execute(
            "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        connection.execute("""
            UPDATE guild_config SET quarantine_role=?
            WHERE guild_id=?
        """, (role_id, guild_id))

        connection.commit()
        connection.close()

        flash("Quarantine role saved.")

    except Exception as error:
        flash(str(error))

    return redirect(url_for("quarantine_page", guild_id=guild_id))


# --------------------------------------------------
# SECURITY OVERVIEW
# --------------------------------------------------

@app.route("/server/<guild_id>/security")
@login_required
def security_page(guild_id):
    guild, error = check_server_access(guild_id)
    if error:
        return error, 403

    automod = get_config("automod_config", guild_id)
    antiraid = get_config("antiraid_config", guild_id)
    antinuke = get_config("antinuke_config", guild_id)
    server_config = get_config("guild_config", guild_id)
    protected_count = len(get_protected_users(guild_id))

    body = """
    <h1>Security Overview</h1>
    <p>Security configuration for {{ guild.name }}.</p>

    <div class="grid">
        <div class="stat">
            AutoMod
            <strong class="{{ 'on' if automod.enabled else 'off' }}">
                {{ 'Enabled' if automod.enabled else 'Disabled' }}
            </strong>
        </div>

        <div class="stat">
            Anti-Raid
            <strong class="{{ 'on' if antiraid.enabled else 'off' }}">
                {{ 'Enabled' if antiraid.enabled else 'Disabled' }}
            </strong>
        </div>

        <div class="stat">
            Anti-Nuke
            <strong class="{{ 'on' if antinuke.enabled else 'off' }}">
                {{ 'Enabled' if antinuke.enabled else 'Disabled' }}
            </strong>
        </div>

        <div class="stat">
            Protected Users
            <strong>{{ protected_count }}</strong>
        </div>
    </div>

    <div class="card">
        <h2>Security Logs</h2>
        <p>
            {{ server_config.security_log_channel or
               'No security log channel configured' }}
        </p>

        <a class="button"
           href="{{ url_for('logs_page', guild_id=guild_id) }}">
            Configure Logs
        </a>
    </div>

    <div class="card">
        <h2>Anti-Nuke Protection</h2>
        <p>{{ protected_count }} protected user(s).</p>

        <a class="button"
           href="{{ url_for('protected_page', guild_id=guild_id) }}">
            Manage Protected Users
        </a>

        <a class="button"
           href="{{ url_for('antinuke_history_page', guild_id=guild_id) }}">
            View Anti-Nuke History
        </a>
    </div>
    """

    return render_page(
        "Security", body, guild_id=guild_id,
        guild=guild, automod=automod,
        antiraid=antiraid, antinuke=antinuke,
        server_config=server_config,
        protected_count=protected_count
    )


# --------------------------------------------------
# ERROR HANDLERS AND STARTUP
# --------------------------------------------------

@app.errorhandler(404)
def not_found(error):
    return "Page not found.", 404


def start_in_thread():
    """Run the dashboard next to the bot (called from bot.py)."""
    thread = threading.Thread(
        target=lambda: app.run(
            host="0.0.0.0",
            port=PORT,
            debug=False,
            use_reloader=False
        ),
        daemon=True,
        name="PenitentDashboard"
    )
    thread.start()
    print(f"[DASHBOARD] Listening on port {PORT}")


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False
    )
