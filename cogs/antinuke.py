
import time
from collections import defaultdict, deque

import aiosqlite
import discord
from discord.ext import commands

from config import Config


class AntiNuke(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.action_history = defaultdict(deque)
        self.alert_cooldowns = {}

    # --------------------------------------------------
    # DATABASE
    # --------------------------------------------------

    async def get_connection(self):
        return await aiosqlite.connect(Config.DATABASE_PATH)

    async def get_config(self, guild_id):
        async with await self.get_connection() as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS antinuke_config (
                    guild_id INTEGER PRIMARY KEY,
                    enabled INTEGER DEFAULT 0,
                    action_threshold INTEGER DEFAULT 3,
                    action_window INTEGER DEFAULT 10
                )
            """)

            await db.execute("""
                INSERT OR IGNORE INTO antinuke_config
                (guild_id, enabled, action_threshold, action_window)
                VALUES (?, 0, 3, 10)
            """, (guild_id,))

            cursor = await db.execute("""
                SELECT enabled, action_threshold, action_window
                FROM antinuke_config
                WHERE guild_id = ?
            """, (guild_id,))

            row = await cursor.fetchone()

        return row or (0, 3, 10)

    async def set_config(self, guild_id, key, value):
        allowed = {
            "enabled",
            "action_threshold",
            "action_window"
        }

        if key not in allowed:
            raise ValueError("Invalid Anti-Nuke setting.")

        async with await self.get_connection() as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS antinuke_config (
                    guild_id INTEGER PRIMARY KEY,
                    enabled INTEGER DEFAULT 0,
                    action_threshold INTEGER DEFAULT 3,
                    action_window INTEGER DEFAULT 10
                )
            """)

            await db.execute("""
                INSERT OR IGNORE INTO antinuke_config (guild_id)
                VALUES (?)
            """, (guild_id,))

            await db.execute(
                f"UPDATE antinuke_config SET {key} = ? WHERE guild_id = ?",
                (value, guild_id)
            )

            await db.commit()

    async def is_protected(self, guild_id, user_id):
        async with await self.get_connection() as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS antinuke_protected (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)

            cursor = await db.execute("""
                SELECT 1 FROM antinuke_protected
                WHERE guild_id = ? AND user_id = ?
            """, (guild_id, user_id))

            return await cursor.fetchone() is not None

    async def protect_user(self, guild_id, user_id):
        async with await self.get_connection() as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS antinuke_protected (
                    guild_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    PRIMARY KEY (guild_id, user_id)
                )
            """)

            await db.execute("""
                INSERT OR IGNORE INTO antinuke_protected
                (guild_id, user_id)
                VALUES (?, ?)
            """, (guild_id, user_id))

            await db.commit()

    async def unprotect_user(self, guild_id, user_id):
        async with await self.get_connection() as db:
            cursor = await db.execute("""
                DELETE FROM antinuke_protected
                WHERE guild_id = ? AND user_id = ?
            """, (guild_id, user_id))

            await db.commit()
            return cursor.rowcount > 0

    # --------------------------------------------------
    # SECURITY LOGGING
    # --------------------------------------------------

    async def send_security_log(self, guild, title, description):
        security_logs = self.bot.get_cog("SecurityLogs")

        if security_logs:
            try:
                await security_logs.send_security_log(
                    guild,
                    title,
                    description,
                    color=discord.Color.orange()
                )
                return
            except Exception as error:
                print(f"[AntiNuke] Security cog error: {error}")

        try:
            async with await self.get_connection() as db:
                cursor = await db.execute("""
                    SELECT security_log_channel
                    FROM guild_config
                    WHERE guild_id = ?
                """, (guild.id,))

                row = await cursor.fetchone()

            if not row or not row[0]:
                return

            channel = guild.get_channel(row[0])

            if channel:
                embed = discord.Embed(
                    title=title,
                    description=description,
                    color=discord.Color.orange(),
                    timestamp=discord.utils.utcnow()
                )
                embed.set_footer(text="Penitent Anti-Nuke")
                await channel.send(embed=embed)

        except Exception as error:
            print(f"[AntiNuke] Security log error: {error}")

    # --------------------------------------------------
    # AUDIT LOG DETECTION
    # --------------------------------------------------

    async def find_audit_entry(self, guild, action, target_id):
        if not guild.me.guild_permissions.view_audit_log:
            return None

        try:
            async for entry in guild.audit_logs(
                limit=10,
                action=action
            ):
                if entry.target is None:
                    continue

                if getattr(entry.target, "id", None) != target_id:
                    continue

                age = (
                    discord.utils.utcnow() - entry.created_at
                ).total_seconds()

                if 0 <= age <= 20:
                    return entry

        except discord.Forbidden:
            print(
                f"[AntiNuke] Missing View Audit Log permission "
                f"in {guild.name}"
            )
        except discord.HTTPException as error:
            print(f"[AntiNuke] Audit log request failed: {error}")

        return None

    async def process_action(self, guild, action, target, action_name):
        if target is None:
            return

        enabled, threshold, window = await self.get_config(guild.id)

        if not enabled:
            return

        entry = await self.find_audit_entry(
            guild,
            action,
            target.id
        )

        if not entry or not entry.user:
            return

        executor = entry.user

        if executor.bot or executor.id == guild.owner_id:
            return

        if await self.is_protected(guild.id, executor.id):
            return

        now = time.monotonic()
        key = (guild.id, executor.id)
        history = self.action_history[key]

        while history and now - history[0] > window:
            history.popleft()

        history.append(now)

        if len(history) < threshold:
            return

        last_alert = self.alert_cooldowns.get(key, 0)

        if now - last_alert < window:
            return

        self.alert_cooldowns[key] = now

        await self.send_security_log(
            guild,
            "Potential Anti-Nuke Activity",
            (
                f"**Executor:** {executor.mention} (`{executor.id}`)\n"
                f"**Action:** {action_name}\n"
                f"**Recent actions:** {len(history)}\n"
                f"**Threshold:** {threshold} actions "
                f"within {window} seconds\n\n"
                "Review the server audit log to verify this activity."
            )
        )

        history.clear()

    # --------------------------------------------------
    # EVENT LISTENERS
    # --------------------------------------------------

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.process_action(
            channel.guild,
            discord.AuditLogAction.channel_create,
            channel,
            "Channel Created"
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.process_action(
            channel.guild,
            discord.AuditLogAction.channel_delete,
            channel,
            "Channel Deleted"
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self.process_action(
            role.guild,
            discord.AuditLogAction.role_create,
            role,
            "Role Created"
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.process_action(
            role.guild,
            discord.AuditLogAction.role_delete,
            role,
            "Role Deleted"
        )

    @commands.Cog.listener()
    async def on_guild_role_update(self, before, after):
        await self.process_action(
            after.guild,
            discord.AuditLogAction.role_update,
            after,
            "Role Updated"
        )

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self.process_action(
            guild,
            discord.AuditLogAction.ban,
            user,
            "Member Banned"
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        # A member leaving is not necessarily a kick.
        # Only a matching kick audit entry is counted.
        await self.process_action(
            member.guild,
            discord.AuditLogAction.kick,
            member,
            "Member Kicked"
        )

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel):
        # Discord does not identify the exact webhook action
        # or executor in this gateway event.
        return

    # --------------------------------------------------
    # COMMANDS
    # --------------------------------------------------

    @commands.group(
        name="antinuke",
        invoke_without_command=True
    )
    @commands.has_guild_permissions(manage_guild=True)
    async def antinuke(self, ctx):
        enabled, threshold, window = await self.get_config(
            ctx.guild.id
        )

        embed = discord.Embed(
            title="Penitent Anti-Nuke",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Status",
            value="Enabled" if enabled else "Disabled"
        )
        embed.add_field(
            name="Threshold",
            value=str(threshold)
        )
        embed.add_field(
            name="Detection Window",
            value=f"{window} seconds"
        )

        embed.add_field(
            name="Monitoring",
            value=(
                "Channels, roles, bans and kicks"
            ),
            inline=False
        )

        embed.set_footer(text="Penitent Security System")
        await ctx.send(embed=embed)

    @antinuke.command(name="on")
    @commands.has_guild_permissions(manage_guild=True)
    async def antinuke_on(self, ctx):
        await self.set_config(ctx.guild.id, "enabled", 1)
        await ctx.send("Anti-Nuke monitoring enabled.")

    @antinuke.command(name="off")
    @commands.has_guild_permissions(manage_guild=True)
    async def antinuke_off(self, ctx):
        await self.set_config(ctx.guild.id, "enabled", 0)
        await ctx.send("Anti-Nuke monitoring disabled.")

    @commands.command(name="nukethreshold")
    @commands.has_guild_permissions(manage_guild=True)
    async def nuke_threshold(self, ctx, amount: int):
        if not 2 <= amount <= 20:
            return await ctx.send(
                "Threshold must be between 2 and 20."
            )

        await self.set_config(
            ctx.guild.id,
            "action_threshold",
            amount
        )

        await ctx.send(
            f"Anti-Nuke threshold set to **{amount} actions**."
        )

    @commands.command(name="nukewindow")
    @commands.has_guild_permissions(manage_guild=True)
    async def nuke_window(self, ctx, seconds: int):
        if not 5 <= seconds <= 120:
            return await ctx.send(
                "Detection window must be between 5 and 120 seconds."
            )

        await self.set_config(
            ctx.guild.id,
            "action_window",
            seconds
        )

        await ctx.send(
            f"Anti-Nuke detection window set to **{seconds} seconds**."
        )

    @commands.command(name="antinukeprotect")
    @commands.has_guild_permissions(manage_guild=True)
    async def antinuke_protect(self, ctx, member: discord.Member):
        if member.id == ctx.guild.owner_id:
            return await ctx.send(
                "The server owner is already excluded."
            )

        await self.protect_user(ctx.guild.id, member.id)

        await ctx.send(
            f"{member.mention} added to the protection list."
        )

    @commands.command(name="antinukeunprotect")
    @commands.has_guild_permissions(manage_guild=True)
    async def antinuke_unprotect(self, ctx, member: discord.Member):
        removed = await self.unprotect_user(
            ctx.guild.id,
            member.id
        )

        if removed:
            await ctx.send(
                f"{member.mention} removed from the protection list."
            )
        else:
            await ctx.send(
                "That member was not on the protection list."
            )

    @commands.command(name="nukestatus")
    @commands.has_guild_permissions(manage_guild=True)
    async def nuke_status(self, ctx):
        enabled, threshold, window = await self.get_config(
            ctx.guild.id
        )

        async with await self.get_connection() as db:
            cursor = await db.execute("""
                SELECT COUNT(*)
                FROM antinuke_protected
                WHERE guild_id = ?
            """, (ctx.guild.id,))

            row = await cursor.fetchone()

        embed = discord.Embed(
            title="Anti-Nuke Status",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Monitoring",
            value="Enabled" if enabled else "Disabled"
        )
        embed.add_field(
            name="Threshold",
            value=str(threshold)
        )
        embed.add_field(
            name="Window",
            value=f"{window}s"
        )
        embed.add_field(
            name="Protected Users",
            value=str(row[0] if row else 0)
        )

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(AntiNuke(bot))
