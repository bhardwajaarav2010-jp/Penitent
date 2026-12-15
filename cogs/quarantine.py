
import json
import aiosqlite
import discord

from discord.ext import commands
from config import Config


class Quarantine(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def get_connection(self):
        return await aiosqlite.connect(Config.DATABASE_PATH)

    async def get_quarantine_role(self, guild):
        async with await self.get_connection() as db:
            async with db.execute(
                "SELECT quarantine_role FROM guild_config WHERE guild_id = ?",
                (guild.id,)
            ) as cursor:
                row = await cursor.fetchone()

        if row and row[0]:
            role = guild.get_role(row[0])
            if role:
                return role

        role = discord.utils.get(guild.roles, name="Penitent Quarantine")

        if role is None:
            role = await guild.create_role(
                name="Penitent Quarantine",
                reason="Penitent quarantine role setup"
            )

        async with await self.get_connection() as db:
            await db.execute(
                """
                INSERT INTO guild_config (guild_id, quarantine_role)
                VALUES (?, ?)
                ON CONFLICT(guild_id)
                DO UPDATE SET quarantine_role = excluded.quarantine_role
                """,
                (guild.id, role.id)
            )
            await db.commit()

        return role

    def can_manage_target(self, ctx, member):
        if member.id == ctx.guild.owner_id:
            return False

        if member.id == ctx.author.id:
            return False

        if member.id == self.bot.user.id:
            return False

        if member.top_role >= ctx.author.top_role:
            return False

        if member.top_role >= ctx.guild.me.top_role:
            return False

        return True

    async def save_roles(self, guild_id, member, moderator_id):
        role_ids = [
            role.id
            for role in member.roles
            if role != member.guild.default_role
            and not role.managed
        ]

        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT user_id FROM quarantine_role_backup
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, member.id)
            ) as cursor:
                existing = await cursor.fetchone()

            if existing:
                return False

            await db.execute(
                """
                INSERT INTO quarantine_role_backup
                (guild_id, user_id, role_ids, moderator_id)
                VALUES (?, ?, ?, ?)
                """,
                (
                    guild_id,
                    member.id,
                    json.dumps(role_ids),
                    moderator_id
                )
            )
            await db.commit()

        return True

    async def delete_backup(self, guild_id, user_id):
        async with await self.get_connection() as db:
            await db.execute(
                """
                DELETE FROM quarantine_role_backup
                WHERE guild_id = ? AND user_id = ?
                """,
                (guild_id, user_id)
            )
            await db.commit()

    @commands.command(name="setupquarantine")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def setup_quarantine(self, ctx):
        role = await self.get_quarantine_role(ctx.guild)

        if role >= ctx.guild.me.top_role:
            return await ctx.send(
                "❌ Move the Penitent Quarantine role below the bot's highest role."
            )

        await ctx.send(
            f"✅ Quarantine role configured: {role.mention}\n"
            "Now configure this role's channel permissions manually. "
            "For example, deny View Channel in your normal channels and "
            "allow access to a dedicated quarantine channel."
        )

    @commands.command(name="quarantine")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def quarantine(self, ctx, member: discord.Member, *, reason="No reason provided"):
        if not self.can_manage_target(ctx, member):
            return await ctx.send(
                "❌ You cannot quarantine this member because of role hierarchy or target restrictions."
            )

        quarantine_role = await self.get_quarantine_role(ctx.guild)

        if quarantine_role >= ctx.guild.me.top_role:
            return await ctx.send(
                "❌ Move the quarantine role below the bot's highest role."
            )

        if quarantine_role in member.roles:
            return await ctx.send("❌ This member is already quarantined.")

        saved = await self.save_roles(
            ctx.guild.id,
            member,
            ctx.author.id
        )

        if not saved:
            return await ctx.send(
                "❌ A role backup already exists for this member. "
                "Use `?unquarantine` to restore them first."
            )

        removable_roles = [
            role for role in member.roles
            if role != ctx.guild.default_role
            and not role.managed
            and role < ctx.guild.me.top_role
        ]

        try:
            if removable_roles:
                await member.remove_roles(
                    *removable_roles,
                    reason=f"Quarantined by {ctx.author}: {reason}"
                )

            await member.add_roles(
                quarantine_role,
                reason=f"Quarantined by {ctx.author}: {reason}"
            )

        except discord.HTTPException:
            # Attempt to restore roles if the quarantine operation fails.
            try:
                await member.remove_roles(quarantine_role)
                if removable_roles:
                    await member.add_roles(*removable_roles)
            except discord.HTTPException:
                pass

            await self.delete_backup(ctx.guild.id, member.id)

            return await ctx.send(
                "❌ Quarantine failed. Check the bot's Manage Roles permission "
                "and role hierarchy."
            )

        await ctx.send(
            f"🔒 **Member quarantined**\n"
            f"**Member:** {member.mention}\n"
            f"**Moderator:** {ctx.author.mention}\n"
            f"**Reason:** {reason}\n"
            f"**Roles backed up:** {len(removable_roles)}"
        )

    @commands.command(name="unquarantine")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def unquarantine(self, ctx, member: discord.Member):
        quarantine_role = await self.get_quarantine_role(ctx.guild)

        if quarantine_role not in member.roles:
            return await ctx.send("❌ This member is not quarantined.")

        async with await self.get_connection() as db:
            async with db.execute(
                """
                SELECT role_ids FROM quarantine_role_backup
                WHERE guild_id = ? AND user_id = ?
                """,
                (ctx.guild.id, member.id)
            ) as cursor:
                row = await cursor.fetchone()

        if not row:
            try:
                await member.remove_roles(
                    quarantine_role,
                    reason=f"Unquarantined by {ctx.author}"
                )
            except discord.HTTPException:
                return await ctx.send("❌ Could not remove the quarantine role.")

            return await ctx.send(
                "⚠️ Quarantine role removed, but no role backup was found. "
                "Original roles could not be restored."
            )

        try:
            saved_role_ids = json.loads(row[0])
        except (json.JSONDecodeError, TypeError):
            return await ctx.send(
                "❌ The saved role backup is invalid. No roles were changed."
            )

        roles_to_restore = []

        for role_id in saved_role_ids:
            role = ctx.guild.get_role(role_id)

            if role is None:
                continue

            if role.managed or role == ctx.guild.default_role:
                continue

            if role >= ctx.guild.me.top_role:
                continue

            roles_to_restore.append(role)

        try:
            await member.remove_roles(
                quarantine_role,
                reason=f"Unquarantined by {ctx.author}"
            )

            if roles_to_restore:
                await member.add_roles(
                    *roles_to_restore,
                    reason=f"Role restoration by {ctx.author}"
                )

        except discord.HTTPException:
            return await ctx.send(
                "❌ Role restoration failed. The backup has been preserved. "
                "Check the bot's role permissions and hierarchy, then retry."
            )

        await self.delete_backup(ctx.guild.id, member.id)

        await ctx.send(
            f"🔓 **Member unquarantined**\n"
            f"**Member:** {member.mention}\n"
            f"**Moderator:** {ctx.author.mention}\n"
            f"**Roles restored:** {len(roles_to_restore)}"
        )


async def setup(bot):
    await bot.add_cog(Quarantine(bot))
