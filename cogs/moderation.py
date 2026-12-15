
import discord
import aiosqlite

from datetime import timedelta
from discord.ext import commands
from config import Config
from database import db


class Moderation(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    # =========================
    # MODERATION CASE SYSTEM
    # =========================

    async def create_case(
        self,
        guild_id,
        user_id,
        moderator_id,
        action,
        reason
    ):
        async with aiosqlite.connect(Config.DATABASE_PATH) as conn:
            cursor = await conn.execute("""
                INSERT INTO moderation_cases
                (guild_id, user_id, moderator_id, action, reason)
                VALUES (?, ?, ?, ?, ?)
            """, (
                guild_id,
                user_id,
                moderator_id,
                action,
                reason
            ))

            await conn.commit()
            return cursor.lastrowid

    # =========================
    # PERMISSION CHECKS
    # =========================

    async def check_target(self, ctx, member):

        if member.id == ctx.author.id:
            await ctx.send("❌ You cannot moderate yourself.")
            return False

        if member.id == self.bot.user.id:
            await ctx.send("❌ You cannot moderate Penitent.")
            return False

        if member.id == ctx.guild.owner_id:
            await ctx.send("❌ You cannot moderate the server owner.")
            return False

        if ctx.author.id != ctx.guild.owner_id:
            if member.top_role >= ctx.author.top_role:
                await ctx.send(
                    "❌ Your highest role must be above the target's role."
                )
                return False

        if member.top_role >= ctx.guild.me.top_role:
            await ctx.send(
                "❌ My highest role must be above the target's role."
            )
            return False

        return True

    # =========================
    # BAN
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    async def ban(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided"
    ):

        if not await self.check_target(ctx, member):
            return

        await member.ban(reason=f"{ctx.author}: {reason}")

        case = await self.create_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "BAN",
            reason
        )

        await ctx.send(
            f"🔨 **{member}** has been banned.\n"
            f"**Reason:** {reason}\n"
            f"**Case:** #{case}"
        )

    # =========================
    # UNBAN
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(ban_members=True)
    async def unban(
        self,
        ctx,
        user_id: int,
        *,
        reason="No reason provided"
    ):

        try:
            user = await self.bot.fetch_user(user_id)
            await ctx.guild.unban(
                user,
                reason=f"{ctx.author}: {reason}"
            )

            case = await self.create_case(
                ctx.guild.id,
                user.id,
                ctx.author.id,
                "UNBAN",
                reason
            )

            await ctx.send(
                f"✅ **{user}** has been unbanned.\n"
                f"**Case:** #{case}"
            )

        except discord.NotFound:
            await ctx.send("❌ That user is not banned.")

    # =========================
    # KICK
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(kick_members=True)
    async def kick(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided"
    ):

        if not await self.check_target(ctx, member):
            return

        await member.kick(reason=f"{ctx.author}: {reason}")

        case = await self.create_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "KICK",
            reason
        )

        await ctx.send(
            f"👢 **{member}** has been kicked.\n"
            f"**Reason:** {reason}\n"
            f"**Case:** #{case}"
        )

    # =========================
    # TIMEOUT
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def timeout(
        self,
        ctx,
        member: discord.Member,
        minutes: int,
        *,
        reason="No reason provided"
    ):

        if minutes < 1 or minutes > 40320:
            return await ctx.send(
                "❌ Duration must be between 1 minute and 28 days."
            )

        if not await self.check_target(ctx, member):
            return

        await member.timeout(
            timedelta(minutes=minutes),
            reason=f"{ctx.author}: {reason}"
        )

        case = await self.create_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "TIMEOUT",
            reason
        )

        await ctx.send(
            f"⏳ **{member}** timed out for **{minutes} minutes**.\n"
            f"**Reason:** {reason}\n"
            f"**Case:** #{case}"
        )

    # =========================
    # REMOVE TIMEOUT
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def untimeout(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided"
    ):

        if not await self.check_target(ctx, member):
            return

        await member.timeout(
            None,
            reason=f"{ctx.author}: {reason}"
        )

        case = await self.create_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "UNTIMEOUT",
            reason
        )

        await ctx.send(
            f"✅ Timeout removed from **{member}**.\n"
            f"**Case:** #{case}"
        )

    # =========================
    # WARN
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def warn(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided"
    ):

        if not await self.check_target(ctx, member):
            return

        warning_id = await db.add_warning(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            reason
        )

        case = await self.create_case(
            ctx.guild.id,
            member.id,
            ctx.author.id,
            "WARN",
            reason
        )

        await ctx.send(
            f"⚠️ **{member}** has been warned.\n"
            f"**Reason:** {reason}\n"
            f"**Warning:** #{warning_id}\n"
            f"**Case:** #{case}"
        )

    # =========================
    # VIEW WARNINGS
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def warnings(
        self,
        ctx,
        member: discord.Member
    ):

        records = await db.get_warnings(
            ctx.guild.id,
            member.id
        )

        if not records:
            return await ctx.send(
                f"✅ **{member}** has no warnings."
            )

        embed = discord.Embed(
            title=f"Warnings | {member}",
            color=discord.Color.orange()
        )

        for warning_id, moderator_id, reason, created_at in records[:10]:
            embed.add_field(
                name=f"Warning #{warning_id}",
                value=(
                    f"**Reason:** {reason}\n"
                    f"**Moderator:** <@{moderator_id}>\n"
                    f"**Date:** {created_at}"
                ),
                inline=False
            )

        embed.set_footer(
            text=f"Total warnings: {len(records)}"
        )

        await ctx.send(embed=embed)

    # =========================
    # CLEAR WARNINGS
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def clearwarnings(
        self,
        ctx,
        member: discord.Member
    ):

        count = await db.clear_warnings(
            ctx.guild.id,
            member.id
        )

        await ctx.send(
            f"🧹 Cleared **{count}** warnings for **{member}**."
        )

    # =========================
    # PURGE
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(manage_messages=True)
    async def purge(self, ctx, amount: int):

        if amount < 1 or amount > 100:
            return await ctx.send(
                "❌ Choose an amount between 1 and 100."
            )

        deleted = await ctx.channel.purge(
            limit=amount + 1
        )

        message = await ctx.send(
            f"🧹 Deleted **{len(deleted) - 1}** messages."
        )

        await message.delete(delay=5)

    # =========================
    # MODERATION CASE LOOKUP
    # =========================

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(view_audit_log=True)
    async def case(self, ctx, case_id: int):

        async with aiosqlite.connect(Config.DATABASE_PATH) as conn:
            cursor = await conn.execute("""
                SELECT user_id, moderator_id, action, reason, created_at
                FROM moderation_cases
                WHERE id = ? AND guild_id = ?
            """, (case_id, ctx.guild.id))

            record = await cursor.fetchone()

        if not record:
            return await ctx.send(
                "❌ Moderation case not found."
            )

        user_id, moderator_id, action, reason, created_at = record

        embed = discord.Embed(
            title=f"Moderation Case #{case_id}",
            color=discord.Color.dark_red()
        )

        embed.add_field(name="User", value=f"<@{user_id}>")
        embed.add_field(name="Moderator", value=f"<@{moderator_id}>")
        embed.add_field(name="Action", value=action)
        embed.add_field(name="Reason", value=reason or "None", inline=False)
        embed.add_field(name="Date", value=created_at, inline=False)

        await ctx.send(embed=embed)

    # =========================
    # ERROR HANDLING
    # =========================

    @commands.Cog.listener()
    async def on_command_error(self, ctx, error):

        if isinstance(error, commands.CommandNotFound):
            return

        if isinstance(error, commands.MissingRequiredArgument):
            return await ctx.send(
                f"❌ Missing argument: `{error.param.name}`."
            )

        if isinstance(error, commands.MemberNotFound):
            return await ctx.send(
                "❌ I couldn't find that server member."
            )

        if isinstance(error, commands.UserNotFound):
            return await ctx.send(
                "❌ I couldn't find that user."
            )

        if isinstance(error, commands.MissingPermissions):
            return await ctx.send(
                "❌ You don't have permission to use this command."
            )

        if isinstance(error, commands.BotMissingPermissions):
            return await ctx.send(
                "❌ I don't have the required Discord permissions."
            )

        if isinstance(error, commands.NoPrivateMessage):
            return await ctx.send(
                "❌ This command can only be used in a server."
            )

        if isinstance(error, commands.BadArgument):
            return await ctx.send(
                "❌ Invalid argument. Check the command syntax."
            )

        if isinstance(error, discord.Forbidden):
            return await ctx.send(
                "❌ Discord denied this action. Check role hierarchy and permissions."
            )

        if isinstance(error, discord.HTTPException):
            return await ctx.send(
                "❌ Discord couldn't complete that action. Try again later."
            )

        print(f"[MODERATION ERROR] {error}")


async def setup(bot):
    await bot.add_cog(Moderation(bot))
