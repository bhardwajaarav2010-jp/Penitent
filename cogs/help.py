
import discord
from discord.ext import commands


class PenitentHelp(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="help", aliases=["commands", "cmds"])
    async def help_command(self, ctx, category=None):
        categories = {
            "moderation": {
                "description": "Moderation commands",
                "commands": [
                    ("ban", "?ban @member [reason]"),
                    ("unban", "?unban user_id [reason]"),
                    ("kick", "?kick @member [reason]"),
                    ("timeout", "?timeout @member minutes [reason]"),
                    ("untimeout", "?untimeout @member [reason]"),
                    ("warn", "?warn @member [reason]"),
                    ("warnings", "?warnings @member"),
                    ("clearwarnings", "?clearwarnings @member"),
                    ("purge", "?purge amount"),
                    ("case", "?case case_id"),
                ]
            },
            "automod": {
                "description": "Automatic moderation settings",
                "commands": [
                    ("automod", "?automod"),
                    ("antispam", "?antispam"),
                    ("antilink", "?antilink"),
                    ("automodexempt", "?automodexempt"),
                ]
            },
            "security": {
                "description": "Server security commands",
                "commands": [
                    ("antiraid", "?antiraid"),
                    ("raidstatus", "?raidstatus"),
                    ("raidlockdown", "?raidlockdown"),
                    ("raidunlock", "?raidunlock"),
                    ("antinuke", "?antinuke"),
                    ("nukestatus", "?nukestatus"),
                    ("antinukeprotect", "?antinukeprotect @user"),
                    ("antinukeunprotect", "?antinukeunprotect @user"),
                    ("setsecuritylogs", "?setsecuritylogs #channel"),
                ]
            },
            "logging": {
                "description": "Logging configuration",
                "commands": [
                    ("setlogs", "?setlogs #channel"),
                    ("unsetlogs", "?unsetlogs"),
                    ("setmodlogs", "?setmodlogs #channel"),
                    ("unsetmodlogs", "?unsetmodlogs"),
                    ("modlogs", "?modlogs"),
                ]
            },
            "management": {
                "description": "Channel and role management",
                "commands": [
                    ("slowmode", "?slowmode seconds"),
                    ("lock", "?lock"),
                    ("unlock", "?unlock"),
                    ("hide", "?hide"),
                    ("unhide", "?unhide"),
                    ("channelinfo", "?channelinfo"),
                    ("addrole", "?addrole @member @role"),
                    ("removerole", "?removerole @member @role"),
                    ("roleinfo", "?roleinfo @role"),
                    ("createrole", "?createrole name"),
                    ("deleterole", "?deleterole @role"),
                ]
            },
            "quarantine": {
                "description": "Quarantine management",
                "commands": [
                    ("setupquarantine", "?setupquarantine"),
                    ("quarantine", "?quarantine @member [reason]"),
                    ("unquarantine", "?unquarantine @member"),
                ]
            },
            "cases": {
                "description": "Case history",
                "commands": [
                    ("cases", "?cases @member"),
                    ("caseinfo", "?caseinfo case_id"),
                    ("casecount", "?casecount @member"),
                    ("violationhistory", "?violationhistory @member"),
                ]
            }
        }

        if category:
            category = category.lower()

            if category not in categories:
                await ctx.send(
                    f"Unknown category. Available: {', '.join(categories.keys())}"
                )
                return

            data = categories[category]

            embed = discord.Embed(
                title=f"Penitent | {category.title()}",
                description=data["description"],
                color=discord.Color.dark_red()
            )

            for name, usage in data["commands"]:
                embed.add_field(
                    name=name,
                    value=f"`{usage}`",
                    inline=False
                )

            embed.set_footer(text="Penitent Moderation System")
            await ctx.send(embed=embed)
            return

        embed = discord.Embed(
            title="Penitent | Command Centre",
            description=(
                f"Prefix: `{self.bot.command_prefix}`\n"
                "Use `?help category` to view a command category."
            ),
            color=discord.Color.dark_red()
        )

        for name, data in categories.items():
            embed.add_field(
                name=name.title(),
                value=f"`?help {name}`\n{data['description']}",
                inline=True
            )

        embed.add_field(
            name="Useful",
            value="`?ping` · `?about` · `?help`",
            inline=False
        )

        embed.set_footer(text="Penitent | Moderation and Security")
        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(PenitentHelp(bot))
