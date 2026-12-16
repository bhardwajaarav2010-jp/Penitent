
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands

import database
from config import Config


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.message_history = defaultdict(deque)
        self.duplicate_history = defaultdict(deque)
        self.cooldowns = {}

        self.spam_limit = 5
        self.spam_window = 5
        self.duplicate_limit = 3
        self.duplicate_window = 15
        self.violation_cooldown = 10

    def is_exempt(self, message):
        member = message.author

        return (
            member.bot
            or member.guild_permissions.administrator
            or member.guild_permissions.manage_messages
            or message.content.startswith(Config.PREFIX)
        )

    async def record_violation(self, message, violation_type):
        content = message.content[:500]

        await database.add_violation(
            message.guild.id,
            message.author.id,
            message.channel.id,
            violation_type,
            content
        )

        escalation = self.bot.get_cog("WarningEscalation")

        if escalation:
            try:
                await escalation.process_violation(
                    message.guild,
                    message.author
                )
            except Exception:
                pass

        logger = self.bot.get_cog("SecurityLogs")

        if logger:
            try:
                await logger.send_security_log(
                    message.guild,
                    "AutoMod Violation",
                    (
                        f"**User:** {message.author.mention}\n"
                        f"**Channel:** {message.channel.mention}\n"
                        f"**Violation:** {violation_type}"
                    )
                )
            except discord.HTTPException:
                pass

    async def handle_violation(self, message, violation_type):
        key = (message.guild.id, message.author.id)
        now = time.monotonic()

        if now - self.cooldowns.get(key, 0) < self.violation_cooldown:
            return

        self.cooldowns[key] = now

        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            pass

        await self.record_violation(message, violation_type)

    @commands.Cog.listener()
    async def on_message(self, message):
        if not message.guild or self.is_exempt(message):
            return

        config = await database.get_automod_config(message.guild.id)

        if not config or not config[1]:
            return

        # Spam filter
        spam_exempt = await database.is_channel_exempt(
            message.guild.id,
            message.channel.id,
            "spam"
        )

        if config[2] and not spam_exempt:
            now = time.monotonic()
            key = (message.guild.id, message.author.id)
            history = self.message_history[key]

            while history and now - history[0] > self.spam_window:
                history.popleft()

            history.append(now)

            if len(history) > self.spam_limit:
                await self.handle_violation(message, "Message spam")
                return

            # Duplicate message filter
            content = message.content.strip().lower()

            if content:
                duplicates = self.duplicate_history[key]

                while (
                    duplicates
                    and now - duplicates[0][0] > self.duplicate_window
                ):
                    duplicates.popleft()

                duplicates.append((now, content))

                matching = sum(
                    1 for _, saved in duplicates
                    if saved == content
                )

                if matching >= self.duplicate_limit:
                    await self.handle_violation(
                        message,
                        "Repeated messages"
                    )
                    return

        # Mention filter
        mentions_exempt = await database.is_channel_exempt(
            message.guild.id,
            message.channel.id,
            "mentions"
        )

        if config[4] and not mentions_exempt:
            mention_count = len(message.mentions)

            if mention_count >= config[5]:
                await self.handle_violation(
                    message,
                    "Mention spam"
                )

    @commands.group(name="automod", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def automod(self, ctx):
        config = await database.get_automod_config(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent AutoMod",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Status",
            value="Enabled" if config[1] else "Disabled"
        )

        embed.add_field(
            name="Anti-Spam",
            value="Enabled" if config[2] else "Disabled"
        )

        embed.add_field(
            name="Anti-Links",
            value="Enabled" if config[3] else "Disabled"
        )

        embed.add_field(
            name="Anti-Mentions",
            value="Enabled" if config[4] else "Disabled"
        )

        embed.add_field(
            name="Mention Limit",
            value=str(config[5])
        )

        await ctx.send(embed=embed)

    @automod.command(name="enable")
    @commands.has_permissions(manage_guild=True)
    async def enable_automod(self, ctx):
        await database.set_automod_config(
            ctx.guild.id,
            "enabled",
            1
        )

        await ctx.send("✅ AutoMod enabled.")

    @automod.command(name="disable")
    @commands.has_permissions(manage_guild=True)
    async def disable_automod(self, ctx):
        await database.set_automod_config(
            ctx.guild.id,
            "enabled",
            0
        )

        await ctx.send("❌ AutoMod disabled.")

    @automod.command(name="spam")
    @commands.has_permissions(manage_guild=True)
    async def spam_filter(self, ctx, state: str):
        if state.lower() not in {"on", "off"}:
            return await ctx.send("Use `on` or `off`.")

        await database.set_automod_config(
            ctx.guild.id,
            "anti_spam",
            int(state.lower() == "on")
        )

        await ctx.send(f"✅ Anti-spam turned {state.lower()}.")

    @automod.command(name="links")
    @commands.has_permissions(manage_guild=True)
    async def links_filter(self, ctx, state: str):
        if state.lower() not in {"on", "off"}:
            return await ctx.send("Use `on` or `off`.")

        await database.set_automod_config(
            ctx.guild.id,
            "anti_links",
            int(state.lower() == "on")
        )

        await ctx.send(f"✅ Anti-links turned {state.lower()}.")

    @automod.command(name="mentions")
    @commands.has_permissions(manage_guild=True)
    async def mentions_filter(self, ctx, amount: int):
        if not 1 <= amount <= 50:
            return await ctx.send(
                "Mention limit must be between 1 and 50."
            )

        await database.set_automod_config(
            ctx.guild.id,
            "max_mentions",
            amount
        )

        await ctx.send(
            f"✅ Mention limit set to **{amount}**."
        )

    @automod.command(name="mentionfilter")
    @commands.has_permissions(manage_guild=True)
    async def mention_filter_toggle(self, ctx, state: str):
        if state.lower() not in {"on", "off"}:
            return await ctx.send("Use `on` or `off`.")

        await database.set_automod_config(
            ctx.guild.id,
            "anti_mentions",
            int(state.lower() == "on")
        )

        await ctx.send(
            f"✅ Mention filter turned {state.lower()}."
        )


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
