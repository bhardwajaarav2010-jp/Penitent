
import re
import discord
from discord.ext import commands

import aiosqlite
from config import Config


class AntiInvite(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        self.invite_pattern = re.compile(
            r"(?:https?://)?(?:www\.)?(?:discord\.gg/|discord(?:app)?\.com/invite/)[\w-]+",
            re.IGNORECASE
        )

    async def get_settings(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute(
                "SELECT enabled, anti_links FROM automod_config WHERE guild_id = ?",
                (guild_id,)
            ) as cursor:
                return await cursor.fetchone()

    async def log_violation(self, message):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute(
                "SELECT log_channel FROM guild_config WHERE guild_id = ?",
                (message.guild.id,)
            ) as cursor:
                row = await cursor.fetchone()

        if not row or not row[0]:
            return

        channel = message.guild.get_channel(row[0])

        if channel:
            embed = discord.Embed(
                title="Penitent | Invite Blocked",
                description="An unauthorized Discord invite was detected.",
                color=discord.Color.red()
            )

            embed.add_field(
                name="User",
                value=f"{message.author.mention} (`{message.author.id}`)",
                inline=False
            )

            embed.add_field(
                name="Channel",
                value=message.channel.mention,
                inline=True
            )

            try:
                await channel.send(embed=embed)
            except discord.Forbidden:
                pass

    @commands.Cog.listener()
    async def on_message(self, message):
        if not message.guild or message.author.bot:
            return

        if not isinstance(message.author, discord.Member):
            return

        if message.author.guild_permissions.manage_messages:
            return

        settings = await self.get_settings(message.guild.id)

        if not settings:
            return

        enabled, anti_links = settings

        if not enabled or not anti_links:
            return

        if not self.invite_pattern.search(message.content):
            return

        try:
            await message.delete()
        except discord.NotFound:
            return
        except discord.Forbidden:
            return

        await self.log_violation(message)

        try:
            await message.channel.send(
                f"{message.author.mention}, Discord invites are not allowed here.",
                delete_after=5
            )
        except discord.Forbidden:
            pass


async def setup(bot):
    await bot.add_cog(AntiInvite(bot))
