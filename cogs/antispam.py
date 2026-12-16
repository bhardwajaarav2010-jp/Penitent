
import discord
from discord.ext import commands


class AntiSpam(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def get_automod(self):
        return self.bot.get_cog("AutoMod")

    @commands.group(name="antispam", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def antispam(self, ctx):
        automod = self.get_automod()

        if not automod:
            return await ctx.send(
                "❌ AutoMod is not loaded. Check the bot startup logs."
            )

        embed = discord.Embed(
            title="Penitent Anti-Spam Configuration",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Message Limit",
            value=f"{automod.spam_limit} messages"
        )

        embed.add_field(
            name="Time Window",
            value=f"{automod.spam_window} seconds"
        )

        embed.add_field(
            name="Duplicate Limit",
            value=f"{automod.duplicate_limit} messages"
        )

        embed.add_field(
            name="Duplicate Window",
            value=f"{automod.duplicate_window} seconds"
        )

        embed.add_field(
            name="Violation Cooldown",
            value=f"{automod.violation_cooldown} seconds"
        )

        await ctx.send(embed=embed)

    @antispam.command(name="rate")
    @commands.has_permissions(manage_guild=True)
    async def set_rate(self, ctx, amount: int, seconds: int):
        automod = self.get_automod()

        if not automod:
            return await ctx.send("❌ AutoMod is not loaded.")

        if not 2 <= amount <= 20:
            return await ctx.send(
                "Message limit must be between 2 and 20."
            )

        if not 2 <= seconds <= 30:
            return await ctx.send(
                "Time window must be between 2 and 30 seconds."
            )

        automod.spam_limit = amount
        automod.spam_window = seconds

        await ctx.send(
            f"✅ Anti-spam rate set to **{amount} messages "
            f"per {seconds} seconds**."
        )

    @antispam.command(name="duplicates")
    @commands.has_permissions(manage_guild=True)
    async def set_duplicates(self, ctx, amount: int):
        automod = self.get_automod()

        if not automod:
            return await ctx.send("❌ AutoMod is not loaded.")

        if not 2 <= amount <= 10:
            return await ctx.send(
                "Duplicate limit must be between 2 and 10."
            )

        automod.duplicate_limit = amount

        await ctx.send(
            f"✅ Duplicate-message limit set to **{amount}**."
        )

    @antispam.command(name="mentions")
    @commands.has_permissions(manage_guild=True)
    async def set_mentions(self, ctx, amount: int):
        if not 1 <= amount <= 50:
            return await ctx.send(
                "Mention limit must be between 1 and 50."
            )

        import database

        await database.set_automod_config(
            ctx.guild.id,
            "max_mentions",
            amount
        )

        await ctx.send(
            f"✅ Mention limit set to **{amount}**."
        )


async def setup(bot):
    await bot.add_cog(AntiSpam(bot))
