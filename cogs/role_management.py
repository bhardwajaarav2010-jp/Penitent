
import asyncio

import discord
from discord.ext import commands


class RoleManagement(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def can_manage_role(self, ctx, role):
        if role.is_default() or role.managed:
            return False

        if role >= ctx.guild.me.top_role:
            return False

        if ctx.author.id != ctx.guild.owner_id:
            if role >= ctx.author.top_role:
                return False

        return True

    async def resolve_member(self, ctx, member):
        if member.guild.id != ctx.guild.id:
            return None
        return member

    @commands.command(name="addrole")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def add_role(
        self,
        ctx,
        member: discord.Member,
        *,
        role: discord.Role
    ):
        if not self.can_manage_role(ctx, role):
            return await ctx.send(
                "❌ I cannot manage that role. Check role hierarchy."
            )

        if role in member.roles:
            return await ctx.send(
                f"{member.mention} already has **{role.name}**."
            )

        try:
            await member.add_roles(
                role,
                reason=f"Role added by {ctx.author}"
            )

            await ctx.send(
                f"✅ Added **{role.name}** to {member.mention}."
            )

        except discord.Forbidden:
            await ctx.send(
                "❌ Discord denied this action. Check my permissions "
                "and role hierarchy."
            )

    @commands.command(name="removerole")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def remove_role(
        self,
        ctx,
        member: discord.Member,
        *,
        role: discord.Role
    ):
        if not self.can_manage_role(ctx, role):
            return await ctx.send(
                "❌ I cannot manage that role. Check role hierarchy."
            )

        if role not in member.roles:
            return await ctx.send(
                f"{member.mention} doesn't have **{role.name}**."
            )

        try:
            await member.remove_roles(
                role,
                reason=f"Role removed by {ctx.author}"
            )

            await ctx.send(
                f"✅ Removed **{role.name}** from {member.mention}."
            )

        except discord.Forbidden:
            await ctx.send(
                "❌ Discord denied this action. Check my permissions "
                "and role hierarchy."
            )

    @commands.command(name="roleinfo")
    @commands.has_permissions(manage_roles=True)
    async def role_info(self, ctx, *, role: discord.Role):
        embed = discord.Embed(
            title=f"Role Information: {role.name}",
            color=role.color if role.color.value else discord.Color.dark_grey()
        )

        embed.add_field(
            name="Role ID",
            value=str(role.id),
            inline=False
        )

        embed.add_field(
            name="Members",
            value=str(len(role.members))
        )

        embed.add_field(
            name="Position",
            value=str(role.position)
        )

        embed.add_field(
            name="Color",
            value=str(role.color)
        )

        embed.add_field(
            name="Mentionable",
            value="Yes" if role.mentionable else "No"
        )

        embed.add_field(
            name="Hoisted",
            value="Yes" if role.hoist else "No"
        )

        embed.add_field(
            name="Managed by integration",
            value="Yes" if role.managed else "No"
        )

        embed.add_field(
            name="Created",
            value=discord.utils.format_dt(role.created_at, style="R"),
            inline=False
        )

        await ctx.send(embed=embed)

    @commands.command(name="createrole")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def create_role(
        self,
        ctx,
        *,
        name: str
    ):
        if not name.strip():
            return await ctx.send("❌ Role name cannot be empty.")

        if len(name) > 100:
            return await ctx.send(
                "❌ Role names cannot exceed 100 characters."
            )

        try:
            role = await ctx.guild.create_role(
                name=name,
                reason=f"Role created by {ctx.author}"
            )

            await ctx.send(
                f"✅ Created role **{role.name}** (`{role.id}`)."
            )

        except discord.Forbidden:
            await ctx.send(
                "❌ I don't have permission to create roles."
            )

    @commands.command(name="deleterole")
    @commands.has_permissions(manage_roles=True)
    @commands.bot_has_permissions(manage_roles=True)
    async def delete_role(
        self,
        ctx,
        *,
        role: discord.Role
    ):
        if not self.can_manage_role(ctx, role):
            return await ctx.send(
                "❌ I cannot delete that role. Check role hierarchy."
            )

        confirmation = await ctx.send(
            f"⚠️ Delete **{role.name}** permanently? "
            "React with ✅ to confirm."
        )

        await confirmation.add_reaction("✅")

        def check(reaction, user):
            return (
                user.id == ctx.author.id
                and reaction.message.id == confirmation.id
                and str(reaction.emoji) == "✅"
            )

        try:
            await self.bot.wait_for(
                "reaction_add",
                timeout=20,
                check=check
            )
        except asyncio.TimeoutError:
            return await confirmation.edit(
                content="⌛ Role deletion cancelled."
            )

        try:
            role_name = role.name

            await role.delete(
                reason=f"Role deleted by {ctx.author}"
            )

            await confirmation.edit(
                content=f"🗑️ Deleted role **{role_name}**."
            )

        except discord.Forbidden:
            await confirmation.edit(
                content="❌ Discord denied the deletion."
            )


async def setup(bot):
    await bot.add_cog(RoleManagement(bot))
