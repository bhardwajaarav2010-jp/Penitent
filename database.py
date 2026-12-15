
import os
import aiosqlite

from config import Config


DATABASE_PATH = Config.DATABASE_PATH


async def initialize():
    """Create database directory and initialize all tables."""

    os.makedirs(os.path.dirname(DATABASE_PATH) or ".", exist_ok=True)

    async with aiosqlite.connect(DATABASE_PATH) as db:

        await db.execute("PRAGMA foreign_keys = ON")

        # =====================================
        # GUILD CONFIGURATION
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS guild_config (
            guild_id INTEGER PRIMARY KEY,
            log_channel INTEGER,
            mod_log_channel INTEGER,
            security_log_channel INTEGER,
            quarantine_role INTEGER,
            prefix TEXT DEFAULT '?',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # =====================================
        # MODERATION CASES
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS moderation_cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER,
            action TEXT NOT NULL,
            reason TEXT,
            duration INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # =====================================
        # WARNINGS
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS warnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER,
            reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # =====================================
        # AUTOMOD CONFIGURATION
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS automod_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            anti_spam INTEGER DEFAULT 1,
            anti_links INTEGER DEFAULT 0,
            anti_mentions INTEGER DEFAULT 1,
            max_mentions INTEGER DEFAULT 5
        )
        """)

        # =====================================
        # QUARANTINE RECORDS
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS quarantine_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER,
            reason TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # =====================================
        # ANTIRAID CONFIGURATION
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS antiraid_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            join_threshold INTEGER DEFAULT 8,
            join_window INTEGER DEFAULT 10,
            lockdown_active INTEGER DEFAULT 0
        )
        """)

        # =====================================
        # ANTINUKE CONFIGURATION
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS antinuke_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            action_threshold INTEGER DEFAULT 4,
            action_window INTEGER DEFAULT 10
        )
        """)

        # =====================================
        # ANTINUKE PROTECTED USERS
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS antinuke_protected (
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY (guild_id, user_id)
        )
        """)

        # =====================================
        # AUTOMOD VIOLATIONS
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS automod_violations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            channel_id INTEGER,
            violation_type TEXT NOT NULL,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """)

        # =====================================
        # MODERATION SETTINGS
        # =====================================

        await db.execute("""
        CREATE TABLE IF NOT EXISTS moderation_config (
            guild_id INTEGER PRIMARY KEY,
            dm_on_action INTEGER DEFAULT 1,
            reason_required INTEGER DEFAULT 0,
            max_warnings INTEGER DEFAULT 5,
            warning_action TEXT DEFAULT 'none'
        )
        """)

        # =====================================
        # INDEXES
        # =====================================

        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_cases_guild_user
        ON moderation_cases(guild_id, user_id)
        """)

        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_warnings_guild_user
        ON warnings(guild_id, user_id)
        """)

        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_violations_guild_user
        ON automod_violations(guild_id, user_id)
        """)

        await db.commit()

    print("[DATABASE] Penitent database initialized.")


# =====================================
# WARNING FUNCTIONS
# =====================================

async def add_warning(guild_id, user_id, moderator_id, reason):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("""
            INSERT INTO warnings
            (guild_id, user_id, moderator_id, reason)
            VALUES (?, ?, ?, ?)
        """, (guild_id, user_id, moderator_id, reason))

        await db.commit()
        return cursor.lastrowid


async def get_warnings(guild_id, user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("""
            SELECT id, moderator_id, reason, created_at
            FROM warnings
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
        """, (guild_id, user_id)) as cursor:
            return await cursor.fetchall()


async def clear_warnings(guild_id, user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            DELETE FROM warnings
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))

        await db.commit()


# =====================================
# MODERATION CASE FUNCTIONS
# =====================================

async def create_case(
    guild_id,
    user_id,
    moderator_id,
    action,
    reason=None,
    duration=None
):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute("""
            INSERT INTO moderation_cases
            (guild_id, user_id, moderator_id, action, reason, duration)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            guild_id,
            user_id,
            moderator_id,
            action,
            reason,
            duration
        ))

        await db.commit()
        return cursor.lastrowid


async def get_case(case_id, guild_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("""
            SELECT *
            FROM moderation_cases
            WHERE id = ? AND guild_id = ?
        """, (case_id, guild_id)) as cursor:
            return await cursor.fetchone()


async def get_guild_config(guild_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("""
            SELECT *
            FROM guild_config
            WHERE guild_id = ?
        """, (guild_id,)) as cursor:
            return await cursor.fetchone()


# =====================================
# AUTOMOD FUNCTIONS
# =====================================

async def get_automod_config(guild_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        async with db.execute("""
            SELECT *
            FROM automod_config
            WHERE guild_id = ?
        """, (guild_id,)) as cursor:
            return await cursor.fetchone()


async def set_automod_config(guild_id, setting, value):
    allowed = {
        "enabled",
        "anti_spam",
        "anti_links",
        "anti_mentions",
        "max_mentions"
    }

    if setting not in allowed:
        raise ValueError("Invalid AutoMod setting")

    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            INSERT OR IGNORE INTO automod_config (guild_id)
            VALUES (?)
        """, (guild_id,))

        await db.execute(
            f"UPDATE automod_config SET {setting} = ? WHERE guild_id = ?",
            (value, guild_id)
        )

        await db.commit()


# =====================================
# QUARANTINE FUNCTIONS
# =====================================

async def add_quarantine(
    guild_id,
    user_id,
    moderator_id,
    reason=None
):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            INSERT INTO quarantine_records
            (guild_id, user_id, moderator_id, reason)
            VALUES (?, ?, ?, ?)
        """, (guild_id, user_id, moderator_id, reason))

        await db.commit()


async def remove_quarantine(guild_id, user_id):
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute("""
            DELETE FROM quarantine_records
            WHERE guild_id = ? AND user_id = ?
        """, (guild_id, user_id))

        await db.commit()


print("[DATABASE] Database module loaded.")
