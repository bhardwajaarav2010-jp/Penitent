
import re
import aiosqlite
import discord

from urllib.parse import urlparse
from discord.ext import commands

import database
from config import Config
from utils import is_bot_command


class AntiLinks(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

        self.invite_pattern = re.compile(
            r"(?:https?://)?(?:www\.)?"
            r"(?:discord\.gg|discord(?:app)?\.com/invite)/[A-Za-z0-9-]+",
            re.IGNORECASE
        )

        self.url_pattern = re.compile(
            r"(?:https?://|www\.)[^\s<>]+",
            re.IGNORECASE
        )

    async def get_connection(self):
        return await aiosqlite.connect(Config.DATABASE_PATH)

    async def get_settings(self, guild_id):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT enabled, anti_links
                FROM automod_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            ) as cursor:
                row = await cursor.fetchone()

            if not row:
                await db.execute(
                    """
                    INSERT INTO automod_config
                    (guild_id, enabled, anti_links)
                    VALUES (?, 0, 0)
                    """,
                    (guild_id,)
                )
                await db.commit()
                return False, False

        return bool(row[0]), bool(row[1])

    async def send_log(self, guild, title, description):
        logger = self.bot.get_cog("SecurityLogs")

        if logger:
            try:
                await logger.send_security_log(
                    guild,
                    title,
                    description
                )
                return
            except discord.HTTPException:
                pass

        try:
            async with await self.get_connection() as db:
                async with db.execute(
                    """
                    SELECT security_log_channel
                    FROM guild_config
                    WHERE guild_id = ?
                    """,
                    (guild.id,)
                ) as cursor:
                    row = await cursor.fetchone()

            if not row or not row[0]:
                return

            channel = guild.get_channel(row[0])

            if channel:
                embed = discord.Embed(
                    title=title,
                    description=description,
                    color=discord.Color.orange()
                )
                await channel.send(embed=embed)

        except (aiosqlite.Error, discord.HTTPException):
            pass

    async def get_trusted_domains(self, guild_id):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT domain
                FROM trusted_domains
                WHERE guild_id = ?
                """,
                (guild_id,)
            ) as cursor:
                rows = await cursor.fetchall()

        return {row[0].lower() for row in rows}

    async def is_trusted_url(self, url, trusted_domains):
        try:
            parsed = urlparse(
                url if "://" in url else "https://" + url
            )

            hostname = (parsed.hostname or "").lower().rstrip(".")

            if not hostname:
                return False

            return any(
                hostname == domain or hostname.endswith("." + domain)
                for domain in trusted_domains
            )

        except ValueError:
            return False

    def extract_urls(self, content):
        return self.url_pattern.findall(content)

    async def should_block(self, message):
        content = message.content

        # Discord invites are blocked even if general links are disabled.
        if self.invite_pattern.search(content):
            return True, "Discord invite link"

        urls = self.extract_urls(content)

        if not urls:
            return False, None

        trusted = await self.get_trusted_domains(message.guild.id)

        for url in urls:
            if not await self.is_trusted_url(url, trusted):
                return True, "Unapproved external link"

        return False, None

    @commands.Cog.listener()
    async def on_message(self, message):
        if not message.guild:
            return

        if message.author.bot or message.webhook_id:
            return

        if not isinstance(message.author, discord.Member):
            return

        permissions = message.author.guild_permissions

        if permissions.administrator or permissions.manage_messages:
            return

        if is_bot_command(self.bot, message):
            return

        if await database.is_channel_exempt(
            message.guild.id,
            message.channel.id,
            "links"
        ):
            return

        enabled, anti_links = await self.get_settings(
            message.guild.id
        )

        if not enabled:
            return

        # Invite protection remains active while AutoMod is enabled.
        has_invite = bool(
            self.invite_pattern.search(message.content)
        )

        if not anti_links and not has_invite:
            return

        blocked, reason = await self.should_block(message)

        if not blocked:
            return

        try:
            await message.delete()
        except discord.NotFound:
            return
        except discord.Forbidden:
            await self.send_log(
                message.guild,
                "Anti-Link Permission Error",
                "Penitent could not delete a blocked link."
            )
            return
        except discord.HTTPException:
            return

        await self.send_log(
            message.guild,
            "Blocked Link",
            (
                f"**Member:** {message.author.mention}\n"
                f"**Channel:** {message.channel.mention}\n"
                f"**Reason:** {reason}"
            )
        )

    @commands.group(name="antilink", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def antilink(self, ctx):
        enabled, anti_links = await self.get_settings(ctx.guild.id)

        embed = discord.Embed(
            title="Penitent Link Protection",
            color=discord.Color.blurple()
        )

        embed.add_field(
            name="AutoMod",
            value="Enabled" if enabled else "Disabled"
        )

        embed.add_field(
            name="General Links",
            value="Enabled" if anti_links else "Disabled"
        )

        embed.add_field(
            name="Discord Invites",
            value="Blocked while AutoMod is enabled"
        )

        await ctx.send(embed=embed)

    @antilink.command(name="on")
    @commands.has_permissions(manage_guild=True)
    async def antilink_on(self, ctx):
        await self.set_link_state(ctx.guild.id, 1)
        await ctx.send("✅ General link filtering enabled.")

    @antilink.command(name="off")
    @commands.has_permissions(manage_guild=True)
    async def antilink_off(self, ctx):
        await self.set_link_state(ctx.guild.id, 0)
        await ctx.send("❌ General link filtering disabled.")

    async def set_link_state(self, guild_id, value):
        async with await self.get_connection() as db:
            await db.execute(
                """
                INSERT INTO automod_config
                (guild_id, enabled, anti_links)
                VALUES (?, 0, ?)
                ON CONFLICT(guild_id)
                DO UPDATE SET anti_links = excluded.anti_links
                """,
                (guild_id, value)
            )
            await db.commit()

    @commands.group(name="trustedlink", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def trustedlink(self, ctx):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT domain FROM trusted_domains
                WHERE guild_id = ?
                ORDER BY domain
                """,
                (ctx.guild.id,)
            ) as cursor:
                rows = await cursor.fetchall()

        domains = [row[0] for row in rows]

        embed = discord.Embed(
            title="Trusted Domains",
            description="\n".join(domains) if domains else "No trusted domains configured.",
            color=discord.Color.blurple()
        )

        await ctx.send(embed=embed)

    @trustedlink.command(name="add")
    @commands.has_permissions(manage_guild=True)
    async def trustedlink_add(self, ctx, domain: str):
        domain = domain.lower().strip()

        if "://" in domain or "/" in domain or "@" in domain:
            return await ctx.send(
                "❌ Provide only a domain, such as `example.com`."
            )

        parsed = urlparse("https://" + domain)

        if not parsed.hostname or "." not in parsed.hostname:
            return await ctx.send("❌ That doesn't look like a valid domain.")

        domain = parsed.hostname.lower()

        async with await self.get_connection() as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO trusted_domains
                (guild_id, domain)
                VALUES (?, ?)
                """,
                (ctx.guild.id, domain)
            )
            await db.commit()

        await ctx.send(f"✅ Trusted domain added: `{domain}`")

    @trustedlink.command(name="remove")
    @commands.has_permissions(manage_guild=True)
    async def trustedlink_remove(self, ctx, domain: str):
        domain = domain.lower().strip()

        async with await self.get_connection() as db:
            cursor = await db.execute(
                """
                DELETE FROM trusted_domains
                WHERE guild_id = ? AND domain = ?
                """,
                (ctx.guild.id, domain)
            )
            await db.commit()

        if cursor.rowcount:
            await ctx.send(f"✅ Removed `{domain}` from trusted domains.")
        else:
            await ctx.send("❌ That domain was not in the trusted list.")


async def setup(bot):
    await bot.add_cog(AntiLinks(bot))
