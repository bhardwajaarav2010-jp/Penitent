
import discord
import aiosqlite

from discord.ext import commands
from config import Config


class SecurityLogs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_security_channel(self, guild):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT security_log_channel
                FROM guild_config
                WHERE guild_id = ?
                """,
                (guild.id,)
            )
            row = await cursor.fetchone()

        if not row or not row[0]:
            return None

        return guild.get_channel(row[0])

    async def send_security_log(
        self,
        guild,
        title,
        description,
        color=discord.Color.dark_red()
    ):
        channel = await self.get_security_channel(guild)

        if not channel:
            return False

        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=discord.utils.utcnow()
        )

        embed.set_footer(text="Penitent Security System")

        try:
            await channel.send(embed=embed)
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    @commands.command(name="setsecuritylogs")
    @commands.has_permissions(manage_guild=True)
    async def set_security_logs(
        self,
        ctx,
        channel: discord.TextChannel
    ):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO guild_config (guild_id)
                VALUES (?)
                """,
                (ctx.guild.id,)
            )

            await db.execute(
                """
                UPDATE guild_config
                SET security_log_channel = ?
                WHERE guild_id = ?
                """,
                (channel.id, ctx.guild.id)
            )

            await db.commit()

        await ctx.send(
            f"Security logs will now be sent to {channel.mention}."
        )

        await self.send_security_log(
            ctx.guild,
            "Security Logging Enabled",
            f"Configured by {ctx.author.mention}."
        )

    @commands.command(name="unsetsecuritylogs")
    @commands.has_permissions(manage_guild=True)
    async def unset_security_logs(self, ctx):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                UPDATE guild_config
                SET security_log_channel = NULL
                WHERE guild_id = ?
                """,
                (ctx.guild.id,)
            )
            await db.commit()

        await ctx.send("Security logging has been disabled.")

    @commands.command(name="securitylogs")
    @commands.has_permissions(manage_guild=True)
    async def security_logs_status(self, ctx):
        channel = await self.get_security_channel(ctx.guild)

        if channel:
            await ctx.send(
                f"Security logs are configured for {channel.mention}."
            )
        else:
            await ctx.send(
                "Security logs are not configured. "
                "Use `?setsecuritylogs #channel`."
            )


async def setup(bot):
    await bot.add_cog(SecurityLogs(bot))
