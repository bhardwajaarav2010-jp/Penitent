
import time
import hashlib
from collections import defaultdict, deque

import discord
from discord.ext import commands

from config import Config


class AntiSpam(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        self.messages = defaultdict(deque)
        self.duplicates = defaultdict(deque)
        self.cooldowns = {}

        self.message_limit = 5
        self.message_window = 5

        self.duplicate_limit = 3
        self.duplicate_window = 15

        self.mention_limit = 5
        self.cooldown = 10

    def is_exempt(self, member):
        return (
            member.bot
            or member.guild_permissions.administrator
            or member.guild_permissions.manage_messages
        )

    async def log_violation(self, message, violation_type):
        logger = self.bot.get_cog("SecurityLogs")

        if logger:
            try:
                await logger.send_security_log(
                    message.guild,
                    "Anti-Spam Violation",
                    (
                        f"**User:** {message.author.mention}\n"
                        f"**Channel:** {message.channel.mention}\n"
                        f"**Violation:** {violation_type}"
                    )
                )
                return
            except discord.HTTPException:
                pass

        try:
            import aiosqlite

            async with aiosqlite.connect(Config.DATABASE_PATH) as db:
                async with db.execute(
                    """
                    SELECT security_log_channel
                    FROM guild_config
                    WHERE guild_id = ?
                    """,
                    (message.guild.id,)
                ) as cursor:
                    row = await cursor.fetchone()

            if row and row[0]:
                channel = message.guild.get_channel(row[0])

                if channel:
                    await channel.send(
                        f"⚠️ Anti-Spam: {message.author.mention} "
                        f"triggered **{violation_type}**."
                    )

        except Exception:
            pass

    async def punish(self, message, violation_type):
        now = time.monotonic()
        key = (message.guild.id, message.author.id)

        if now - self.cooldowns.get(key, 0) < self.cooldown:
            return

        self.cooldowns[key] = now

        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

        await self.log_violation(message, violation_type)

    @commands.Cog.listener()
    async def on_message(self, message):
        if not message.guild or not message.author:
            return

        if self.is_exempt(message.author):
            return

        if message.content.startswith(Config.PREFIX):
            return

        now = time.monotonic()
        key = (message.guild.id, message.author.id)

        # Message-rate detection
        history = self.messages[key]

        while history and now - history[0] > self.message_window:
            history.popleft()

        history.append(now)

        if len(history) > self.message_limit:
            await self.punish(message, "Message spam")
            return

        # Duplicate-message detection
        content_hash = hashlib.sha256(
            message.content.lower().strip().encode("utf-8")
        ).hexdigest()

        duplicate_key = (message.guild.id, message.author.id)
        duplicate_history = self.duplicates[duplicate_key]

        while (
            duplicate_history
            and now - duplicate_history[0][0] > self.duplicate_window
        ):
            duplicate_history.popleft()

        duplicate_history.append((now, content_hash))

        matching = sum(
            1 for _, saved_hash in duplicate_history
            if saved_hash == content_hash
        )

        if content_hash and matching >= self.duplicate_limit:
            await self.punish(message, "Repeated messages")
            return

        # Mention-spam detection
        mention_count = len(message.mentions)

        if mention_count >= self.mention_limit:
            await self.punish(message, "Mention spam")

    @commands.group(name="antispam", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def antispam(self, ctx):
        embed = discord.Embed(
            title="Penitent Anti-Spam",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Message Limit",
            value=f"{self.message_limit} messages"
        )

        embed.add_field(
            name="Time Window",
            value=f"{self.message_window} seconds"
        )

        embed.add_field(
            name="Duplicate Limit",
            value=f"{self.duplicate_limit} identical messages"
        )

        embed.add_field(
            name="Mention Limit",
            value=f"{self.mention_limit} mentions"
        )

        await ctx.send(embed=embed)

    @antispam.command(name="rate")
    @commands.has_permissions(manage_guild=True)
    async def set_rate(self, ctx, amount: int, seconds: int):
        if not 2 <= amount <= 20:
            return await ctx.send("Message limit must be between 2 and 20.")

        if not 2 <= seconds <= 30:
            return await ctx.send("Time window must be between 2 and 30 seconds.")

        self.message_limit = amount
        self.message_window = seconds

        await ctx.send(
            f"✅ Message limit set to **{amount} messages "
            f"per {seconds} seconds**."
        )

    @antispam.command(name="duplicates")
    @commands.has_permissions(manage_guild=True)
    async def set_duplicates(self, ctx, amount: int):
        if not 2 <= amount <= 10:
            return await ctx.send("Amount must be between 2 and 10.")

        self.duplicate_limit = amount

        await ctx.send(
            f"✅ Duplicate-message limit set to **{amount}**."
        )

    @antispam.command(name="mentions")
    @commands.has_permissions(manage_guild=True)
    async def set_mentions(self, ctx, amount: int):
        if not 2 <= amount <= 20:
            return await ctx.send("Mention limit must be between 2 and 20.")

        self.mention_limit = amount

        await ctx.send(
            f"✅ Mention limit set to **{amount} mentions**."
        )


async def setup(bot):
    await bot.add_cog(AntiSpam(bot))
