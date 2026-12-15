
import discord
from discord.ext import commands
import aiosqlite

from config import Config


class Quarantine(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    async def get_role(self, guild):

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            cursor = await db.execute("""
                SELECT quarantine_role
                FROM guild_config
                WHERE guild_id = ?
            """, (guild.id,))

            result = await cursor.fetchone()

        if result and result[0]:
            return guild.get_role(result[0])

        return discord.utils.get(
            guild.roles,
            name="Penitent Quarantine"
        )

    async def create_role(self, guild):

        role = await self.get_role(guild)

        if role:
            return role

        role = await guild.create_role(
            name="Penitent Quarantine",
            reason="Penitent quarantine setup"
        )

        for channel in guild.channels:
            try:
                await channel.set_permissions(
                    role,
                    view_channel=False
                )

            except discord.Forbidden:
                pass

        return role

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def setupquarantine(self, ctx):

        role = await self.create_role(ctx.guild)

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                INSERT INTO guild_config
                (guild_id, quarantine_role)
                VALUES (?, ?)
                ON CONFLICT(guild_id)
                DO UPDATE SET quarantine_role = excluded.quarantine_role
            """, (ctx.guild.id, role.id))

            await db.commit()

        await ctx.send(
            f"✅ Quarantine role configured: {role.mention}\n"
            "Review channel permissions before using quarantine."
        )

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def quarantine(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided"
    ):

        if member.id in (ctx.author.id, self.bot.user.id, ctx.guild.owner_id):
            return await ctx.send("❌ This member cannot be quarantined.")

        if member.top_role >= ctx.author.top_role and ctx.author.id != ctx.guild.owner_id:
            return await ctx.send("❌ Your role must be higher than the target's.")

        if member.top_role >= ctx.guild.me.top_role:
            return await ctx.send("❌ My role must be higher than the target's.")

        if await self.get_role(ctx.guild) is None:
            return await ctx.send(
                "❌ Run `?setupquarantine` first."
            )

        role = await self.get_role(ctx.guild)

        if role >= ctx.guild.me.top_role:
            return await ctx.send(
                "❌ Move my role above the quarantine role."
            )

        if role in member.roles:
            return await ctx.send(
                "❌ This member is already quarantined."
            )

        await member.add_roles(
            role,
            reason=f"{ctx.author}: {reason}"
        )

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                INSERT OR REPLACE INTO quarantine_records
                (guild_id, user_id, moderator_id, reason)
                VALUES (?, ?, ?, ?)
            """, (
                ctx.guild.id,
                member.id,
                ctx.author.id,
                reason
            ))

            await db.commit()

        await ctx.send(
            f"🔒 **{member}** has been quarantined.\n"
            f"**Reason:** {reason}"
        )

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(manage_roles=True)
    async def unquarantine(
        self,
        ctx,
        member: discord.Member,
        *,
        reason="No reason provided"
    ):

        role = await self.get_role(ctx.guild)

        if role is None:
            return await ctx.send(
                "❌ Quarantine role not configured."
            )

        if role not in member.roles:
            return await ctx.send(
                "❌ This member isn't quarantined."
            )

        if role >= ctx.guild.me.top_role:
            return await ctx.send(
                "❌ Move my role above the quarantine role."
            )

        await member.remove_roles(
            role,
            reason=f"{ctx.author}: {reason}"
        )

        async with aiosqlite.connect(Config.DATABASE_PATH) as db:
            await db.execute("""
                DELETE FROM quarantine_records
                WHERE guild_id = ? AND user_id = ?
            """, (ctx.guild.id, member.id))

            await db.commit()

        await ctx.send(
            f"🔓 **{member}** has been released from quarantine.\n"
            f"**Reason:** {reason}"
        )


async def setup(bot):
    await bot.add_cog(Quarantine(bot))
