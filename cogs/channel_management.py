
import discord
from discord.ext import commands


class ChannelManagement(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_channel(self, ctx):
        return ctx.channel

    async def update_overwrite(self, channel, permission, value):
        overwrite = channel.overwrites_for(channel.guild.default_role)
        setattr(overwrite, permission, value)

        await channel.set_permissions(
            channel.guild.default_role,
            overwrite=overwrite,
            reason="Penitent channel management"
        )

    @commands.command(name="slowmode")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def slowmode(self, ctx, seconds: int):
        if not 0 <= seconds <= 21600:
            return await ctx.send(
                "Slowmode must be between 0 and 21600 seconds."
            )

        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.send(
                "Slowmode is only supported in text channels."
            )

        await ctx.channel.edit(
            slowmode_delay=seconds,
            reason=f"Slowmode changed by {ctx.author}"
        )

        if seconds == 0:
            await ctx.send("✅ Slowmode disabled.")
        else:
            await ctx.send(
                f"✅ Slowmode set to **{seconds} seconds**."
            )

    @commands.command(name="lock")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def lock(self, ctx):
        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.send(
                "This command requires a text channel."
            )

        await self.update_overwrite(
            ctx.channel,
            "send_messages",
            False
        )

        await ctx.send("🔒 Channel locked for the @everyone role.")

    @commands.command(name="unlock")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def unlock(self, ctx):
        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.send(
                "This command requires a text channel."
            )

        await self.update_overwrite(
            ctx.channel,
            "send_messages",
            None
        )

        await ctx.send(
            "🔓 The @everyone send-message override has been cleared."
        )

    @commands.command(name="hide")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def hide(self, ctx):
        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.send(
                "This command requires a text channel."
            )

        await self.update_overwrite(
            ctx.channel,
            "view_channel",
            False
        )

        await ctx.send(
            "🔒 Channel visibility disabled for the @everyone role."
        )

    @commands.command(name="unhide")
    @commands.has_permissions(manage_channels=True)
    @commands.bot_has_permissions(manage_channels=True)
    async def unhide(self, ctx):
        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.send(
                "This command requires a text channel."
            )

        await self.update_overwrite(
            ctx.channel,
            "view_channel",
            None
        )

        await ctx.send(
            "🔓 The @everyone visibility override has been cleared."
        )

    @commands.command(name="channelinfo")
    @commands.has_permissions(manage_channels=True)
    async def channelinfo(self, ctx):
        channel = ctx.channel

        embed = discord.Embed(
            title=f"Channel Information: #{channel.name}",
            color=discord.Color.dark_grey()
        )

        embed.add_field(
            name="Channel ID",
            value=str(channel.id),
            inline=False
        )

        embed.add_field(
            name="Category",
            value=channel.category.name if channel.category else "None"
        )

        embed.add_field(
            name="Created",
            value=discord.utils.format_dt(
                channel.created_at,
                style="R"
            )
        )

        if isinstance(channel, discord.TextChannel):
            embed.add_field(
                name="Slowmode",
                value=f"{channel.slowmode_delay} seconds"
            )

            embed.add_field(
                name="NSFW",
                value="Yes" if channel.nsfw else "No"
            )

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(ChannelManagement(bot))
