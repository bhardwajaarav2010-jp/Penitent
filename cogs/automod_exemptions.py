
import discord
from discord.ext import commands

import database


class AutoModExemptions(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.group(name="automodexempt", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def automodexempt(self, ctx):
        entries = await database.get_channel_exemptions(ctx.guild.id)

        embed = discord.Embed(
            title="AutoMod Channel Exemptions",
            color=discord.Color.orange()
        )

        if not entries:
            embed.description = "No channel exemptions configured."
        else:
            lines = []

            for channel_id, filter_type in entries:
                channel = ctx.guild.get_channel(channel_id)
                name = channel.mention if channel else f"`{channel_id}`"
                lines.append(f"{name} | **{filter_type}**")

            embed.description = "\n".join(lines)

        await ctx.send(embed=embed)

    @automodexempt.command(name="add")
    @commands.has_permissions(manage_guild=True)
    async def add_exemption(
        self,
        ctx,
        channel: discord.TextChannel,
        filter_type: str
    ):
        filter_type = filter_type.lower()

        if filter_type not in {"all", "spam", "links", "mentions"}:
            return await ctx.send(
                "Use: `all`, `spam`, `links`, or `mentions`."
            )

        await database.add_channel_exemption(
            ctx.guild.id,
            channel.id,
            filter_type
        )

        await ctx.send(
            f"✅ Exempted {channel.mention} from **{filter_type}** filtering."
        )

    @automodexempt.command(name="remove")
    @commands.has_permissions(manage_guild=True)
    async def remove_exemption(
        self,
        ctx,
        channel: discord.TextChannel,
        filter_type: str
    ):
        filter_type = filter_type.lower()

        if filter_type not in {"all", "spam", "links", "mentions"}:
            return await ctx.send(
                "Use: `all`, `spam`, `links`, or `mentions`."
            )

        await database.remove_channel_exemption(
            ctx.guild.id,
            channel.id,
            filter_type
        )

        await ctx.send(
            f"✅ Removed **{filter_type}** exemption from {channel.mention}."
        )


async def setup(bot):
    await bot.add_cog(AutoModExemptions(bot))
