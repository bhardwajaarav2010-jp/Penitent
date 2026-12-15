
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands


class AntiRaid(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.joins = defaultdict(deque)
        self.locked_guilds = set()

        self.join_threshold = 8
        self.join_window = 10

    async def lockdown(self, guild, reason="Automatic raid detection"):
        if guild.id in self.locked_guilds:
            return

        self.locked_guilds.add(guild.id)

        for channel in guild.text_channels:
            try:
                await channel.set_permissions(
                    guild.default_role,
                    send_messages=False,
                    reason=reason
                )
            except discord.Forbidden:
                continue
            except discord.HTTPException:
                continue

        channel = guild.system_channel

        if channel:
            try:
                await channel.send(
                    "**Penitent Security Alert**\n"
                    "Server lockdown activated.\n"
                    f"Reason: {reason}"
                )
            except discord.Forbidden:
                pass

    async def unlockdown(self, guild):
        if guild.id not in self.locked_guilds:
            return False

        self.locked_guilds.discard(guild.id)

        # Restore the default-role send permission override.
        # This does not overwrite other channel permissions.
        for channel in guild.text_channels:
            try:
                overwrite = channel.overwrites_for(guild.default_role)
                overwrite.send_messages = None

                await channel.set_permissions(
                    guild.default_role,
                    overwrite=overwrite,
                    reason="Penitent lockdown removed"
                )
            except (discord.Forbidden, discord.HTTPException):
                continue

        return True

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.bot:
            return

        now = time.monotonic()
        history = self.joins[member.guild.id]

        history.append(now)

        while history and now - history[0] > self.join_window:
            history.popleft()

        if len(history) >= self.join_threshold:
            await self.lockdown(
                member.guild,
                reason=(
                    f"Raid detected: {len(history)} members joined "
                    f"within {self.join_window} seconds"
                )
            )

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def lockdown(self, ctx):
        await self.lockdown_guild(ctx.guild, "Manual administrator lockdown")
        await ctx.send("Server lockdown activated.")

    async def lockdown_guild(self, guild, reason):
        await self.lockdown(guild, reason)

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def unlockdown(self, ctx):
        result = await self.unlockdown(ctx.guild)

        if result:
            await ctx.send("Lockdown removed.")
        else:
            await ctx.send("This server is not currently locked down.")

    @commands.command()
    @commands.has_permissions(administrator=True)
    async def raidthreshold(self, ctx, amount: int):
        if not 3 <= amount <= 30:
            return await ctx.send(
                "Choose a threshold between 3 and 30 members."
            )

        self.join_threshold = amount
        await ctx.send(
            f"Raid threshold set to **{amount} joins** "
            f"within {self.join_window} seconds."
        )


async def setup(bot):
    await bot.add_cog(AntiRaid(bot))
