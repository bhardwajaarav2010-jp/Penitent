
import time
import re
import hashlib

from collections import defaultdict, deque

import discord
import aiosqlite

from discord.ext import commands
from config import Config


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        self.message_history = defaultdict(deque)
        self.duplicate_history = defaultdict(deque)
        self.user_cooldowns = {}

        self.SPAM_LIMIT = 5
        self.SPAM_WINDOW = 5
        self.DUPLICATE_LIMIT = 3
        self.DUPLICATE_WINDOW = 15

    # ==========================================
    # DATABASE CONFIGURATION
    # ==========================================

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT enabled, anti_spam, anti_links,
                       anti_mentions, max_mentions
                FROM automod_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            )

            row = await cursor.fetchone()

        if not row:
            return {
                "enabled": 0,
                "anti_spam": 1,
                "anti_links": 0,
                "anti_mentions": 1,
                "max_mentions": 5
            }

        return {
            "enabled": row[0],
            "anti_spam": row[1],
            "anti_links": row[2],
            "anti_mentions": row[3],
            "max_mentions": row[4]
        }

    async def update_config(self, guild_id, setting, value):
        allowed = {
            "enabled",
            "anti_spam",
            "anti_links",
            "anti_mentions",
            "max_mentions"
        }

        if setting not in allowed:
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO automod_config
                (guild_id)
                VALUES (?)
                """,
                (guild_id,)
            )

            await db.execute(
                f"""
                UPDATE automod_config
                SET {setting} = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
            )

            await db.commit()

    # ==========================================
    # EXEMPTIONS
    # ==========================================

    def is_exempt(self, member):
        if member.bot:
            return True

        permissions = member.guild_permissions

        return (
            permissions.administrator
            or permissions.manage_messages
        )

    # ==========================================
    # SECURITY LOGGING
    # ==========================================

    async def security_log(self, guild, title, description):
        security_cog = self.bot.get_cog("SecurityLogs")

        if security_cog:
            await security_cog.send_security_log(
                guild,
                title,
                description
            )
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT security_log_channel
                FROM guild_config
                WHERE guild_id = ?
                """,
                (guild.id,)
            )

            row = await cursor.fetchone()

        if not row or not row[0]:
            return

        channel = guild.get_channel(row[0])

        if not channel:
            return

        embed = discord.Embed(
            title=title,
            description=description,
            color=discord.Color.orange(),
            timestamp=discord.utils.utcnow()
        )

        try:
            await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    # ==========================================
    # VIOLATION RECORDING
    # ==========================================

    async def record_violation(
        self,
        message,
        violation_type
    ):
        content_hash = hashlib.sha256(
            (message.content or "").encode("utf-8")
        ).hexdigest()

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT INTO automod_violations
                (
                    guild_id,
                    user_id,
                    channel_id,
                    violation_type,
                    content
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    message.guild.id,
                    message.author.id,
                    message.channel.id,
                    violation_type,
                    content_hash
                )
            )

            await db.commit()

    # ==========================================
    # MESSAGE PROCESSING
    # ==========================================

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is None:
            return

        if message.author.bot or message.webhook_id:
            return

        if self.is_exempt(message.author):
            return

        config = await self.get_config(message.guild.id)

        if not config["enabled"]:
            return

        now = time.monotonic()

        user_key = (
            message.guild.id,
            message.author.id
        )

        violation = None

        # MESSAGE SPAM
        if config["anti_spam"]:
            history = self.message_history[user_key]

            history.append(now)

            while history and now - history[0] > self.SPAM_WINDOW:
                history.popleft()

            if len(history) > self.SPAM_LIMIT:
                violation = "Message Spam"

        # DUPLICATE MESSAGES
        if violation is None:
            content = (message.content or "").strip().lower()

            if len(content) >= 5:
                duplicate_key = (
                    message.guild.id,
                    message.author.id,
                    hashlib.sha256(
                        content.encode("utf-8")
                    ).hexdigest()
                )

                history = self.duplicate_history[duplicate_key]

                history.append(now)

                while (
                    history
                    and now - history[0] > self.DUPLICATE_WINDOW
                ):
                    history.popleft()

                if len(history) >= self.DUPLICATE_LIMIT:
                    violation = "Repeated Message"

        # MENTION SPAM
        if violation is None and config["anti_mentions"]:
            mention_count = (
                len(message.mentions)
                + len(message.role_mentions)
            )

            if mention_count > config["max_mentions"]:
                violation = "Mention Spam"

        if violation is None:
            return

        cooldown = self.user_cooldowns.get(user_key, 0)

        if now - cooldown < 3:
            return

        self.user_cooldowns[user_key] = now

        try:
            await message.delete()
        except (
            discord.Forbidden,
            discord.NotFound,
            discord.HTTPException
        ):
            return

        await self.record_violation(
            message,
            violation
        )

        await self.security_log(
            message.guild,
            "AutoMod Violation",
            (
                f"**Member:** {message.author.mention}\n"
                f"**Channel:** {message.channel.mention}\n"
                f"**Violation:** {violation}\n"
                f"**Message ID:** `{message.id}`"
            )
        )

        try:
            await message.channel.send(
                f"{message.author.mention}, your message was removed "
                f"by AutoMod: **{violation}**.",
                delete_after=5
            )
        except discord.HTTPException:
            pass

    # ==========================================
    # CONFIGURATION COMMANDS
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
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Enabled",
            value="Yes" if config["enabled"] else "No",
            inline=True
        )

        embed.add_field(
            name="Anti-Spam",
            value="On" if config["anti_spam"] else "Off",
            inline=True
        )

        embed.add_field(
            name="Anti-Links",
            value="On" if config["anti_links"] else "Off",
            inline=True
        )

        embed.add_field(
            name="Anti-Mentions",
            value="On" if config["anti_mentions"] else "Off",
            inline=True
        )

        embed.add_field(
            name="Mention Limit",
            value=config["max_mentions"],
            inline=True
        )

        await ctx.send(embed=embed)

    @automod.command(name="enable")
    @commands.has_permissions(manage_guild=True)
    async def enable(self, ctx):
        await self.update_config(ctx.guild.id, "enabled", 1)
        await ctx.send("AutoMod enabled.")

    @automod.command(name="disable")
    @commands.has_permissions(manage_guild=True)
    async def disable(self, ctx):
        await self.update_config(ctx.guild.id, "enabled", 0)
        await ctx.send("AutoMod disabled.")

    @automod.command(name="spam")
    @commands.has_permissions(manage_guild=True)
    async def spam(self, ctx, state: str):
        if state.lower() not in ("on", "off"):
            return await ctx.send("Use `?automod spam on/off`.")

        value = 1 if state.lower() == "on" else 0

        await self.update_config(
            ctx.guild.id,
            "anti_spam",
            value
        )

        await ctx.send(
            f"Anti-Spam {'enabled' if value else 'disabled'}."
        )

    @automod.command(name="mentions")
    @commands.has_permissions(manage_guild=True)
    async def mentions(self, ctx, amount: int):
        if not 1 <= amount <= 50:
            return await ctx.send(
                "Mention limit must be between 1 and 50."
            )

        await self.update_config(
            ctx.guild.id,
            "max_mentions",
            amount
        )

        await ctx.send(
            f"Mention limit set to **{amount}**."
        )

    @automod.command(name="links")
    @commands.has_permissions(manage_guild=True)
    async def links(self, ctx, state: str):
        if state.lower() not in ("on", "off"):
            return await ctx.send("Use `?automod links on/off`.")

        value = 1 if state.lower() == "on" else 0

        await self.update_config(
            ctx.guild.id,
            "anti_links",
            value
        )

        await ctx.send(
            f"Anti-Links {'enabled' if value else 'disabled'}."
        )

    @automod.command(name="mentionfilter")
    @commands.has_permissions(manage_guild=True)
    async def mentionfilter(self, ctx, state: str):
        if state.lower() not in ("on", "off"):
            return await ctx.send(
                "Use `?automod mentionfilter on/off`."
            )

        value = 1 if state.lower() == "on" else 0

        await self.update_config(
            ctx.guild.id,
            "anti_mentions",
            value
        )

        await ctx.send(
            f"Mention filter {'enabled' if value else 'disabled'}."
        )


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
