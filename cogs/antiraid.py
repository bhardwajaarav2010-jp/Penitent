
import time
from collections import defaultdict, deque

import discord
import aiosqlite

from discord.ext import commands
from config import Config


class AntiRaid(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.join_history = defaultdict(deque)
        self.alert_cooldowns = {}

    # ==========================================
    # DATABASE
    # ==========================================

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT enabled, join_threshold, join_window,
                       lockdown_active
                FROM antiraid_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            )

            row = await cursor.fetchone()

        if not row:
            return {
                "enabled": 0,
                "join_threshold": 8,
                "join_window": 10,
                "lockdown_active": 0
            }

        return {
            "enabled": row[0],
            "join_threshold": row[1],
            "join_window": row[2],
            "lockdown_active": row[3]
        }

    async def update_config(self, guild_id, setting, value):
        allowed = {
            "enabled",
            "join_threshold",
            "join_window",
            "lockdown_active"
        }

        if setting not in allowed:
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO antiraid_config
                (guild_id)
                VALUES (?)
                """,
                (guild_id,)
            )

            await db.execute(
                f"""
                UPDATE antiraid_config
                SET {setting} = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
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
    # JOIN DETECTION
    # ==========================================

    @commands.Cog.listener()
    async def on_member_join(self, member):
        guild = member.guild

        config = await self.get_config(guild.id)

        if not config["enabled"]:
            return

        now = time.monotonic()
        history = self.join_history[guild.id]

        history.append(now)

        window = config["join_window"]

        while history and now - history[0] > window:
            history.popleft()

        join_count = len(history)
        threshold = config["join_threshold"]

        if join_count < threshold:
            return

        last_alert = self.alert_cooldowns.get(guild.id, 0)

        if now - last_alert < 60:
            return

        self.alert_cooldowns[guild.id] = now

        await self.security_log(
            guild,
            "Anti-Raid Alert",
            (
                f"**New member:** {member.mention}\n"
                f"**Recent joins:** {join_count}\n"
                f"**Threshold:** {threshold}\n"
                f"**Window:** {window} seconds\n\n"
                "Unusual join activity detected. "
                "Staff should review the server."
            )
        )

    # ==========================================
    # COMMANDS
    # ==========================================

    @commands.group(
        name="antiraid",
        invoke_without_command=True
    )
    @commands.has_permissions(administrator=True)
    async def antiraid(self, ctx):
        config = await self.get_config(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent Anti-Raid",
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Status",
            value="Enabled" if config["enabled"] else "Disabled",
            inline=True
        )

        embed.add_field(
            name="Join Threshold",
            value=config["join_threshold"],
            inline=True
        )

        embed.add_field(
            name="Time Window",
            value=f"{config['join_window']} seconds",
            inline=True
        )

        embed.add_field(
            name="Lockdown Status",
            value=(
                "Active" if config["lockdown_active"]
                else "Inactive"
            ),
            inline=True
        )

        await ctx.send(embed=embed)

    @antiraid.command(name="on")
    @commands.has_permissions(administrator=True)
    async def antiraid_on(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "enabled",
            1
        )

        await ctx.send("Anti-Raid detection enabled.")

        await self.security_log(
            ctx.guild,
            "Anti-Raid Enabled",
            f"Enabled by {ctx.author.mention}."
        )

    @antiraid.command(name="off")
    @commands.has_permissions(administrator=True)
    async def antiraid_off(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "enabled",
            0
        )

        await ctx.send("Anti-Raid detection disabled.")

        await self.security_log(
            ctx.guild,
            "Anti-Raid Disabled",
            f"Disabled by {ctx.author.mention}."
        )

    @commands.command(name="raidthreshold")
    @commands.has_permissions(administrator=True)
    async def raidthreshold(self, ctx, amount: int):
        if not 3 <= amount <= 100:
            return await ctx.send(
                "Threshold must be between 3 and 100."
            )

        await self.update_config(
            ctx.guild.id,
            "join_threshold",
            amount
        )

        await ctx.send(
            f"Join threshold set to **{amount} members**."
        )

    @commands.command(name="raidwindow")
    @commands.has_permissions(administrator=True)
    async def raidwindow(self, ctx, seconds: int):
        if not 5 <= seconds <= 120:
            return await ctx.send(
                "Time window must be between 5 and 120 seconds."
            )

        await self.update_config(
            ctx.guild.id,
            "join_window",
            seconds
        )

        await ctx.send(
            f"Join detection window set to **{seconds} seconds**."
        )

    @commands.command(name="raidstatus")
    @commands.has_permissions(administrator=True)
    async def raidstatus(self, ctx):
        config = await self.get_config(ctx.guild.id)

        history = self.join_history[ctx.guild.id]

        embed = discord.Embed(
            title="Anti-Raid Status",
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Enabled",
            value="Yes" if config["enabled"] else "No",
            inline=True
        )

        embed.add_field(
            name="Recent Joins",
            value=len(history),
            inline=True
        )

        embed.add_field(
            name="Threshold",
            value=config["join_threshold"],
            inline=True
        )

        embed.add_field(
            name="Window",
            value=f"{config['join_window']} seconds",
            inline=True
        )

        await ctx.send(embed=embed)

    @commands.command(name="raidreset")
    @commands.has_permissions(administrator=True)
    async def raidreset(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "lockdown_active",
            0
        )

        self.join_history[ctx.guild.id].clear()

        await ctx.send(
            "Anti-Raid detection history cleared."
        )

        await self.security_log(
            ctx.guild,
            "Anti-Raid Reset",
            f"Reset by {ctx.author.mention}."
        )


async def setup(bot):
    await bot.add_cog(AntiRaid(bot))
