
import os
import aiosqlite
from config import Config


class Database:

    def __init__(self):
        self.path = Config.DATABASE_PATH

    async def initialize(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)

        async with aiosqlite.connect(self.path) as db:

            await db.execute("""
                CREATE TABLE IF NOT EXISTS guild_config (
                    guild_id INTEGER PRIMARY KEY,
                    log_channel INTEGER,
                    mod_log_channel INTEGER,
                    quarantine_role INTEGER,
                    prefix TEXT DEFAULT '?'
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS warnings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

            await db.execute("""
                CREATE TABLE IF NOT EXISTS moderation_cases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    reason TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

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

            await db.execute("""
                CREATE TABLE IF NOT EXISTS quarantine_records (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    moderator_id INTEGER NOT NULL,
                    reason TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)

            await db.commit()

        print("[DATABASE] Initialized successfully.")

    async def add_warning(self, guild_id, user_id, moderator_id, reason):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("""
                INSERT INTO warnings
                (guild_id, user_id, moderator_id, reason)
                VALUES (?, ?, ?, ?)
            """, (guild_id, user_id, moderator_id, reason))

            await db.commit()
            return cursor.lastrowid

    async def get_warnings(self, guild_id, user_id):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("""
                SELECT id, moderator_id, reason, created_at
                FROM warnings
                WHERE guild_id = ? AND user_id = ?
                ORDER BY id DESC
            """, (guild_id, user_id))

            return await cursor.fetchall()

    async def clear_warnings(self, guild_id, user_id):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("""
                DELETE FROM warnings
                WHERE guild_id = ? AND user_id = ?
            """, (guild_id, user_id))

            await db.commit()
            return cursor.rowcount

    async def get_guild_config(self, guild_id):
        async with aiosqlite.connect(self.path) as db:
            cursor = await db.execute("""
                SELECT * FROM guild_config
                WHERE guild_id = ?
            """, (guild_id,))

            return await cursor.fetchone()


db = Database()
