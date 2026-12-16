
import discord
from discord.ext import commands
import platform
import time

import database


class Diagnostics(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.started_at = time.monotonic()

    def format_status(self, value):
        return "🟢 Online" if value else "🔴 Missing"

    @commands.command(name="status", aliases=["botstatus"])
    async def status(self, ctx):
        uptime = int(time.monotonic() - self.started_at)

        days, remainder = divmod(uptime, 86400)
        hours, remainder = divmod(remainder, 3600)
        minutes, seconds = divmod(remainder, 60)

        embed = discord.Embed(
            title="Penitent System Status",
            color=discord.Color.dark_red()
        )

        embed.add_field(
            name="Latency",
            value=f"{round(self.bot.latency * 1000)} ms",
            inline=True
        )

        embed.add_field(
            name="Uptime",
            value=f"{days}d {hours}h {minutes}m {seconds}s",
            inline=True
        )

        embed.add_field(
            name="Discord.py",
            value=discord.__version__,
            inline=True
        )

        embed.add_field(
            name="Python",
            value=platform.python_version(),
            inline=True
        )

        embed.add_field(
            name="Loaded Modules",
            value=str(len(self.bot.cogs)),
            inline=True
        )

        embed.add_field(
            name="Guilds",
            value=str(len(self.bot.guilds)),
            inline=True
        )

        embed.set_footer(text="Penitent Diagnostics")
        await ctx.send(embed=embed)

    @commands.command(name="diagnostics", aliases=["checkbot"])
    @commands.has_guild_permissions(manage_guild=True)
    async def diagnostics(self, ctx):
        embed = discord.Embed(
            title="Penitent | Server Diagnostics",
            description="Checking the bot's configuration in this server.",
            color=discord.Color.dark_red()
        )

        required_cogs = [
            "Moderation",
            "ModLogs",
            "SecurityLogs",
            "AntiLinks",
            "AutoMod",
            "AntiRaid",
            "AntiNuke",
            "Quarantine",
            "WarningEscalation",
            "CaseManager",
            "LoggingSystem",
            "ChannelManagement",
            "RoleManagement",
            "PenitentHelp",
        ]

        loaded = [
            name for name in required_cogs
            if self.bot.get_cog(name) is not None
        ]

        missing = [
            name for name in required_cogs
            if self.bot.get_cog(name) is None
        ]

        embed.add_field(
            name=f"Loaded Modules ({len(loaded)}/{len(required_cogs)})",
            value=", ".join(loaded) if loaded else "None",
            inline=False
        )

        embed.add_field(
            name="Missing Modules",
            value=", ".join(missing) if missing else "None",
            inline=False
        )

        permissions = ctx.guild.me.guild_permissions

        permission_checks = {
            "Manage Messages": permissions.manage_messages,
            "Manage Roles": permissions.manage_roles,
            "Manage Channels": permissions.manage_channels,
            "Ban Members": permissions.ban_members,
            "Kick Members": permissions.kick_members,
            "Moderate Members": permissions.moderate_members,
            "View Audit Log": permissions.view_audit_log,
            "Send Messages": permissions.send_messages,
            "Embed Links": permissions.embed_links,
            "Read Message History": permissions.read_message_history,
        }

        permission_lines = [
            f"{self.format_status(value)} {name}"
            for name, value in permission_checks.items()
        ]

        embed.add_field(
            name="Bot Permissions",
            value="\n".join(permission_lines),
            inline=False
        )

        try:
            config = await database.get_guild_config(ctx.guild.id)

            if config:
                log_channel_id = config[1]
                mod_log_channel_id = config[2]
                security_log_channel_id = config[3]

                log_channel = ctx.guild.get_channel(log_channel_id) if log_channel_id else None
                mod_log_channel = ctx.guild.get_channel(mod_log_channel_id) if mod_log_channel_id else None
                security_log_channel = ctx.guild.get_channel(security_log_channel_id) if security_log_channel_id else None

                logging_lines = [
                    f"{self.format_status(log_channel)} General Logs",
                    f"{self.format_status(mod_log_channel)} Moderation Logs",
                    f"{self.format_status(security_log_channel)} Security Logs",
                ]
            else:
                logging_lines = [
                    "🔴 General Logs not configured",
                    "🔴 Moderation Logs not configured",
                    "🔴 Security Logs not configured",
                ]

            embed.add_field(
                name="Logging Configuration",
                value="\n".join(logging_lines),
                inline=False
            )

        except Exception as error:
            embed.add_field(
                name="Database",
                value=f"🔴 Configuration check failed: {type(error).__name__}",
                inline=False
            )

        embed.set_footer(text="Penitent | Diagnostics")
        await ctx.send(embed=embed)

    @diagnostics.error
    async def diagnostics_error(self, ctx, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("You need the **Manage Server** permission.")
        else:
            raise error


async def setup(bot):
    await bot.add_cog(Diagnostics(bot))
