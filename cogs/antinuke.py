
import time
from collections import defaultdict, deque

import discord
import aiosqlite

from discord.ext import commands
from config import Config


class AntiNuke(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        # In-memory detection history.
        self.action_history = defaultdict(deque)

        # Prevent repeated alerts for the same threshold crossing.
        self.alert_cooldowns = {}

    # ==========================================
    # DATABASE CONFIGURATION
    # ==========================================

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT enabled, action_threshold, action_window
                FROM antinuke_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            )

            row = await cursor.fetchone()

        if not row:
            return {
                "enabled": 0,
                "action_threshold": 4,
                "action_window": 10
            }

        return {
            "enabled": row[0],
            "action_threshold": row[1],
            "action_window": row[2]
        }

    async def update_config(self, guild_id, setting, value):
        allowed = {
            "enabled",
            "action_threshold",
            "action_window"
        }

        if setting not in allowed:
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO antinuke_config
                (guild_id)
                VALUES (?)
                """,
                (guild_id,)
            )

            await db.execute(
                f"""
                UPDATE antinuke_config
                SET {setting} = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
            )

            await db.commit()

    # ==========================================
    # PROTECTED USERS
    # ==========================================

    async def is_protected(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT 1
                FROM antinuke_protected
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id)
            )

            return await cursor.fetchone() is not None

    async def add_protected(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO antinuke_protected
                (guild_id, user_id)
                VALUES (?, ?)
                """,
                (guild_id, user_id)
            )

            await db.commit()

    async def remove_protected(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                DELETE FROM antinuke_protected
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id)
            )

            await db.commit()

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
            color=discord.Color.dark_red(),
            timestamp=discord.utils.utcnow()
        )

        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ==========================================
    # AUDIT LOG INSPECTION
    # ==========================================

    async def inspect_audit_log(self, guild, action, target_id=None):
        try:
            async for entry in guild.audit_logs(
                limit=10,
                action=action
            ):
                age = (
                    discord.utils.utcnow() - entry.created_at
                ).total_seconds()

                if age > 15:
                    continue

                if target_id is not None:
                    entry_target = getattr(entry.target, "id", None)

                    if entry_target != target_id:
                        continue

                if entry.user:
                    return entry.user, entry

        except (
            discord.Forbidden,
            discord.HTTPException
        ):
            return None, None

        return None, None

    # ==========================================
    # ACTION DETECTION
    # ==========================================

    async def record_action(
        self,
        guild,
        action,
        target=None
    ):
        config = await self.get_config(guild.id)

        if not config["enabled"]:
            return

        executor, entry = await self.inspect_audit_log(
            guild,
            action,
            getattr(target, "id", None)
        )

        if executor is None or entry is None:
            await self.security_log(
                guild,
                "Unattributed Security Event",
                (
                    f"**Action:** {action.name}\n"
                    f"**Target:** "
                    f"{getattr(target, 'id', 'Unknown')}\n"
                    "Could not reliably identify the executor."
                )
            )
            return

        if executor.bot:
            return

        if executor.id == guild.owner_id:
            return

        if await self.is_protected(guild.id, executor.id):
            return

        now = time.monotonic()

        key = (
            guild.id,
            executor.id,
            action.name
        )

        history = self.action_history[key]

        history.append(now)

        window = config["action_window"]

        while history and now - history[0] > window:
            history.popleft()

        count = len(history)
        threshold = config["action_threshold"]

        if count < threshold:
            return

        cooldown_key = (guild.id, executor.id, action.name)

        last_alert = self.alert_cooldowns.get(
            cooldown_key,
            0
        )

        if now - last_alert < 30:
            return

        self.alert_cooldowns[cooldown_key] = now

        await self.security_log(
            guild,
            "Anti-Nuke Threshold Triggered",
            (
                f"**Executor:** {executor.mention}\n"
                f"**Action:** {action.name}\n"
                f"**Detected actions:** {count}\n"
                f"**Threshold:** {threshold}\n"
                f"**Time window:** {window} seconds\n\n"
                "Review the audit log and investigate."
            )
        )

    # ==========================================
    # EVENT LISTENERS
    # ==========================================

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.record_action(
            channel.guild,
            discord.AuditLogAction.channel_create,
            channel
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.record_action(
            channel.guild,
            discord.AuditLogAction.channel_delete,
            channel
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self.record_action(
            role.guild,
            discord.AuditLogAction.role_create,
            role
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.record_action(
            role.guild,
            discord.AuditLogAction.role_delete,
            role
        )

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        if before.permissions != after.permissions:
            await self.record_action(
                after.guild,
                discord.AuditLogAction.role_update,
                after
            )

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        await self.record_action(
            channel.guild,
            discord.AuditLogAction.webhook_create
        )

    # ==========================================
    # ADMIN COMMANDS
    # ==========================================

    @commands.group(
        name="antinuke",
        invoke_without_command=True
    )
    @commands.has_permissions(administrator=True)
    async def antinuke(self, ctx):
        config = await self.get_config(ctx.guild.id)

        status = (
            "Enabled" if config["enabled"] else "Disabled"
        )

        embed = discord.Embed(
            title="Penitent Anti-Nuke",
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Status",
            value=status,
            inline=True
        )

        embed.add_field(
            name="Threshold",
            value=config["action_threshold"],
            inline=True
        )

        embed.add_field(
            name="Window",
            value=f"{config['action_window']} seconds",
            inline=True
        )

        embed.set_footer(
            text="Use ?antinuke on or ?antinuke off"
        )

        await ctx.send(embed=embed)

    @antinuke.command(name="on")
    @commands.has_permissions(administrator=True)
    async def antinuke_on(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "enabled",
            1
        )

        await ctx.send("Anti-Nuke detection enabled.")

        await self.security_log(
            ctx.guild,
            "Anti-Nuke Enabled",
            f"Enabled by {ctx.author.mention}."
        )

    @antinuke.command(name="off")
    @commands.has_permissions(administrator=True)
    async def antinuke_off(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "enabled",
            0
        )

        await ctx.send("Anti-Nuke detection disabled.")

        await self.security_log(
            ctx.guild,
            "Anti-Nuke Disabled",
            f"Disabled by {ctx.author.mention}."
        )

    @commands.command(name="nukethreshold")
    @commands.has_permissions(administrator=True)
    async def nukethreshold(self, ctx, amount: int):
        if not 2 <= amount <= 20:
            return await ctx.send(
                "Threshold must be between 2 and 20."
            )

        await self.update_config(
            ctx.guild.id,
            "action_threshold",
            amount
        )

        await ctx.send(
            f"Anti-Nuke threshold set to **{amount}**."
        )

    @commands.command(name="nukewindow")
    @commands.has_permissions(administrator=True)
    async def nukewindow(self, ctx, seconds: int):
        if not 3 <= seconds <= 60:
            return await ctx.send(
                "Time window must be between 3 and 60 seconds."
            )

        await self.update_config(
            ctx.guild.id,
            "action_window",
            seconds
        )

        await ctx.send(
            f"Anti-Nuke time window set to **{seconds} seconds**."
        )

    @commands.command(name="antinukeprotect")
    @commands.has_permissions(administrator=True)
    async def antinukeprotect(
        self,
        ctx,
        member: discord.Member
    ):
        await self.add_protected(
            ctx.guild.id,
            member.id
        )

        await ctx.send(
            f"{member.mention} has been added to the protected list."
        )

    @commands.command(name="antinukeunprotect")
    @commands.has_permissions(administrator=True)
    async def antinukeunprotect(
        self,
        ctx,
        member: discord.Member
    ):
        await self.remove_protected(
            ctx.guild.id,
            member.id
        )

        await ctx.send(
            f"{member.mention} has been removed from the protected list."
        )

    @commands.command(name="nukestatus")
    @commands.has_permissions(administrator=True)
    async def nukestatus(self, ctx):
        config = await self.get_config(ctx.guild.id)

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT user_id
                FROM antinuke_protected
                WHERE guild_id = ?
                """,
                (ctx.guild.id,)
            )

            protected = await cursor.fetchall()

        protected_text = (
            "\n".join(f"<@{row[0]}>" for row in protected)
            if protected
            else "No protected users."
        )

        embed = discord.Embed(
            title="Anti-Nuke Status",
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Enabled",
            value="Yes" if config["enabled"] else "No",
            inline=True
        )

        embed.add_field(
            name="Threshold",
            value=config["action_threshold"],
            inline=True
        )

        embed.add_field(
            name="Window",
            value=f"{config['action_window']} seconds",
            inline=True
        )

        embed.add_field(
            name="Protected Users",
            value=protected_text[:1024],
            inline=False
        )

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(AntiNuke(bot))
