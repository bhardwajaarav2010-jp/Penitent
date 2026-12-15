
import re
import discord
import aiosqlite

from discord.ext import commands
from config import Config


INVITE_PATTERN = re.compile(
    r"(?:https?://)?(?:www\.)?"
    r"(?:discord\.gg|discord\.com/invite|discordapp\.com/invite)"
    r"/[A-Za-z0-9-]+",
    re.IGNORECASE
)

URL_PATTERN = re.compile(
    r"https?://[^\s<>]+|www\.[^\s<>]+",
    re.IGNORECASE
)


class AntiLinks(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ==========================================
    # CONFIGURATION
    # ==========================================

    async def get_config(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT enabled, anti_links
                FROM automod_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            )

            row = await cursor.fetchone()

        if not row:
            return {
                "enabled": 0,
                "anti_links": 0
            }

        return {
            "enabled": row[0],
            "anti_links": row[1]
        }

    # ==========================================
    # SECURITY LOGGING
    # ==========================================

    async def send_log(self, guild, title, description):
        security_cog = self.bot.get_cog("SecurityLogs")

        if security_cog:
            await security_cog.send_security_log(
                guild,
                title,
                description
            )
            return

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
            return

        channel = guild.get_channel(row[0])

        if not channel:
            return

        embed = discord.Embed(
            title=title,
            description=description,
            color=discord.Color.orange(),
            timestamp=discord.utils.utcnow()
        )

        try:
            await channel.send(embed=embed)
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ==========================================
    # MESSAGE DETECTION
    # ==========================================

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.guild is None:
            return

        if message.author.bot or message.webhook_id:
            return

        config = await self.get_config(message.guild.id)

        if not config["enabled"] or not config["anti_links"]:
            return

        permissions = message.author.guild_permissions

        if (
            permissions.administrator
            or permissions.manage_messages
        ):
            return

        content = message.content or ""

        invite_match = INVITE_PATTERN.search(content)
        url_match = URL_PATTERN.search(content)

        if not invite_match and not url_match:
            return

        violation_type = (
            "Discord Invite" if invite_match else "External Link"
        )

        try:
            await message.delete()
        except (discord.Forbidden, discord.NotFound):
            return
        except discord.HTTPException:
            return

        await self.send_log(
            message.guild,
            "Anti-Link Triggered",
            (
                f"**Member:** {message.author.mention}\n"
                f"**Channel:** {message.channel.mention}\n"
                f"**Violation:** {violation_type}\n"
                f"**Message ID:** `{message.id}`"
            )
        )

        try:
            await message.channel.send(
                f"{message.author.mention}, links and invites "
                "are not allowed here.",
                delete_after=5
            )
        except discord.HTTPException:
            pass

    # ==========================================
    # ADMIN COMMANDS
    # ==========================================

    @commands.group(
        name="antilink",
        invoke_without_command=True
    )
    @commands.has_permissions(manage_guild=True)
    async def antilink(self, ctx):
        config = await self.get_config(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent Anti-Link",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="AutoMod",
            value="Enabled" if config["enabled"] else "Disabled",
            inline=True
        )

        embed.add_field(
            name="Link Protection",
            value="Enabled" if config["anti_links"] else "Disabled",
            inline=True
        )

        await ctx.send(embed=embed)

    @antilink.command(name="on")
    @commands.has_permissions(manage_guild=True)
    async def antilink_on(self, ctx):
        await self.update_link_setting(ctx.guild.id, 1)

        await ctx.send(
            "Anti-Link protection enabled."
        )

    @antilink.command(name="off")
    @commands.has_permissions(manage_guild=True)
    async def antilink_off(self, ctx):
        await self.update_link_setting(ctx.guild.id, 0)

        await ctx.send(
            "Anti-Link protection disabled."
        )

    async def update_link_setting(self, guild_id, value):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO automod_config
                (guild_id)
                VALUES (?)
                """,
                (guild_id,)
            )

            await db.execute(
                """
                UPDATE automod_config
                SET anti_links = ?
                WHERE guild_id = ?
                """,
                (value, guild_id)
            )

            await db.commit()


async def setup(bot):
    await bot.add_cog(AntiLinks(bot))
