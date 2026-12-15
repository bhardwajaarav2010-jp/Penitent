
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands


class AntiNuke(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        self.action_history = defaultdict(deque)

        self.threshold = 4
        self.window = 10

        self.protected_users = set()

        self.monitored_actions = {
            discord.AuditLogAction.channel_delete,
            discord.AuditLogAction.channel_create,
            discord.AuditLogAction.role_delete,
            discord.AuditLogAction.role_create,
            discord.AuditLogAction.role_update,
            discord.AuditLogAction.webhook_create,
            discord.AuditLogAction.webhook_delete,
        }

    def is_protected(self, user):
        return (
            user.id in self.protected_users
            or user.guild_permissions.administrator
        )

    async def get_log_channel(self, guild):
        # Uses the existing guild_config table.
        import aiosqlite
        from config import Config

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute(
                "SELECT log_channel FROM guild_config WHERE guild_id = ?",
                (guild.id,)
            ) as cursor:
                row = await cursor.fetchone()

        if row and row[0]:
            return guild.get_channel(row[0])

        return None

    async def log_action(self, guild, user, action, count):
        channel = await self.get_log_channel(guild)

        if not channel:
            return

        embed = discord.Embed(
            title="Penitent | Anti-Nuke Alert",
            description="Suspicious administrative activity detected.",
            color=discord.Color.red()
        )

        embed.add_field(
            name="Executor",
            value=f"{user.mention} (`{user.id}`)",
            inline=False
        )

        embed.add_field(
            name="Action",
            value=str(action),
            inline=True
        )

        embed.add_field(
            name="Recent actions",
            value=str(count),
            inline=True
        )

        embed.set_footer(
            text="Detection only. Review the audit log before taking action."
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
                if entry.user is None:
                    continue

                # Audit entries can arrive slightly after the event.
                if (discord.utils.utcnow() - entry.created_at).total_seconds() > 15:
                    continue

                return entry.user

        except discord.Forbidden:
            return None
        except discord.HTTPException:
            return None

        return None

    async def record_action(self, guild, action):

    if guild.id not in getattr(self.bot, "antinuke_enabled", set()):
        return

    user = await self.inspect_audit_log(guild, action)

        if user is None or self.is_protected(user):
            return

        key = (guild.id, user.id, action)
        now = time.monotonic()

        history = self.action_history[key]
        history.append(now)

        while history and now - history[0] > self.window:
            history.popleft()

        if len(history) >= self.threshold:
            await self.log_action(
                guild,
                user,
                action,
                len(history)
            )

            # Clear the counter to avoid repeated alert spam.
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

        # This first version toggles monitoring for this running session.
        if setting == "on":
            self.bot.antinuke_enabled = getattr(
                self.bot, "antinuke_enabled", set()
            )
            self.bot.antinuke_enabled.add(ctx.guild.id)
            await ctx.send("Anti-Nuke monitoring enabled.")
        else:
            enabled = getattr(self.bot, "antinuke_enabled", set())
            enabled.discard(ctx.guild.id)
            self.bot.antinuke_enabled = enabled
            await ctx.send("Anti-Nuke monitoring disabled.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def antinukeprotect(self, ctx, member: discord.Member):
        self.protected_users.add(member.id)
        await ctx.send(f"{member.mention} added to the protection list.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def antinukeunprotect(self, ctx, member: discord.Member):
        self.protected_users.discard(member.id)
        await ctx.send(f"{member.mention} removed from the protection list.")


async def setup(bot):
    await bot.add_cog(AntiNuke(bot))
