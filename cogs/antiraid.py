
import time
import discord
import aiosqlite

from collections import defaultdict, deque
from discord.ext import commands
from config import Config


class AntiRaid(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.joins = defaultdict(deque)

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute("""
                SELECT enabled, join_threshold, join_window, lockdown_active
                FROM antiraid_config
                WHERE guild_id = ?
            """, (guild_id,)) as cursor:
                row = await cursor.fetchone()

        return row or (0, 8, 10, 0)

    async def update_config(self, guild_id, column, value):
        allowed = {
            "enabled",
            "join_threshold",
            "join_window",
            "lockdown_active"
        }

        if column not in allowed:
            return

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                INSERT OR IGNORE INTO antiraid_config (guild_id)
                VALUES (?)
            """, (guild_id,))

            await db.execute(
                f"UPDATE antiraid_config SET {column} = ? WHERE guild_id = ?",
                (value, guild_id)
            )

            await db.commit()

    async def activate_lockdown(self, guild, reason):
        _, _, _, already_locked = await self.get_config(guild.id)

        if already_locked:
            return

        await self.update_config(guild.id, "lockdown_active", 1)

        channel = guild.system_channel

        if channel:
            try:
                await channel.send(
                    "**Penitent Security Alert**\n"
                    "Raid detection triggered. Administrators should "
                    "review server activity."
                )
            except discord.Forbidden:
                pass

        # This version alerts administrators rather than changing
        # permissions across every channel automatically.
        print(f"[ANTIRAID] {guild.name}: {reason}")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.bot:
            return

        enabled, threshold, window, _ = await self.get_config(
            member.guild.id
        )

        if not enabled:
            return

        now = time.monotonic()
        history = self.joins[member.guild.id]
        history.append(now)

        while history and now - history[0] > window:
            history.popleft()

        if len(history) >= threshold:
            await self.activate_lockdown(
                member.guild,
                f"{len(history)} joins within {window} seconds"
            )

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def antiraid(self, ctx, setting: str):
        setting = setting.lower()

        if setting not in ("on", "off"):
            return await ctx.send("Usage: `?antiraid on/off`")

        await self.update_config(
            ctx.guild.id,
            "enabled",
            1 if setting == "on" else 0
        )

        await ctx.send(f"Anti-Raid **{setting.upper()}**.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def raidthreshold(self, ctx, amount: int):
        if not 3 <= amount <= 30:
            return await ctx.send("Choose a threshold between 3 and 30.")

        await self.update_config(
            ctx.guild.id,
            "join_threshold",
            amount
        )

        await ctx.send(f"Raid threshold set to **{amount} joins**.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def raidwindow(self, ctx, seconds: int):
        if not 5 <= seconds <= 60:
            return await ctx.send("Choose a window between 5 and 60 seconds.")

        await self.update_config(
            ctx.guild.id,
            "join_window",
            seconds
        )

        await ctx.send(f"Raid detection window set to **{seconds} seconds**.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def raidstatus(self, ctx):
        enabled, threshold, window, locked = await self.get_config(
            ctx.guild.id
        )

        embed = discord.Embed(
            title="Penitent | Anti-Raid",
            color=discord.Color.dark_grey()
        )

        embed.add_field(
            name="Monitoring",
            value="Enabled" if enabled else "Disabled"
        )

        embed.add_field(
            name="Join Threshold",
            value=str(threshold)
        )

        embed.add_field(
            name="Detection Window",
            value=f"{window} seconds"
        )

        embed.add_field(
            name="Lockdown Alert",
            value="Active" if locked else "Inactive"
        )

        await ctx.send(embed=embed)

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def raidreset(self, ctx):
        await self.update_config(
            ctx.guild.id,
            "lockdown_active",
            0
        )

        await ctx.send("Anti-Raid alert status reset.")


async def setup(bot):
    await bot.add_cog(AntiRaid(bot))
