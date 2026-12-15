
import discord
import aiosqlite

from discord.ext import commands
from config import Config


class LoggingSystem(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_log_channel(self, guild):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute(
                "SELECT log_channel FROM guild_config WHERE guild_id = ?",
                (guild.id,)
            ) as cursor:
                row = await cursor.fetchone()

        if row and row[0]:
            return guild.get_channel(row[0])

        return None

    async def send_log(self, guild, title, description, color):
        channel = await self.get_log_channel(guild)

        if not channel:
            return

        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=discord.utils.utcnow()
        )

        embed.set_footer(text="Penitent Security & Moderation")

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            pass
        except discord.HTTPException:
            pass

    @commands.command()
    @commands.has_permissions(manage_guild=True)
    async def setlogs(self, ctx, channel: discord.TextChannel):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT INTO guild_config (guild_id, log_channel)
                VALUES (?, ?)
                ON CONFLICT(guild_id)
                DO UPDATE SET log_channel = excluded.log_channel
                """,
                (ctx.guild.id, channel.id)
            )
            await db.commit()

        await ctx.send(f"Log channel set to {channel.mention}.")

    @commands.command()
    @commands.has_permissions(manage_guild=True)
    async def unsetlogs(self, ctx):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                "UPDATE guild_config SET log_channel = NULL WHERE guild_id = ?",
                (ctx.guild.id,)
            )
            await db.commit()

        await ctx.send("Logging channel removed.")

    @commands.Cog.listener()
    async def on_message_delete(self, message):
        if not message.guild or message.author.bot:
            return

        content = message.content or "*No text content*"

        if len(content) > 900:
            content = content[:900] + "..."

        await self.send_log(
            message.guild,
            "Message Deleted",
            f"**Author:** {message.author.mention}\n"
            f"**Channel:** {message.channel.mention}\n"
            f"**Content:**\n{content}",
            discord.Color.red()
        )

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if not before.guild or before.author.bot:
            return

        if before.content == after.content:
            return

        old = before.content or "*Empty*"
        new = after.content or "*Empty*"

        await self.send_log(
            before.guild,
            "Message Edited",
            f"**Author:** {before.author.mention}\n"
            f"**Channel:** {before.channel.mention}\n"
            f"**Before:** {old[:700]}\n"
            f"**After:** {new[:700]}\n"
            f"[Jump to message]({after.jump_url})",
            discord.Color.orange()
        )

    @commands.Cog.listener()
    async def on_member_join(self, member):
        await self.send_log(
            member.guild,
            "Member Joined",
            f"{member.mention} joined the server.\n"
            f"**Account created:** "
            f"{discord.utils.format_dt(member.created_at, style='R')}",
            discord.Color.green()
        )

    @commands.Cog.listener()
    async def on_member_remove(self, member):
        await self.send_log(
            member.guild,
            "Member Left",
            f"**User:** {member} (`{member.id}`)",
            discord.Color.dark_grey()
        )

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self.send_log(
            guild,
            "Member Banned",
            f"**User:** {user} (`{user.id}`)",
            discord.Color.red()
        )

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        await self.send_log(
            guild,
            "Member Unbanned",
            f"**User:** {user} (`{user.id}`)",
            discord.Color.green()
        )

    @commands.Cog.listener()
    async def on_guild_role_create(self, role):
        await self.send_log(
            role.guild,
            "Role Created",
            f"**Role:** {role.mention}\n**ID:** `{role.id}`",
            discord.Color.green()
        )

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role):
        await self.send_log(
            role.guild,
            "Role Deleted",
            f"**Role:** {role.name}\n**ID:** `{role.id}`",
            discord.Color.red()
        )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        await self.send_log(
            channel.guild,
            "Channel Created",
            f"**Channel:** {channel.name}\n**ID:** `{channel.id}`",
            discord.Color.green()
        )

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.send_log(
            channel.guild,
            "Channel Deleted",
            f"**Channel:** {channel.name}\n**ID:** `{channel.id}`",
            discord.Color.red()
        )


async def setup(bot):
    await bot.add_cog(LoggingSystem(bot))
