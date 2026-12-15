
import os
import json
import aiosqlite

from datetime import datetime, timezone
from config import Config


DATABASE_PATH = Config.DATABASE_PATH


# ==========================================
# DATABASE CONNECTION
# ==========================================

async def get_db():
    os.makedirs(
        os.path.dirname(DATABASE_PATH) or ".",
        exist_ok=True
    )
    return await aiosqlite.connect(DATABASE_PATH)


# ==========================================
# INITIALIZATION
# ==========================================

async def initialize():
    async with await get_db() as db:

        await db.executescript("""
        CREATE TABLE IF NOT EXISTS guild_config (
            guild_id INTEGER PRIMARY KEY,
            log_channel INTEGER,
            mod_log_channel INTEGER,
            security_log_channel INTEGER,
            quarantine_role INTEGER,
            prefix TEXT DEFAULT '?',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS moderation_cases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            reason TEXT,
            duration TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS warnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER NOT NULL,
            reason TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS automod_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            anti_spam INTEGER DEFAULT 1,
            anti_links INTEGER DEFAULT 0,
            anti_mentions INTEGER DEFAULT 1,
            max_mentions INTEGER DEFAULT 5
        );

        CREATE TABLE IF NOT EXISTS automod_violations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            violation_type TEXT NOT NULL,
            content TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS quarantine_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            moderator_id INTEGER NOT NULL,
            reason TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS quarantine_role_backup (
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role_ids TEXT NOT NULL,
            moderator_id INTEGER NOT NULL,
            quarantined_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS antiraid_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            join_threshold INTEGER DEFAULT 10,
            join_window INTEGER DEFAULT 10,
            lockdown_active INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS antinuke_config (
            guild_id INTEGER PRIMARY KEY,
            enabled INTEGER DEFAULT 0,
            action_threshold INTEGER DEFAULT 3,
            action_window INTEGER DEFAULT 10
        );

        CREATE TABLE IF NOT EXISTS antinuke_protected (
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS moderation_config (
            guild_id INTEGER PRIMARY KEY,
            dm_on_action INTEGER DEFAULT 1,
            reason_required INTEGER DEFAULT 0,
            max_warnings INTEGER DEFAULT 3,
            warning_action TEXT DEFAULT 'timeout'
        );

        CREATE TABLE IF NOT EXISTS warning_escalation (
            guild_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            last_warning_at TEXT,
            violation_count INTEGER DEFAULT 0,
            PRIMARY KEY (guild_id, user_id)
        );
        """)

        # ==================================
        # SAFE COLUMN MIGRATIONS
        # ==================================

        migrations = {
            "guild_config": {
                "log_channel": "INTEGER",
                "mod_log_channel": "INTEGER",
                "security_log_channel": "INTEGER",
                "quarantine_role": "INTEGER",
                "prefix": "TEXT DEFAULT '?'",
                "created_at": "TEXT DEFAULT CURRENT_TIMESTAMP"
            },
            "moderation_cases": {
                "duration": "TEXT",
                "reason": "TEXT",
                "created_at": "TEXT DEFAULT CURRENT_TIMESTAMP"
            },
            "warnings": {
                "reason": "TEXT",
                "created_at": "TEXT DEFAULT CURRENT_TIMESTAMP"
            },
            "automod_config": {
                "enabled": "INTEGER DEFAULT 0",
                "anti_spam": "INTEGER DEFAULT 1",
                "anti_links": "INTEGER DEFAULT 0",
                "anti_mentions": "INTEGER DEFAULT 1",
                "max_mentions": "INTEGER DEFAULT 5"
            },
            "automod_violations": {
                "channel_id": "INTEGER",
                "violation_type": "TEXT",
                "content": "TEXT",
                "created_at": "TEXT DEFAULT CURRENT_TIMESTAMP"
            },
            "antiraid_config": {
                "enabled": "INTEGER DEFAULT 0",
                "join_threshold": "INTEGER DEFAULT 10",
                "join_window": "INTEGER DEFAULT 10",
                "lockdown_active": "INTEGER DEFAULT 0"
            },
            "antinuke_config": {
                "enabled": "INTEGER DEFAULT 0",
                "action_threshold": "INTEGER DEFAULT 3",
                "action_window": "INTEGER DEFAULT 10"
            },
            "moderation_config": {
                "dm_on_action": "INTEGER DEFAULT 1",
                "reason_required": "INTEGER DEFAULT 0",
                "max_warnings": "INTEGER DEFAULT 3",
                "warning_action": "TEXT DEFAULT 'timeout'"
            }
        }

        for table, columns in migrations.items():
            async with db.execute(
                f"PRAGMA table_info({table})"
            ) as cursor:
                existing_columns = {
                    row[1] for row in await cursor.fetchall()
                }

            for column, definition in columns.items():
                if column not in existing_columns:
                    await db.execute(
                        f"ALTER TABLE {table} "
                        f"ADD COLUMN {column} {definition}"
                    )

        # ==================================
        # INDEXES
        # ==================================

        await db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_cases_guild_user
        ON moderation_cases(guild_id, user_id);

        CREATE INDEX IF NOT EXISTS idx_cases_guild
        ON moderation_cases(guild_id);

        CREATE INDEX IF NOT EXISTS idx_warnings_guild_user
        ON warnings(guild_id, user_id);

        CREATE INDEX IF NOT EXISTS idx_violations_guild_user
        ON automod_violations(guild_id, user_id);

        CREATE INDEX IF NOT EXISTS idx_violations_created
        ON automod_violations(created_at);
        """)

        await db.commit()


# ==========================================
# GUILD CONFIGURATION
# ==========================================

async def get_guild_config(guild_id):
    async with await get_db() as db:
        async with db.execute(
            "SELECT * FROM guild_config WHERE guild_id = ?",
            (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()

        if row:
            columns = [
                description[0]
                for description in cursor.description
            ]
            return dict(zip(columns, row))

        await db.execute(
            "INSERT INTO guild_config (guild_id) VALUES (?)",
            (guild_id,)
        )
        await db.commit()

        return {
            "guild_id": guild_id,
            "log_channel": None,
            "mod_log_channel": None,
            "security_log_channel": None,
            "quarantine_role": None,
            "prefix": "?"
        }


async def set_guild_config(guild_id, column, value):
    allowed = {
        "log_channel",
        "mod_log_channel",
        "security_log_channel",
        "quarantine_role",
        "prefix"
    }

    if column not in allowed:
        raise ValueError("Invalid guild configuration field.")

    await get_guild_config(guild_id)

    async with await get_db() as db:
        await db.execute(
            f"UPDATE guild_config SET {column} = ? WHERE guild_id = ?",
            (value, guild_id)
        )
        await db.commit()


# ==========================================
# AUTOMOD CONFIGURATION
# ==========================================

async def get_automod_config(guild_id):
    async with await get_db() as db:
        async with db.execute(
            "SELECT * FROM automod_config WHERE guild_id = ?",
            (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()

        if row:
            return {
                "guild_id": row[0],
                "enabled": row[1],
                "anti_spam": row[2],
                "anti_links": row[3],
                "anti_mentions": row[4],
                "max_mentions": row[5]
            }

        await db.execute(
            "INSERT INTO automod_config (guild_id) VALUES (?)",
            (guild_id,)
        )
        await db.commit()

    return {
        "guild_id": guild_id,
        "enabled": 0,
        "anti_spam": 1,
        "anti_links": 0,
        "anti_mentions": 1,
        "max_mentions": 5
    }


async def set_automod_config(guild_id, column, value):
    allowed = {
        "enabled",
        "anti_spam",
        "anti_links",
        "anti_mentions",
        "max_mentions"
    }

    if column not in allowed:
        raise ValueError("Invalid AutoMod configuration field.")

    await get_automod_config(guild_id)

    async with await get_db() as db:
        await db.execute(
            f"UPDATE automod_config SET {column} = ? WHERE guild_id = ?",
            (value, guild_id)
        )
        await db.commit()


# ==========================================
# MODERATION CASES
# ==========================================

async def create_case(
    guild_id,
    user_id,
    moderator_id,
    action,
    reason=None,
    duration=None
):
    async with await get_db() as db:
        cursor = await db.execute(
            """
            INSERT INTO moderation_cases
            (guild_id, user_id, moderator_id, action, reason, duration)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                guild_id,
                user_id,
                moderator_id,
                action,
                reason,
                duration
            )
        )

        await db.commit()
        return cursor.lastrowid


