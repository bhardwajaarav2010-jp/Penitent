
import discord
from discord.ext import commands

import database


class ModLogs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_log_channel(self, guild):
        config = await database.get_guild_config(guild.id)

        if not config:
            return None

        channel_id = config[2]

        if not channel_id:
            return None

        channel = guild.get_channel(int(channel_id))

        if channel is None:
            try:
                channel = await guild.fetch_channel(int(channel_id))
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                return None

        return channel

    async def send_mod_log(
        self,
        guild,
        action,
        moderator=None,
        target=None,
        reason="No reason provided.",
        case_id=None
    ):
        channel = await self.get_log_channel(guild)

        if channel is None:
            return False

        colors = {
            "Ban": discord.Color.red(),
            "Unban": discord.Color.orange(),
            "Kick": discord.Color.dark_red(),
            "Timeout": discord.Color.orange(),
            "Remove Timeout": discord.Color.green(),
            "Warning": discord.Color.gold(),
            "Clear Warnings": discord.Color.blue(),
            "Purge": discord.Color.blurple(),
        }

        embed = discord.Embed(
            title=f"Moderation: {action}",
            color=colors.get(action, discord.Color.dark_grey()),
            timestamp=discord.utils.utcnow()
        )

        if target is not None:
            target_name = getattr(target, "name", str(target))
            target_id = getattr(target, "id", None)

            embed.add_field(
                name="Target",
                value=f"{target_name}\nID: `{target_id}`" if target_id else target_name,
                inline=True
            )

        if moderator is not None:
            moderator_name = getattr(moderator, "name", str(moderator))
            moderator_id = getattr(moderator, "id", None)

            embed.add_field(
                name="Moderator",
                value=f"{moderator_name}\nID: `{moderator_id}`" if moderator_id else moderator_name,
                inline=True
            )
        else:
            embed.add_field(
                name="Moderator",
                value="Unknown / System",
                inline=True
            )

        embed.add_field(
            name="Reason",
            value=str(reason)[:1024],
            inline=False
        )

        if case_id is not None:
            embed.add_field(
                name="Case ID",
                value=f"`#{case_id}`",
                inline=True
            )

        embed.set_footer(text="Penitent Moderation Logs")

        try:
            await channel.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    @commands.command(name="setmodlogs")
    @commands.has_guild_permissions(manage_guild=True)
    @commands.bot_has_permissions(send_messages=True, embed_links=True)
    async def set_mod_logs(self, ctx, channel: discord.TextChannel):
        await database.set_guild_config(
            ctx.guild.id,
            "mod_log_channel",
            channel.id
        )

        embed = discord.Embed(
            title="Moderation Logs Configured",
            description=f"Moderation logs will be sent to {channel.mention}.",
            color=discord.Color.green()
        )

        await ctx.send(embed=embed)

    @commands.command(name="unsetmodlogs")
    @commands.has_guild_permissions(manage_guild=True)
    async def unset_mod_logs(self, ctx):
        await database.set_guild_config(
            ctx.guild.id,
            "mod_log_channel",
            None
        )

        await ctx.send(
            embed=discord.Embed(
                description="Moderation logging has been disabled.",
                color=discord.Color.orange()
            )
        )

    @commands.command(name="modlogs")
    @commands.has_guild_permissions(manage_guild=True)
    async def mod_logs_status(self, ctx):
        channel = await self.get_log_channel(ctx.guild)

        if channel is None:
            description = "No valid moderation log channel is configured."
        else:
            description = f"Moderation logs are being sent to {channel.mention}."

        await ctx.send(
            embed=discord.Embed(
                title="Moderation Log Settings",
                description=description,
                color=discord.Color.blurple()
            )
        )

    @set_mod_logs.error
    @unset_mod_logs.error
    @mod_logs_status.error
    async def mod_logs_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need the **Manage Server** permission.")
        elif isinstance(error, commands.MissingRequiredArgument):
            await ctx.send("Usage: `?setmodlogs #channel`")
        elif isinstance(error, commands.ChannelNotFound):
            await ctx.send("I couldn't find that channel.")
        else:
            raise error


async def setup(bot):
    await bot.add_cog(ModLogs(bot))
