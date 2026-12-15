
import discord
import aiosqlite

from discord.ext import commands
from config import Config


class CaseManager(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def fetch_cases(self, guild_id, user_id, limit=10):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT id, action, reason, moderator_id, duration, created_at
                FROM moderation_cases
                WHERE guild_id = ? AND user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (guild_id, user_id, limit)
            )
            return await cursor.fetchall()

    async def fetch_case(self, guild_id, case_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT id, user_id, moderator_id, action,
                       reason, duration, created_at
                FROM moderation_cases
                WHERE guild_id = ? AND id = ?
                """,
                (guild_id, case_id)
            )
            return await cursor.fetchone()

    @commands.command(name="cases")
    @commands.has_permissions(moderate_members=True)
    async def cases(self, ctx, member: discord.Member):
        records = await self.fetch_cases(ctx.guild.id, member.id)

        if not records:
            return await ctx.send(
                f"No moderation cases found for **{member}**."
            )

        embed = discord.Embed(
            title=f"Moderation History: {member}",
            color=discord.Color.dark_red()
        )

        embed.set_thumbnail(url=member.display_avatar.url)

        for case_id, action, reason, moderator_id, duration, created_at in records:
            moderator = (
                f"<@{moderator_id}>"
                if moderator_id else "Unknown"
            )

            description = (
                f"**Action:** {action}\n"
                f"**Moderator:** {moderator}\n"
                f"**Reason:** {reason or 'No reason provided'}\n"
                f"**Date:** {created_at}"
            )

            if duration:
                description += f"\n**Duration:** {duration} seconds"

            embed.add_field(
                name=f"Case #{case_id}",
                value=description,
                inline=False
            )

        embed.set_footer(text="Penitent Case Management")
        await ctx.send(embed=embed)

    @commands.command(name="caseinfo")
    @commands.has_permissions(moderate_members=True)
    async def caseinfo(self, ctx, case_id: int):
        record = await self.fetch_case(ctx.guild.id, case_id)

        if not record:
            return await ctx.send(
                f"Case **#{case_id}** was not found in this server."
            )

        case_id, user_id, moderator_id, action, reason, duration, created_at = record

        moderator = (
            f"<@{moderator_id}>"
            if moderator_id else "Unknown"
        )

        embed = discord.Embed(
            title=f"Case #{case_id}",
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Target",
            value=f"<@{user_id}> (`{user_id}`)",
            inline=False
        )

        embed.add_field(
            name="Action",
            value=action,
            inline=True
        )

        embed.add_field(
            name="Moderator",
            value=moderator,
            inline=True
        )

        embed.add_field(
            name="Reason",
            value=reason or "No reason provided",
            inline=False
        )

        if duration:
            embed.add_field(
                name="Duration",
                value=f"{duration} seconds",
                inline=True
            )

        embed.add_field(
            name="Created",
            value=str(created_at),
            inline=False
        )

        embed.set_footer(text="Penitent Case Management")
        await ctx.send(embed=embed)

    @commands.command(name="casecount")
    @commands.has_permissions(moderate_members=True)
    async def casecount(self, ctx, member: discord.Member):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT COUNT(*)
                FROM moderation_cases
                WHERE guild_id = ? AND user_id = ?
                """,
                (ctx.guild.id, member.id)
            )

            result = await cursor.fetchone()

        count = result[0] if result else 0

        embed = discord.Embed(
            title="Moderation Case Count",
            description=(
                f"**Member:** {member.mention}\n"
                f"**Total cases:** {count}"
            ),
            color=discord.Color.dark_red()
        )

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(CaseManager(bot))