async def get_case(case_id, guild_id=None):
    async with await get_db() as db:
        if guild_id is None:
            query = """
                SELECT * FROM moderation_cases
                WHERE id = ?
            """
            params = (case_id,)
        else:
            query = """
                SELECT * FROM moderation_cases
                WHERE id = ? AND guild_id = ?
            """
            params = (case_id, guild_id)

        async with db.execute(query, params) as cursor:
            return await cursor.fetchone()


# ==========================================
# WARNINGS
# ==========================================

async def add_warning(
    guild_id,
    user_id,
    moderator_id,
    reason=None
):
    async with await get_db() as db:
        cursor = await db.execute(
            """
            INSERT INTO warnings
            (guild_id, user_id, moderator_id, reason)
            VALUES (?, ?, ?, ?)
            """,
            (guild_id, user_id, moderator_id, reason)
        )

        await db.commit()
        return cursor.lastrowid


async def get_warnings(guild_id, user_id):
    async with await get_db() as db:
        async with db.execute(
            """
            SELECT * FROM warnings
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
            """,
            (guild_id, user_id)
        ) as cursor:
            return await cursor.fetchall()


async def clear_warnings(guild_id, user_id):
    async with await get_db() as db:
        cursor = await db.execute(
            """
            DELETE FROM warnings
            WHERE guild_id = ? AND user_id = ?
            """,
            (guild_id, user_id)
        )
        await db.commit()
        return cursor.rowcount


