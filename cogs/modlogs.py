
import discord
import aiosqlite

from discord.ext import commands
from config import Config


class ModerationLogs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_mod_channel(self, guild):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            async with db.execute(
                "SELECT mod_log_channel FROM guild_config WHERE guild_id = ?",
                (guild.id,)
            ) as cursor:
                row = await cursor.fetchone()

        if row and row[0]:
            return guild.get_channel(row[0])

        return None

    async def send_mod_log(
        self, guild, action, moderator, target, reason, case_id=None
    ):
        channel = await self.get_mod_channel(guild)

        if not channel:
            return

        embed = discord.Embed(
            title=f"Penitent | {action}",
            color=discord.Color.dark_red(),
            timestamp=discord.utils.utcnow()
        )

        embed.add_field(
            name="Target",
            value=f"{target} (`{target.id}`)",
            inline=False
        )

        embed.add_field(
            name="Moderator",
            value=f"{moderator} (`{moderator.id}`)",
            inline=False
        )

        embed.add_field(
            name="Reason",
            value=(reason or "No reason provided")[:1000],
            inline=False
        )

        if case_id is not None:
            embed.add_field(
                name="Case ID",
                value=f"`#{case_id}`",
                inline=True
            )

        embed.set_footer(text="Penitent Moderation System")

        try:
            await channel.send(embed=embed)
        except discord.Forbidden:
            pass
        except discord.HTTPException:
            pass

    @commands.command()
    @commands.has_permissions(manage_guild=True)
    async def setmodlogs(self, ctx, channel: discord.TextChannel):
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
                SET mod_log_channel = ?
                WHERE guild_id = ?
                """,
                (channel.id, ctx.guild.id)
            )

            await db.commit()

        await ctx.send(
            f"Moderation logs configured for {channel.mention}."
        )

    @commands.command()
    @commands.has_permissions(manage_guild=True)
    async def unsetmodlogs(self, ctx):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                UPDATE guild_config
                SET mod_log_channel = NULL
                WHERE guild_id = ?
                """,
                (ctx.guild.id,)
            )
            await db.commit()

        await ctx.send("Moderation logging disabled.")

    @commands.Cog.listener()
    async def on_member_ban(self, guild, user):
        await self.send_mod_log(
            guild, "Member Banned", None, user, "Check the audit log"
        )

    @commands.Cog.listener()
    async def on_member_unban(self, guild, user):
        await self.send_mod_log(
            guild, "Member Unbanned", None, user, "Check the audit log"
        )


async def setup(bot):
    await bot.add_cog(ModerationLogs(bot))
