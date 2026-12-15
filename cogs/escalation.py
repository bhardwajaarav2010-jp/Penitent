
import discord
import aiosqlite

from discord.ext import commands
from config import Config


class WarningEscalation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # ==========================================
    # DATABASE
    # ==========================================

    async def get_settings(self, guild_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT max_warnings, warning_action
                FROM moderation_config
                WHERE guild_id = ?
                """,
                (guild_id,)
            )

            row = await cursor.fetchone()

        if not row:
            return {
                "max_warnings": 5,
                "warning_action": "none"
            }

        return {
            "max_warnings": row[0],
            "warning_action": row[1]
        }

    async def count_violations(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT COUNT(*)
                FROM automod_violations
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id)
            )

            row = await cursor.fetchone()

        return row[0] if row else 0

    async def count_warnings(self, guild_id, user_id):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                SELECT COUNT(*)
                FROM warnings
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id)
            )

            row = await cursor.fetchone()

        return row[0] if row else 0

    async def create_warning(self, guild_id, user_id, moderator_id, reason):
        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute(
                """
                INSERT INTO warnings
                (guild_id, user_id, moderator_id, reason)
                VALUES (?, ?, ?, ?)
                """,
                (guild_id, user_id, moderator_id, reason)
            )

            warning_id = cursor.lastrowid

            cursor = await db.execute(
                """
                INSERT INTO moderation_cases
                (
                    guild_id,
                    user_id,
                    moderator_id,
                    action,
                    reason
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    guild_id,
                    user_id,
                    moderator_id,
                    "AutoMod Warning",
                    reason
                )
            )

            case_id = cursor.lastrowid

            await db.commit()

        return warning_id, case_id

    # ==========================================
    # SECURITY LOGGING
    # ==========================================

    async def security_log(self, guild, title, description):
        security_cog = self.bot.get_cog("SecurityLogs")

        if security_cog:
            await security_cog.send_security_log(
                guild,
                title,
                description
            )

    # ==========================================
    # ESCALATION
    # ==========================================

    async def process_violation(self, guild, member):
        settings = await self.get_settings(guild.id)

        violations = await self.count_violations(
            guild.id,
            member.id
        )

        warnings = await self.count_warnings(
            guild.id,
            member.id
        )

        threshold = settings["max_warnings"]

        if warnings >= threshold:
            return

        if violations < 1:
            return

        warning_id, case_id = await self.create_warning(
            guild.id,
            member.id,
            self.bot.user.id,
            f"Automatic warning after {violations} AutoMod violations."
        )

        await self.security_log(
            guild,
            "AutoMod Warning Escalation",
            (
                f"**Member:** {member.mention}\n"
                f"**Violations:** {violations}\n"
                f"**Warnings:** {warnings + 1}/{threshold}\n"
                f"**Warning ID:** `{warning_id}`\n"
                f"**Case ID:** `{case_id}`"
            )
        )

    # ==========================================
    # ADMIN COMMANDS
    # ==========================================

    @commands.command(name="setwarninglimit")
    @commands.has_permissions(administrator=True)
    async def set_warning_limit(self, ctx, amount: int):
        if not 1 <= amount <= 20:
            return await ctx.send(
                "Warning limit must be between 1 and 20."
            )

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute(
                """
                INSERT OR IGNORE INTO moderation_config
                (guild_id)
                VALUES (?)
                """,
                (ctx.guild.id,)
            )

            await db.execute(
                """
                UPDATE moderation_config
                SET max_warnings = ?
                WHERE guild_id = ?
                """,
                (amount, ctx.guild.id)
            )

            await db.commit()

        await ctx.send(
            f"Warning escalation limit set to **{amount}**."
        )

    @commands.command(name="violationhistory")
    @commands.has_permissions(moderate_members=True)
    async def violation_history(self, ctx, member: discord.Member):
        violations = await self.count_violations(
            ctx.guild.id,
            member.id
        )

        warnings = await self.count_warnings(
            ctx.guild.id,
            member.id
        )

        settings = await self.get_settings(ctx.guild.id)

        embed = discord.Embed(
            title="Member Violation History",
            color=discord.Color.orange()
        )

        embed.add_field(
            name="Member",
            value=member.mention,
            inline=False
        )

        embed.add_field(
            name="AutoMod Violations",
            value=violations,
            inline=True
        )

        embed.add_field(
            name="Warnings",
            value=f"{warnings}/{settings['max_warnings']}",
            inline=True
        )

        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(WarningEscalation(bot))
