
    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def warnings(self, ctx, member: discord.Member):

        records = await db.get_warnings(
            ctx.guild.id, member.id
        )

        if not records:
            return await ctx.send(
                f"✅ {member} has no warnings."
            )

        embed = discord.Embed(
            title=f"Warnings | {member}",
            color=discord.Color.orange()
        )

        for warning_id, moderator_id, reason, created_at in records[:10]:
            embed.add_field(
                name=f"Warning #{warning_id}",
                value=(
                    f"**Reason:** {reason}\n"
                    f"**Moderator:** <@{moderator_id}>\n"
                    f"**Date:** {created_at}"
                ),
                inline=False
            )

        embed.set_footer(
            text=f"Total warnings: {len(records)}"
        )

        await ctx.send(embed=embed)

    @commands.command()
    @commands.guild_only()
    @commands.has_permissions(moderate_members=True)
    async def clearwarnings(self, ctx, member: discord.Member):

        count = await db.clear_warnings(
            ctx.guild.id, member.id
        )

        await ctx.send(
            f"🧹 Cleared **{count}** warnings for {member}."
        )
