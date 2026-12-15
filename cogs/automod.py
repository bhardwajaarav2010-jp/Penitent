
import re
import time
import hashlib
from collections import defaultdict, deque

import aiosqlite
import discord

from discord.ext import commands
from config import Config


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        # Message history is kept in memory.
        self.message_history = defaultdict(deque)
        self.duplicate_history = defaultdict(deque)

        # Prevent repeated warnings and log spam.
        self.violation_cooldowns = {}
        self.warning_cooldowns = {}

        self.spam_limit = 5
        self.spam_window = 5
        self.duplicate_limit = 3
        self.duplicate_window = 15
        self.violation_cooldown = 10
        self.warning_cooldown = 60

    async def get_connection(self):
        return await aiosqlite.connect(Config.DATABASE_PATH)

    # ==========================================
    # DATABASE
    # ==========================================

    async def get_config(self, guild_id):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT enabled, anti_spam, anti_links,
                       anti_mentions, max_mentions
                FROM automod_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            ) as cursor:
                row = await cursor.fetchone()

            if row:
                return {
                    "enabled": bool(row[0]),
                    "anti_spam": bool(row[1]),
                    "anti_links": bool(row[2]),
                    "anti_mentions": bool(row[3]),
                    "max_mentions": int(row[4])
                }

            await db.execute(
                """
                INSERT INTO automod_config
                (guild_id, enabled, anti_spam, anti_links,
                 anti_mentions, max_mentions)
                VALUES (?, 0, 1, 0, 1, 5)
                """,
                (guild_id,)
            )
            await db.commit()

        return {
            "enabled": False,
            "anti_spam": True,
            "anti_links": False,
            "anti_mentions": True,
            "max_mentions": 5
        }

    async def update_config(self, guild_id, column, value):
        allowed_columns = {
            "enabled",
            "anti_spam",
            "anti_links",
            "anti_mentions",
            "max_mentions"
        }

        if column not in allowed_columns:
            raise ValueError("Invalid AutoMod configuration field.")

        await self.get_config(guild_id)

        async with await self.get_connection() as db:
            await db.execute(
                f"""
                UPDATE automod_config
                SET {column} = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
            )
            await db.commit()

    async def record_violation(self, message, violation):
        content_hash = hashlib.sha256(
            message.content.encode("utf-8", errors="ignore")
        ).hexdigest()

        async with await self.get_connection() as db:
            await db.execute(
                """
                INSERT INTO automod_violations
                (
                    guild_id,
                    user_id,
                    channel_id,
                    violation_type,
                    content,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                """,
                (
                    message.guild.id,
                    message.author.id,
                    message.channel.id,
                    violation,
                    content_hash
                )
            )
            await db.commit()

    # ==========================================
    # SECURITY LOGGING
    # ==========================================

    async def send_security_log(self, guild, title, description):
        security_logs = self.bot.get_cog("SecurityLogs")

        if security_logs:
            try:
                await security_logs.send_security_log(
                    guild,
                    title,
                    description
                )
                return
            except Exception:
                pass

        try:
            async with await self.get_connection() as db:
                async with db.execute(
                    """
                    SELECT security_log_channel
                    FROM guild_config
                    WHERE guild_id = ?
                    """,
                    (guild.id,)
                ) as cursor:
                    row = await cursor.fetchone()

            if not row or not row[0]:
                return

            channel = guild.get_channel(row[0])

            if channel is None:
                return

            embed = discord.Embed(
                title=title,
                description=description,
                color=discord.Color.orange(),
                timestamp=discord.utils.utcnow()
            )

            await channel.send(embed=embed)

        except (aiosqlite.Error, discord.HTTPException):
            pass

    # ==========================================
    # EXEMPTIONS
    # ==========================================

    def is_exempt(self, message):
        if not message.guild:
            return True

        if message.author.bot or message.webhook_id:
            return True

        if message.author.guild_permissions.administrator:
            return True

        if message.author.guild_permissions.manage_messages:
            return True

        # Do not moderate Penitent's own prefix commands.
        prefix = Config.PREFIX

        if message.content.startswith(prefix):
            return True

        return False

    # ==========================================
    # SPAM DETECTION
    # ==========================================

    def check_spam(self, message):
        key = (message.guild.id, message.author.id)
        now = time.monotonic()

        history = self.message_history[key]

        while history and now - history[0] > self.spam_window:
            history.popleft()

        history.append(now)

        return len(history) >= self.spam_limit

    # ==========================================
    # DUPLICATE MESSAGE DETECTION
    # ==========================================

    def check_duplicate(self, message):
        key = (message.guild.id, message.author.id)
        now = time.monotonic()

        normalized = re.sub(
            r"\s+",
            " ",
            message.content.strip().lower()
        )

        if not normalized:
            return False

        history = self.duplicate_history[key]

        while history and now - history[0][0] > self.duplicate_window:
            history.popleft()

        history.append((now, normalized))

        duplicates = sum(
            1 for _, content in history
            if content == normalized
        )

        return duplicates >= self.duplicate_limit

    # ==========================================
    # MENTION DETECTION
    # ==========================================

    def check_mentions(self, message, max_mentions):
        unique_mentions = set()

        for member in message.mentions:
            unique_mentions.add(member.id)

        return len(unique_mentions) > max_mentions

    # ==========================================
    # VIOLATION HANDLER
    # ==========================================

    async def handle_violation(self, message, violation):
        key = (message.guild.id, message.author.id)
        now = time.monotonic()

        last_violation = self.violation_cooldowns.get(key, 0)

        if now - last_violation < self.violation_cooldown:
            return

        self.violation_cooldowns[key] = now

        try:
            await message.delete()
        except discord.NotFound:
            pass
        except discord.Forbidden:
            await self.send_security_log(
                message.guild,
                "AutoMod Permission Error",
                f"Penitent could not delete a message from "
                f"{message.author.mention} in {message.channel.mention}."
            )
            return
        except discord.HTTPException:
            return

        try:
            await self.record_violation(message, violation)
        except aiosqlite.Error:
            await self.send_security_log(
                message.guild,
                "AutoMod Database Error",
                "Penitent could not save an AutoMod violation."
            )

        await self.send_security_log(
            message.guild,
            "AutoMod Violation",
            (
                f"**Member:** {message.author.mention}\n"
                f"**Channel:** {message.channel.mention}\n"
                f"**Violation:** `{violation}`\n"
                f"**Action:** Message deleted"
            )
        )

        try:
            await message.channel.send(
                f"{message.author.mention}, your message was removed "
                f"by Penitent AutoMod. Reason: **{violation}**.",
                delete_after=5
            )
        except discord.HTTPException:
            pass

    # ==========================================
    # MESSAGE LISTENER
    # ==========================================

    @commands.Cog.listener()
    async def on_message(self, message):
        if self.is_exempt(message):
            return

        config = await self.get_config(message.guild.id)

        if not config["enabled"]:
            return

        # Spam detection
        if config["anti_spam"]:
            if self.check_spam(message):
                await self.handle_violation(
                    message,
                    "Message spam"
                )
                return

        # Duplicate message detection
        if config["anti_spam"]:
            if self.check_duplicate(message):
                await self.handle_violation(
                    message,
                    "Repeated messages"
                )
                return

        # Mention detection
        if config["anti_mentions"]:
            if self.check_mentions(
                message,
                config["max_mentions"]
            ):
                await self.handle_violation(
                    message,
                    "Mention spam"
                )
                return

        # Link filtering is handled by cogs/antiinvite.py.
        # Both cogs use the same automod_config.anti_links setting.

    # ==========================================
    # AUTOMOD COMMANDS
    # ==========================================

    @commands.group(
        name="automod",
        invoke_without_command=True
    )
    @commands.has_permissions(manage_guild=True)
    async def automod(self, ctx):
        config = await self.get_config(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent AutoMod",
            color=discord.Color.blurple()
        )

        embed.add_field(
            name="Status",
            value="Enabled" if config["enabled"] else "Disabled",
            inline=True
        )

        embed.add_field(
            name="Anti-Spam",
            value="Enabled" if config["anti_spam"] else "Disabled",
            inline=True
        )

        embed.add_field(
            name="Anti-Links",
            value="Enabled" if config["anti_links"] else "Disabled",
            inline=True
        )

        embed.add_field(
            name="Anti-Mentions",
            value="Enabled" if config["anti_mentions"] else "Disabled",
            inline=True
        )

        embed.add_field(
            name="Mention Limit",
            value=str(config["max_mentions"]),
            inline=True
        )

        embed.set_footer(
            text="Penitent Moderation System"
        )

        await ctx.send(embed=embed)

    @automod.command(name="enable")
    @commands.has_permissions(manage_guild=True)
    async def automod_enable(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "enabled",
            1
        )

        await ctx.send("✅ AutoMod has been enabled.")

    @automod.command(name="disable")
    @commands.has_permissions(manage_guild=True)
    async def automod_disable(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "enabled",
            0
        )

        await ctx.send("❌ AutoMod has been disabled.")

    @automod.command(name="spam")
    @commands.has_permissions(manage_guild=True)
    async def automod_spam(self, ctx, state: str):
        state = state.lower()

        if state not in ("on", "off"):
            return await ctx.send(
                "Usage: `?automod spam on/off`"
            )

        await self.update_config(
            ctx.guild.id,
            "anti_spam",
            1 if state == "on" else 0
        )

        await ctx.send(
            f"✅ Anti-spam is now **{state}**."
        )

    @automod.command(name="links")
    @commands.has_permissions(manage_guild=True)
    async def automod_links(self, ctx, state: str):
        state = state.lower()

        if state not in ("on", "off"):
            return await ctx.send(
                "Usage: `?automod links on/off`"
            )

        await self.update_config(
            ctx.guild.id,
            "anti_links",
            1 if state == "on" else 0
        )

        await ctx.send(
            f"✅ Anti-links is now **{state}**."
        )

    @automod.command(name="mentions")
    @commands.has_permissions(manage_guild=True)
    async def automod_mentions(self, ctx, limit: int):
        if not 1 <= limit <= 50:
            return await ctx.send(
                "❌ Mention limit must be between 1 and 50."
            )

        await self.update_config(
            ctx.guild.id,
            "max_mentions",
            limit
        )

        await ctx.send(
            f"✅ Maximum mentions set to **{limit}**."
        )

    @automod.command(name="mentionfilter")
    @commands.has_permissions(manage_guild=True)
    async def automod_mentionfilter(self, ctx, state: str):
        state = state.lower()

        if state not in ("on", "off"):
            return await ctx.send(
                "Usage: `?automod mentionfilter on/off`"
            )

        await self.update_config(
            ctx.guild.id,
            "anti_mentions",
            1 if state == "on" else 0
        )

        await ctx.send(
            f"✅ Mention filter is now **{state}**."
        )


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
