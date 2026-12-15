
import discord
from discord.ext import commands

from database import db


class Moderation(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    async def create_case(self, guild_id, user_id, moderator_id, action, reason):
        import aiosqlite
        from config import Config

        async with aiosqlite.connect(Config.DATABASE_PATH) as conn:
            await conn.execute(
                """
                INSERT INTO moderation_cases
                (guild_id, user_id, moderator_id, action, reason)
                VALUES (?, ?, ?, ?, ?)
                """,
                (guild_id, user_id, moderator_id, action, reason)
            )
            await conn.commit()

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    async def ban(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if member == ctx.author or member == self.bot.user:
            return await ctx.send("You cannot ban yourself or the bot.")

        if member.top_role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
            return await ctx.send("You cannot moderate someone with an equal or higher role.")

        if member.top_role >= ctx.guild.me.top_role:
            return await ctx.send("My role must be higher than the target's role.")

        await member.ban(reason=reason)

        await self.create_case(
            ctx.guild.id, member.id, ctx.author.id, "BAN", reason
        )

        await ctx.send(f"🔨 **{member}** has been banned.\nReason: {reason}")

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    async def kick(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if member == ctx.author:
            return await ctx.send("You cannot kick yourself.")

        if member.top_role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
            return await ctx.send("You cannot moderate someone with an equal or higher role.")

        if member.top_role >= ctx.guild.me.top_role:
            return await ctx.send("My role must be higher than the target's role.")

        await member.kick(reason=reason)

        await self.create_case(
            ctx.guild.id, member.id, ctx.author.id, "KICK", reason
        )

        await ctx.send(f"👢 **{member}** has been kicked.\nReason: {reason}")

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def timeout(self, ctx, member: discord.Member, minutes: int, *, reason="No reason provided"):
        from datetime import timedelta

        if minutes < 1 or minutes > 40320:
            return await ctx.send("Duration must be between 1 minute and 28 days.")

        if member == ctx.author:
            return await ctx.send("You cannot timeout yourself.")

        if member.top_role >= ctx.author.top_role and ctx.author != ctx.guild.owner:
            return await ctx.send("You cannot moderate someone with an equal or higher role.")

        if member.top_role >= ctx.guild.me.top_role:
            return await ctx.send("My role must be higher than the target's role.")

        await member.timeout(timedelta(minutes=minutes), reason=reason)

        await self.create_case(
            ctx.guild.id, member.id, ctx.author.id, "TIMEOUT", reason
        )

        await ctx.send(
            f"⏳ **{member}** timed out for {minutes} minutes.\nReason: {reason}"
        )

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    async def unban(self, ctx, user_id: int, *, reason="No reason provided"):
        try:
            user = await self.bot.fetch_user(user_id)
            await ctx.guild.unban(user, reason=reason)

            await self.create_case(
                ctx.guild.id, user.id, ctx.author.id, "UNBAN", reason
            )

            await ctx.send(f"✅ **{user}** has been unbanned.")

        except discord.NotFound:
            await ctx.send("That user isn't banned.")

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def warn(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if member == ctx.author:
            return await ctx.send("You cannot warn yourself.")

        await db.add_warning(
            ctx.guild.id, member.id, ctx.author.id, reason
        )

        await self.create_case(
            ctx.guild.id, member.id, ctx.author.id, "WARN", reason
        )

        await ctx.send(
            f"⚠️ **{member}** has been warned.\nReason: {reason}"
        )


async def setup(bot):
    await bot.add_cog(Moderation(bot))