# ==========================================
# QUARANTINE
# ==========================================

async def add_quarantine(
    guild_id,
    user_id,
    moderator_id,
    reason=None
):
    async with await get_db() as db:
        cursor = await db.execute(
            """
            INSERT INTO quarantine_records
            (guild_id, user_id, moderator_id, reason)
            VALUES (?, ?, ?, ?)
            """,
            (guild_id, user_id, moderator_id, reason)
        )
        await db.commit()
        return cursor.lastrowid


async def remove_quarantine(guild_id, user_id):
    async with await get_db() as db:
        cursor = await db.execute(
            """
            DELETE FROM quarantine_records
            WHERE guild_id = ? AND user_id = ?
            """,
            (guild_id, user_id)
        )
        await db.commit()
        return cursor.rowcount


# ==========================================
# ANTINUKE PROTECTION
# ==========================================

async def protect_user(guild_id, user_id):
    async with await get_db() as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO antinuke_protected
            (guild_id, user_id)
            VALUES (?, ?)
            """,
            (guild_id, user_id)
        )
        await db.commit()


async def unprotect_user(guild_id, user_id):
    async with await get_db() as db:
        await db.execute(
            """
            DELETE FROM antinuke_protected
            WHERE guild_id = ? AND user_id = ?
            """,
            (guild_id, user_id)
        )
        await db.commit()


async def is_protected(guild_id, user_id):
    async with await get_db() as db:
        async with db.execute(
            """
            SELECT 1 FROM antinuke_protected
            WHERE guild_id = ? AND user_id = ?
            """,
            (guild_id, user_id)
        ) as cursor:
            return await cursor.fetchone() is not None


# ==========================================
# AUTOMOD VIOLATION HISTORY
# ==========================================

async def add_violation(
    guild_id,
    user_id,
    channel_id,
    violation_type,
    content=None
):
    async with await get_db() as db:
        cursor = await db.execute(
            """
            INSERT INTO automod_violations
            (guild_id, user_id, channel_id, violation_type, content)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                guild_id,
                user_id,
                channel_id,
                violation_type,
                content
            )
        )
        await db.commit()
        return cursor.lastrowid


async def get_violations(guild_id, user_id, limit=50):
    async with await get_db() as db:
        async with db.execute(
            """
            SELECT * FROM automod_violations
            WHERE guild_id = ? AND user_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (guild_id, user_id, limit)
        ) as cursor:
            return await cursor.fetchall()


# ==========================================
# WARNING ESCALATION SETTINGS
# ==========================================

async def get_moderation_config(guild_id):
    async with await get_db() as db:
        async with db.execute(
            """
            SELECT * FROM moderation_config
            WHERE guild_id = ?
            """,
            (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()

        if row:
            return {
                "guild_id": row[0],
                "dm_on_action": row[1],
                "reason_required": row[2],
                "max_warnings": row[3],
                "warning_action": row[4]
            }

        await db.execute(
            """
            INSERT INTO moderation_config (guild_id)
            VALUES (?)
            """,
            (guild_id,)
        )
        await db.commit()

    return {
        "guild_id": guild_id,
        "dm_on_action": 1,
        "reason_required": 0,
        "max_warnings": 3,
        "warning_action": "timeout"
    }


# ==========================================
# ANTIRAID SETTINGS
# ==========================================

async def get_antiraid_config(guild_id):
    async with await get_db() as db:
        async with db.execute(
            """
            SELECT * FROM antiraid_config
            WHERE guild_id = ?
            """,
            (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()

        if row:
            return {
                "guild_id": row[0],
                "enabled": row[1],
                "join_threshold": row[2],
                "join_window": row[3],
                "lockdown_active": row[4]
            }

        await db.execute(
            "INSERT INTO antiraid_config (guild_id) VALUES (?)",
            (guild_id,)
        )
        await db.commit()

    return {
        "guild_id": guild_id,
        "enabled": 0,
        "join_threshold": 10,
        "join_window": 10,
        "lockdown_active": 0
    }


# ==========================================
# ANTINUKE SETTINGS
# ==========================================

async def get_antinuke_config(guild_id):
    async with await get_db() as db:
        async with db.execute(
            """
            SELECT * FROM antinuke_config
            WHERE guild_id = ?
            """,
            (guild_id,)
        ) as cursor:
            row = await cursor.fetchone()

        if row:
            return {
                "guild_id": row[0],
                "enabled": row[1],
                "action_threshold": row[2],
                "action_window": row[3]
            }

        await db.execute(
            "INSERT INTO antinuke_config (guild_id) VALUES (?)",
            (guild_id,)
        )
        await db.commit()

    return {
        "guild_id": guild_id,
        "enabled": 0,
        "action_threshold": 3,
        "action_window": 10
    }
