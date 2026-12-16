
import discord
from discord.ext import commands

import database


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def create_case(
        self,
        guild,
        target,
        moderator,
        action,
        reason,
        duration=None
    ):
        case_id = await database.create_case(
            guild.id,
            target.id,
            moderator.id,
            action,
            reason,
            duration
        )

        logger = self.bot.get_cog("ModLogs")

        if logger:
            await logger.send_mod_log(
                guild=guild,
                action=action,
                moderator=moderator,
                target=target,
                reason=reason,
                case_id=case_id
            )

        return case_id

    async def check_target(self, ctx, target):
        if target.id == ctx.author.id:
            await ctx.send("You cannot moderate yourself.")
            return False

        if target.id == self.bot.user.id:
            await ctx.send("I cannot moderate myself.")
            return False

        if target.id == ctx.guild.owner_id:
            await ctx.send("You cannot moderate the server owner.")
            return False

        if target.top_role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            await ctx.send("Your highest role must be above the target's highest role.")
            return False

        bot_member = ctx.guild.me

        if target.top_role >= bot_member.top_role:
            await ctx.send("My highest role must be above the target's highest role.")
            return False

        return True

    async def check_bot_permission(self, ctx, permission):
        if not getattr(ctx.guild.me.guild_permissions, permission, False):
            await ctx.send(f"I need the **{permission.replace('_', ' ').title()}** permission.")
            return False

        return True

    @commands.command(name="ban")
    @commands.has_guild_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def ban(self, ctx, member: discord.Member, *, reason="No reason provided."):
        if not await self.check_target(ctx, member):
            return

        try:
            await member.ban(reason=f"{ctx.author}: {reason}")

            case_id = await self.create_case(
                ctx.guild, member, ctx.author, "Ban", reason
            )

            await ctx.send(
                f"🔨 **{member}** has been banned. Case `#{case_id}`."
            )

        except discord.Forbidden:
            await ctx.send("I don't have permission to ban that member.")
        except discord.HTTPException:
            await ctx.send("Discord rejected the ban request.")

    @commands.command(name="unban")
    @commands.has_guild_permissions(ban_members=True)
    @commands.bot_has_permissions(ban_members=True)
    async def unban(self, ctx, user_id: int, *, reason="No reason provided."):
        try:
            user = await self.bot.fetch_user(user_id)
            await ctx.guild.unban(user, reason=f"{ctx.author}: {reason}")

            case_id = await self.create_case(
                ctx.guild, user, ctx.author, "Unban", reason
            )

            await ctx.send(
                f"Unbanned **{user}**. Case `#{case_id}`."
            )

        except discord.NotFound:
            await ctx.send("That user is not banned or could not be found.")
        except discord.Forbidden:
            await ctx.send("I don't have permission to unban that user.")
        except discord.HTTPException:
            await ctx.send("Discord rejected the unban request.")

    @commands.command(name="kick")
    @commands.has_guild_permissions(kick_members=True)
    @commands.bot_has_permissions(kick_members=True)
    async def kick(self, ctx, member: discord.Member, *, reason="No reason provided."):
        if not await self.check_target(ctx, member):
            return

        try:
            await member.kick(reason=f"{ctx.author}: {reason}")

            case_id = await self.create_case(
                ctx.guild, member, ctx.author, "Kick", reason
            )

            await ctx.send(
                f"👢 **{member}** has been kicked. Case `#{case_id}`."
            )

        except discord.Forbidden:
            await ctx.send("I don't have permission to kick that member.")
        except discord.HTTPException:
            await ctx.send("Discord rejected the kick request.")

    @commands.command(name="timeout")
    @commands.has_guild_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def timeout(
        self,
        ctx,
        member: discord.Member,
        minutes: int,
        *,
        reason="No reason provided."
    ):
        if not await self.check_target(ctx, member):
            return

        if minutes < 1 or minutes > 40320:
            await ctx.send("Timeout duration must be between 1 and 40,320 minutes.")
            return

        try:
            duration = discord.utils.utcnow() + discord.timedelta(minutes=minutes)
        except AttributeError:
            from datetime import timedelta
            duration = discord.utils.utcnow() + timedelta(minutes=minutes)

        try:
            await member.timeout(
                duration,
                reason=f"{ctx.author}: {reason}"
            )

            case_id = await self.create_case(
                ctx.guild,
                member,
                ctx.author,
                "Timeout",
                reason,
                f"{minutes} minutes"
            )

            await ctx.send(
                f"⏳ **{member}** has been timed out for {minutes} minutes. "
                f"Case `#{case_id}`."
            )

        except discord.Forbidden:
            await ctx.send("I don't have permission to timeout that member.")
        except discord.HTTPException:
            await ctx.send("Discord rejected the timeout request.")

    @commands.command(name="untimeout")
    @commands.has_guild_permissions(moderate_members=True)
    @commands.bot_has_permissions(moderate_members=True)
    async def untimeout(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided."
    ):
        if not await self.check_target(ctx, member):
            return

        try:
            await member.timeout(None, reason=f"{ctx.author}: {reason}")

            case_id = await self.create_case(
                ctx.guild,
                member,
                ctx.author,
                "Remove Timeout",
                reason
            )

            await ctx.send(
                f"**{member}** has had their timeout removed. Case `#{case_id}`."
            )

        except discord.Forbidden:
            await ctx.send("I don't have permission to remove that timeout.")
        except discord.HTTPException:
            await ctx.send("Discord rejected the request.")

    @commands.command(name="warn")
    @commands.has_guild_permissions(moderate_members=True)
    async def warn(self, ctx, member: discord.Member, *, reason="No reason provided."):
        if not await self.check_target(ctx, member):
            return

        try:
            await database.add_warning(
                ctx.guild.id,
                member.id,
                ctx.author.id,
                reason
            )

            case_id = await self.create_case(
                ctx.guild,
                member,
                ctx.author,
                "Warning",
                reason
            )

            try:
                await member.send(
                    f"You received a warning in **{ctx.guild.name}**.\n"
                    f"Reason: {reason}"
                )
            except discord.Forbidden:
                pass

            await ctx.send(
                f"⚠️ **{member}** has been warned. Case `#{case_id}`."
            )

        except discord.HTTPException:
            await ctx.send("The warning could not be processed.")

    @commands.command(name="warnings")
    @commands.has_guild_permissions(moderate_members=True)
    async def warnings(self, ctx, member: discord.Member):
        warnings = await database.get_warnings(
            ctx.guild.id,
            member.id
        )

        if not warnings:
            await ctx.send(f"**{member}** has no recorded warnings.")
            return

        embed = discord.Embed(
            title=f"Warnings: {member}",
            color=discord.Color.gold()
        )

        for index, warning in enumerate(warnings[:15], start=1):
            moderator_id = warning[3]
            reason = warning[4]
            created_at = warning[5]

            embed.add_field(
                name=f"Warning {index}",
                value=(
                    f"**Reason:** {reason}\n"
                    f"**Moderator:** <@{moderator_id}>\n"
                    f"**Date:** {created_at}"
                ),
                inline=False
            )

        embed.set_footer(text=f"Showing up to 15 warnings | Total: {len(warnings)}")
        await ctx.send(embed=embed)

    @commands.command(name="clearwarnings")
    @commands.has_guild_permissions(moderate_members=True)
    async def clear_warnings(self, ctx, member: discord.Member):
        warnings = await database.get_warnings(
            ctx.guild.id,
            member.id
        )

        if not warnings:
            await ctx.send("That member has no warnings to clear.")
            return

        await database.clear_warnings(
            ctx.guild.id,
            member.id
        )

        case_id = await self.create_case(
            ctx.guild,
            member,
            ctx.author,
            "Clear Warnings",
            "Warnings cleared by moderator."
        )

        await ctx.send(
            f"Cleared **{len(warnings)}** warnings for **{member}**. "
            f"Case `#{case_id}`."
        )

    @commands.command(name="purge")
    @commands.has_guild_permissions(manage_messages=True)
    @commands.bot_has_permissions(manage_messages=True, read_message_history=True)
    async def purge(self, ctx, amount: int):
        if amount < 1 or amount > 100:
            await ctx.send("Choose an amount between 1 and 100.")
            return

        try:
            deleted = await ctx.channel.purge(
                limit=amount + 1,
                reason=f"Purged by {ctx.author}"
            )

            logger = self.bot.get_cog("ModLogs")

            if logger:
                await logger.send_mod_log(
                    guild=ctx.guild,
                    action="Purge",
                    moderator=ctx.author,
                    target=None,
                    reason=f"Deleted {max(0, len(deleted) - 1)} messages."
                )

            confirmation = await ctx.send(
                f"Deleted **{max(0, len(deleted) - 1)}** messages."
            )

            await confirmation.delete(delay=4)

        except discord.Forbidden:
            await ctx.send("I don't have permission to delete messages.")
        except discord.HTTPException:
            await ctx.send("Discord rejected the purge request.")

    @commands.command(name="case")
    @commands.has_guild_permissions(moderate_members=True)
    async def case(self, ctx, case_id: int):
        record = await database.get_case(case_id)

        if not record or record[1] != ctx.guild.id:
            await ctx.send("That case does not exist in this server.")
            return

        embed = discord.Embed(
            title=f"Moderation Case #{record[0]}",
            color=discord.Color.blurple()
        )

        embed.add_field(name="Target", value=f"<@{record[2]}>", inline=True)
        embed.add_field(name="Moderator", value=f"<@{record[3]}>", inline=True)
        embed.add_field(name="Action", value=record[4], inline=True)
        embed.add_field(name="Reason", value=record[5] or "No reason provided.", inline=False)
        embed.add_field(name="Duration", value=record[6] or "Not applicable", inline=True)
        embed.add_field(name="Date", value=str(record[7]), inline=False)

        await ctx.send(embed=embed)

    @ban.error
    @kick.error
    @timeout.error
    @untimeout.error
    @warn.error
    @warnings.error
    @clear_warnings.error
    @purge.error
    @unban.error
    @case.error
    async def moderation_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You don't have permission to use that command.")
        elif isinstance(error, commands.BotMissingPermissions):
            await ctx.send("I am missing a required permission.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("You're missing a required argument. Check the command usage.")
        elif isinstance(error, commands.BadArgument):
            await ctx.send("I couldn't identify that member or argument.")
        elif isinstance(error, commands.CommandOnCooldown):
            await ctx.send("That command is on cooldown.")
        else:
            raise error


async def setup(bot):
    await bot.add_cog(Moderation(bot))
