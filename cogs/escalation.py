
import aiosqlite
import discord

from datetime import datetime, timezone, timedelta
from discord.ext import commands

from config import Config


class WarningEscalation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.cooldown = timedelta(seconds=60)

    async def get_connection(self):
        return await aiosqlite.connect(Config.DATABASE_PATH)

    async def get_settings(self, guild_id):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT max_warnings
                FROM moderation_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            ) as cursor:
                row = await cursor.fetchone()

            if row:
                return row[0]

            await db.execute(
                """
                INSERT INTO moderation_config (guild_id)
                VALUES (?)
                """,
                (guild_id,)
            )
            await db.commit()

        return 3

    async def process_violation(self, guild, member):
        now = datetime.now(timezone.utc)
        limit = await self.get_settings(guild.id)

        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT last_warning_at, violation_count
                FROM warning_escalation
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild.id, member.id)
            ) as cursor:
                row = await cursor.fetchone()

            if row:
                last_warning_at, count = row

                if last_warning_at:
                    try:
                        last = datetime.fromisoformat(last_warning_at)

                        if last.tzinfo is None:
                            last = last.replace(tzinfo=timezone.utc)

                        if now - last < self.cooldown:
                            return False
                    except ValueError:
                        pass

                count = count or 0
            else:
                count = 0

            if count >= limit:
                return False

            count += 1

            await db.execute(
                """
                INSERT INTO warning_escalation
                (guild_id, user_id, last_warning_at, violation_count)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(guild_id, user_id)
                DO UPDATE SET
                    last_warning_at = excluded.last_warning_at,
                    violation_count = excluded.violation_count
                """,
                (
                    guild.id,
                    member.id,
                    now.isoformat(),
                    count
                )
            )

            cursor = await db.execute(
                """
                INSERT INTO warnings
                (guild_id, user_id, moderator_id, reason)
                VALUES (?, ?, ?, ?)
                """,
                (
                    guild.id,
                    member.id,
                    self.bot.user.id,
                    "Automatic warning: AutoMod violation"
                )
            )

            warning_id = cursor.lastrowid

            await db.execute(
                """
                INSERT INTO moderation_cases
                (guild_id, user_id, moderator_id, action, reason)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    guild.id,
                    member.id,
                    self.bot.user.id,
                    "AutoMod Warning",
                    "Automatic warning: AutoMod violation"
                )
            )

            await db.commit()

        security_logs = self.bot.get_cog("SecurityLogs")

        if security_logs:
            try:
                await security_logs.send_security_log(
                    guild,
                    "AutoMod Warning Issued",
                    (
                        f"**Member:** {member.mention}\n"
                        f"**Warning:** #{warning_id}\n"
                        f"**Automatic warnings:** {count}/{limit}"
                    )
                )
            except discord.HTTPException:
                pass

        return True

    @commands.command(name="setwarninglimit")
    @commands.has_permissions(manage_guild=True)
    async def set_warning_limit(self, ctx, amount: int):
        if not 1 <= amount <= 20:
            return await ctx.send(
                "Warning limit must be between 1 and 20."
            )

        async with await self.get_connection() as db:
            await db.execute(
                """
                INSERT INTO moderation_config
                (guild_id, max_warnings)
                VALUES (?, ?)
                ON CONFLICT(guild_id)
                DO UPDATE SET max_warnings = excluded.max_warnings
                """,
                (ctx.guild.id, amount)
            )
            await db.commit()

        await ctx.send(
            f"Automatic warning limit set to **{amount}**."
        )

    @commands.command(name="violationhistory")
    @commands.has_permissions(manage_messages=True)
    async def violation_history(self, ctx, member: discord.Member):
        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT COUNT(*)
                FROM automod_violations
                WHERE guild_id = ? AND user_id = ?
                """,
                (ctx.guild.id, member.id)
            ) as cursor:
                row = await cursor.fetchone()

            async with db.execute(
                """
                SELECT violation_count, last_warning_at
                FROM warning_escalation
                WHERE guild_id = ? AND user_id = ?
                """,
                (ctx.guild.id, member.id)
            ) as cursor:
                escalation = await cursor.fetchone()

        total = row[0] if row else 0
        warnings = escalation[0] if escalation else 0

        embed = discord.Embed(
            title="AutoMod Violation History",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Member",
            value=member.mention
        )

        embed.add_field(
            name="Total Violations",
            value=str(total)
        )

        embed.add_field(
            name="Automatic Warnings",
            value=str(warnings)
        )

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(WarningEscalation(bot))
