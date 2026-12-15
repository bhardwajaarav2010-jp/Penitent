
import time
import discord
import aiosqlite

from collections import defaultdict, deque
from discord.ext import commands
from config import Config


class AntiNuke(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.action_history = defaultdict(deque)

        self.monitored_actions = {
            discord.AuditLogAction.channel_delete,
            discord.AuditLogAction.channel_create,
            discord.AuditLogAction.role_delete,
            discord.AuditLogAction.role_create,
            discord.AuditLogAction.role_update,
            discord.AuditLogAction.webhook_create,
            discord.AuditLogAction.webhook_delete,
        }

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute("""
                SELECT enabled, action_threshold, action_window
                FROM antinuke_config
                WHERE guild_id = ?
            """, (guild_id,)) as cursor:
                row = await cursor.fetchone()

        return row or (0, 4, 10)

    async def update_config(self, guild_id, column, value):
        allowed = {
            "enabled",
            "action_threshold",
            "action_window"
        }

        if column not in allowed:
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                INSERT OR IGNORE INTO antinuke_config (guild_id)
                VALUES (?)
            """, (guild_id,))

            await db.execute(
                f"UPDATE antinuke_config SET {column} = ? WHERE guild_id = ?",
                (value, guild_id)
            )

            await db.commit()

    async def is_protected(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute("""
                SELECT 1 FROM antinuke_protected
                WHERE guild_id = ? AND user_id = ?
            """, (guild_id, user_id)) as cursor:
                return await cursor.fetchone() is not None

    async def add_protected(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                INSERT OR IGNORE INTO antinuke_protected
                (guild_id, user_id)
                VALUES (?, ?)
            """, (guild_id, user_id))
            await db.commit()

    async def remove_protected(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                DELETE FROM antinuke_protected
                WHERE guild_id = ? AND user_id = ?
            """, (guild_id, user_id))
            await db.commit()

    async def get_log_channel(self, guild):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute("""
                SELECT security_log_channel
                FROM guild_config
                WHERE guild_id = ?
            """, (guild.id,)) as cursor:
                row = await cursor.fetchone()

        return guild.get_channel(row[0]) if row and row[0] else None

    async def log_action(self, guild, user, action, count):
        channel = await self.get_log_channel(guild)

        if not channel:
            return

        embed = discord.Embed(
            title="Penitent | Anti-Nuke Alert",
            description="Suspicious administrative activity detected.",
            color=discord.Color.red(),
            timestamp=discord.utils.utcnow()
        )

        embed.add_field(
            name="Executor",
            value=f"{user} (`{user.id}`)",
            inline=False
        )

        embed.add_field(name="Action", value=str(action))
        embed.add_field(name="Recent Actions", value=str(count))

        embed.set_footer(
            text="Review the audit log before taking action."
        )

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            pass

    async def inspect_audit_log(self, guild, action):
        try:
            async for entry in guild.audit_logs(
                limit=5,
                action=action
            ):
                age = (
                    discord.utils.utcnow() - entry.created_at
                ).total_seconds()

                if age <= 15 and entry.user:
                    return entry.user

        except (discord.Forbidden, discord.HTTPException):
            return None

        return None

    async def record_action(self, guild, action):
        enabled, threshold, window = await self.get_config(guild.id)

        if not enabled:
            return

        user = await self.inspect_audit_log(guild, action)

        if user is None:
            return

        if user.bot:
            return

        if await self.is_protected(guild.id, user.id):
            return

        key = (guild.id, user.id, action)
        now = time.monotonic()

        history = self.action_history[key]
        history.append(now)

        while history and now - history[0] > window:
            history.popleft()

        if len(history) >= threshold:
            await self.log_action(
                guild,
                user,
                action,
                len(history)
            )
            history.clear()

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.record_action(
            channel.guild,
            discord.AuditLogAction.channel_delete
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.record_action(
            channel.guild,
            discord.AuditLogAction.channel_create
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.record_action(
            role.guild,
            discord.AuditLogAction.role_delete
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self.record_action(
            role.guild,
            discord.AuditLogAction.role_create
        )

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        if before.permissions != after.permissions:
            await self.record_action(
                after.guild,
                discord.AuditLogAction.role_update
            )

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def antinuke(self, ctx, setting: str):
        setting = setting.lower()

        if setting not in ("on", "off"):
            return await ctx.send("Usage: `?antinuke on/off`")

        await self.update_config(
            ctx.guild.id,
            "enabled",
            1 if setting == "on" else 0
        )

        await ctx.send(f"Anti-Nuke **{setting.upper()}**.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def nukethreshold(self, ctx, amount: int):
        if not 2 <= amount <= 20:
            return await ctx.send("Choose a threshold between 2 and 20.")

        await self.update_config(
            ctx.guild.id,
            "action_threshold",
            amount
        )

        await ctx.send(f"Anti-Nuke threshold set to **{amount} actions**.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def nukewindow(self, ctx, seconds: int):
        if not 5 <= seconds <= 60:
            return await ctx.send("Choose a window between 5 and 60 seconds.")

        await self.update_config(
            ctx.guild.id,
            "action_window",
            seconds
        )

        await ctx.send(f"Anti-Nuke window set to **{seconds} seconds**.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def antinukeprotect(self, ctx, member: discord.Member):
        await self.add_protected(ctx.guild.id, member.id)
        await ctx.send(f"{member.mention} added to the protection list.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def antinukeunprotect(self, ctx, member: discord.Member):
        await self.remove_protected(ctx.guild.id, member.id)
        await ctx.send(f"{member.mention} removed from the protection list.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def nukestatus(self, ctx):
        enabled, threshold, window = await self.get_config(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent | Anti-Nuke",
            color=discord.Color.dark_grey()
        )

        embed.add_field(
            name="Monitoring",
            value="Enabled" if enabled else "Disabled"
        )
        embed.add_field(name="Action Threshold", value=str(threshold))
        embed.add_field(name="Detection Window", value=f"{window} seconds")

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(AntiNuke(bot))
