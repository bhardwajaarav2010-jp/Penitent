
import re
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands
import aiosqlite

from config import Config


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        # In-memory message tracking
        self.message_history = defaultdict(lambda: deque())

        self.spam_limit = 5
        self.spam_window = 5

        self.link_pattern = re.compile(
            r"(https?://|www\.|discord\.gg/|discord(?:app)?\.com/invite/)",
            re.IGNORECASE
        )

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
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

        if row is None:
            return (0, 1, 0, 1, 5)

        return row

    async def update_config(self, guild_id, column, value):
        allowed_columns = {
            "enabled",
            "anti_spam",
            "anti_links",
            "anti_mentions",
            "max_mentions"
        }

        if column not in allowed_columns:
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO automod_config
                (guild_id, enabled, anti_spam, anti_links,
                 anti_mentions, max_mentions)
                VALUES (?, 0, 1, 0, 1, 5)
                """,
                (guild_id,)
            )

            await db.execute(
                f"""
                UPDATE automod_config
                SET {column} = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
            )

            await db.commit()

    def is_exempt(self, member):
        return (
            member.guild_permissions.administrator
            or member.guild_permissions.manage_messages
            or member.bot
        )

    async def report_violation(self, message, reason):
        try:
            await message.delete()
        except discord.NotFound:
            return
        except discord.Forbidden:
            return

        try:
            await message.channel.send(
                f"{message.author.mention}, your message was removed: **{reason}**.",
                delete_after=5
            )
        except discord.Forbidden:
            pass

    @commands.Cog.listener()
    async def on_message(self, message):
        if not message.guild or message.author.bot:
            return

        if not isinstance(message.author, discord.Member):
            return

        if self.is_exempt(message.author):
            return

        config = await self.get_config(message.guild.id)

        enabled, anti_spam, anti_links, anti_mentions, max_mentions = config

        if not enabled:
            return

        # Anti-spam
        if anti_spam:
            key = (message.guild.id, message.author.id)
            now = time.monotonic()

            history = self.message_history[key]
            history.append(now)

            while history and now - history[0] > self.spam_window:
                history.popleft()

            if len(history) > self.spam_limit:
                await self.report_violation(
                    message,
                    "Sending messages too quickly"
                )
                return

        # Anti-link
        if anti_links and self.link_pattern.search(message.content):
            await self.report_violation(
                message,
                "Links are not allowed here"
            )
            return

        # Anti-mentions
        if anti_mentions:
            mention_count = len(message.mentions) + len(message.role_mentions)

            if mention_count > max_mentions:
                await self.report_violation(
                    message,
                    f"Too many mentions (maximum: {max_mentions})"
                )

    @commands.group(invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def automod(self, ctx):
        await ctx.send(
            "Use `?automod status`, `?automod enable`, or `?automod disable`."
        )

    @automod.command(name="enable")
    @commands.has_permissions(manage_guild=True)
    async def automod_enable(self, ctx):
        await self.update_config(ctx.guild.id, "enabled", 1)
        await ctx.send("AutoMod has been **enabled**.")

    @automod.command(name="disable")
    @commands.has_permissions(manage_guild=True)
    async def automod_disable(self, ctx):
        await self.update_config(ctx.guild.id, "enabled", 0)
        await ctx.send("AutoMod has been **disabled**.")

    @automod.command(name="spam")
    @commands.has_permissions(manage_guild=True)
    async def automod_spam(self, ctx, setting: str):
        setting = setting.lower()

        if setting not in ("on", "off"):
            return await ctx.send("Usage: `?automod spam on/off`")

        await self.update_config(
            ctx.guild.id,
            "anti_spam",
            1 if setting == "on" else 0
        )

        await ctx.send(f"Anti-spam: **{setting.upper()}**")

    @automod.command(name="links")
    @commands.has_permissions(manage_guild=True)
    async def automod_links(self, ctx, setting: str):
        setting = setting.lower()

        if setting not in ("on", "off"):
            return await ctx.send("Usage: `?automod links on/off`")

        await self.update_config(
            ctx.guild.id,
            "anti_links",
            1 if setting == "on" else 0
        )

        await ctx.send(f"Anti-links: **{setting.upper()}**")

    @automod.command(name="mentions")
    @commands.has_permissions(manage_guild=True)
    async def automod_mentions(self, ctx, limit: int):
        if not 1 <= limit <= 50:
            return await ctx.send("Mention limit must be between 1 and 50.")

        await self.update_config(ctx.guild.id, "max_mentions", limit)
        await self.update_config(ctx.guild.id, "anti_mentions", 1)

        await ctx.send(
            f"Anti-mentions enabled. Maximum mentions per message: **{limit}**."
        )

    @automod.command(name="status")
    @commands.has_permissions(manage_guild=True)
    async def automod_status(self, ctx):
        config = await self.get_config(ctx.guild.id)

        enabled, spam, links, mentions, max_mentions = config

        embed = discord.Embed(
            title="Penitent | AutoMod",
            color=discord.Color.dark_grey()
        )

        embed.add_field(
            name="System",
            value="Enabled" if enabled else "Disabled",
            inline=False
        )

        embed.add_field(
            name="Anti-Spam",
            value="Enabled" if spam else "Disabled"
        )

        embed.add_field(
            name="Anti-Links",
            value="Enabled" if links else "Disabled"
        )

        embed.add_field(
            name="Anti-Mentions",
            value=(
                f"Enabled | Limit: {max_mentions}"
                if mentions else "Disabled"
            )
        )

        await ctx.send(embed=embed)

    @automod.error
    async def automod_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need **Manage Server** permission.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("Missing argument. Check the AutoMod command usage.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("Invalid argument.")


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
