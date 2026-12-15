
import aiosqlite
from config import Config

class Database:

    def __init__(self):
        self.path = Config.DATABASE_PATH

    async def initialize(self):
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

db = Database()
