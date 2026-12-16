
import time
import aiosqlite
import discord

from collections import defaultdict, deque
from discord.ext import commands

from config import Config


class AntiRaid(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.join_history = defaultdict(deque)
        self.alert_cooldowns = {}
        self.alert_cooldown = 60

    async def get_connection(self):
        return await aiosqlite.connect(Config.DATABASE_PATH)

    async def get_config(self, guild_id):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT enabled, join_threshold, join_window,
                       lockdown_active
                FROM antiraid_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            ) as cursor:
                row = await cursor.fetchone()

            if row:
                return {
                    "enabled": bool(row[0]),
                    "join_threshold": row[1],
                    "join_window": row[2],
                    "lockdown_active": bool(row[3])
                }

            await db.execute(
                "INSERT INTO antiraid_config (guild_id) VALUES (?)",
                (guild_id,)
            )
            await db.commit()

        return {
            "enabled": False,
            "join_threshold": 10,
            "join_window": 10,
            "lockdown_active": False
        }

    async def update_config(self, guild_id, column, value):
        allowed = {
            "enabled",
            "join_threshold",
            "join_window",
            "lockdown_active"
        }

        if column not in allowed:
            raise ValueError("Invalid Anti-Raid setting.")

        await self.get_config(guild_id)

        async with await self.get_connection() as db:
            await db.execute(
                f"""
                UPDATE antiraid_config
                SET {column} = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
            )
            await db.commit()

    async def send_security_log(self, guild, title, description):
        logger = self.bot.get_cog("SecurityLogs")

        if logger:
            try:
                await logger.send_security_log(
                    guild,
                    title,
                    description
                )
                return
            except discord.HTTPException:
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

            if channel:
                embed = discord.Embed(
                    title=title,
                    description=description,
                    color=discord.Color.red(),
                    timestamp=discord.utils.utcnow()
                )
                await channel.send(embed=embed)

        except (aiosqlite.Error, discord.HTTPException):
            pass

    async def alert_raid(self, guild, count, threshold, window):
        now = time.monotonic()
        last = self.alert_cooldowns.get(guild.id, 0)

        if now - last < self.alert_cooldown:
            return

        self.alert_cooldowns[guild.id] = now

        await self.send_security_log(
            guild,
            "🚨 Possible Raid Detected",
            (
                f"**Server:** {guild.name}\n"
                f"**Recent joins:** {count}\n"
                f"**Threshold:** {threshold}\n"
                f"**Time window:** {window} seconds\n\n"
                "Review recent joins and enable lockdown if necessary."
            )
        )

    @commands.Cog.listener()
    async def on_member_join(self, member):
        guild = member.guild
        config = await self.get_config(guild.id)

        if not config["enabled"]:
            return

        now = time.monotonic()
        history = self.join_history[guild.id]

        while history and now - history[0] > config["join_window"]:
            history.popleft()

        history.append(now)

        if len(history) >= config["join_threshold"]:
            await self.alert_raid(
                guild,
                len(history),
                config["join_threshold"],
                config["join_window"]
            )

    @commands.group(name="antiraid", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def antiraid(self, ctx):
        config = await self.get_config(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent Anti-Raid",
            color=discord.Color.red()
        )

        embed.add_field(
            name="Status",
            value="Enabled" if config["enabled"] else "Disabled"
        )

        embed.add_field(
            name="Join Threshold",
            value=str(config["join_threshold"])
        )

        embed.add_field(
            name="Join Window",
            value=f"{config['join_window']} seconds"
        )

        embed.add_field(
            name="Lockdown",
            value="Active" if config["lockdown_active"] else "Inactive"
        )

        await ctx.send(embed=embed)

    @antiraid.command(name="on")
    @commands.has_permissions(manage_guild=True)
    async def antiraid_on(self, ctx):
        await self.update_config(ctx.guild.id, "enabled", 1)
        await ctx.send("✅ Anti-Raid enabled.")

    @antiraid.command(name="off")
    @commands.has_permissions(manage_guild=True)
    async def antiraid_off(self, ctx):
        await self.update_config(ctx.guild.id, "enabled", 0)
        await ctx.send("❌ Anti-Raid disabled.")

    @commands.command(name="raidthreshold")
    @commands.has_permissions(manage_guild=True)
    async def raid_threshold(self, ctx, amount: int):
        if not 2 <= amount <= 100:
            return await ctx.send(
                "Threshold must be between 2 and 100."
            )

        await self.update_config(
            ctx.guild.id,
            "join_threshold",
            amount
        )

        await ctx.send(
            f"✅ Raid threshold set to **{amount} joins**."
        )

    @commands.command(name="raidwindow")
    @commands.has_permissions(manage_guild=True)
    async def raid_window(self, ctx, seconds: int):
        if not 2 <= seconds <= 120:
            return await ctx.send(
                "Window must be between 2 and 120 seconds."
            )

        await self.update_config(
            ctx.guild.id,
            "join_window",
            seconds
        )

        await ctx.send(
            f"✅ Raid detection window set to **{seconds} seconds**."
        )

    @commands.command(name="raidstatus")
    @commands.has_permissions(manage_guild=True)
    async def raid_status(self, ctx):
        config = await self.get_config(ctx.guild.id)
        history = self.join_history[ctx.guild.id]

        embed = discord.Embed(
            title="Raid Monitor",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Recent Joins",
            value=str(len(history))
        )

        embed.add_field(
            name="Threshold",
            value=str(config["join_threshold"])
        )

        embed.add_field(
            name="Detection Window",
            value=f"{config['join_window']} seconds"
        )

        await ctx.send(embed=embed)

    @commands.command(name="raidreset")
    @commands.has_permissions(manage_guild=True)
    async def raid_reset(self, ctx):
        self.join_history[ctx.guild.id].clear()
        self.alert_cooldowns.pop(ctx.guild.id, None)

        await ctx.send("✅ Raid monitoring history cleared.")

    @commands.command(name="raidlockdown")
    @commands.has_permissions(manage_guild=True)
    async def raid_lockdown(self, ctx):
        config = await self.get_config(ctx.guild.id)

        if config["lockdown_active"]:
            return await ctx.send("Lockdown is already active.")

        await self.update_config(
            ctx.guild.id,
            "lockdown_active",
            1
        )

        await self.send_security_log(
            ctx.guild,
            "🔒 Manual Raid Lockdown",
            f"Lockdown activated by {ctx.author.mention}."
        )

        await ctx.send(
            "🔒 Lockdown marked active. Configure your server's "
            "channel permissions or use your established lockdown "
            "procedure to restrict new activity."
        )

    @commands.command(name="raidunlock")
    @commands.has_permissions(manage_guild=True)
    async def raid_unlock(self, ctx):
        config = await self.get_config(ctx.guild.id)

        if not config["lockdown_active"]:
            return await ctx.send("Lockdown is not active.")

        await self.update_config(
            ctx.guild.id,
            "lockdown_active",
            0
        )

        await self.send_security_log(
            ctx.guild,
            "🔓 Raid Lockdown Deactivated",
            f"Lockdown deactivated by {ctx.author.mention}."
        )

        await ctx.send(
            "🔓 Lockdown status cleared. Check your channel permissions "
            "and restore normal access if necessary."
        )


async def setup(bot):
    await bot.add_cog(AntiRaid(bot))
