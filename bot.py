
import os
import traceback
import discord
from discord.ext import commands
from dotenv import load_dotenv

import database
from config import Config

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
PREFIX = os.getenv("PREFIX", "?")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

class Penitent(commands.Bot):

    async def setup_hook(self):
        await database.initialize()

        if os.getenv("DASHBOARD_ENABLED", "false").lower() == "true":
            try:
                import dashboard
                dashboard.start_in_thread()
            except Exception as error:
                print(f"[DASHBOARD] Failed to start: {error}")

        for filename in os.listdir("./cogs"):
            if filename.endswith(".py") and not filename.startswith("_"):
                extension = f"cogs.{filename[:-3]}"

                try:
                    await self.load_extension(extension)
                    print(f"[COG] Loaded {extension}")
                except Exception as error:
                    print(f"[COG] Failed {extension}: {error}")

bot = Penitent(
    command_prefix=PREFIX,
    intents=intents,
    case_insensitive=True,
    help_command=None  # cogs/help.py provides the help command
)

@bot.event
async def on_ready():
    print("--------------------------------")
    print(f"PENITENT ONLINE: {bot.user}")
    print(f"BOT ID: {bot.user.id}")
    print(f"PREFIX: {PREFIX}")
    print("--------------------------------")

@bot.event
async def on_command_error(ctx, error):
    # Unknown commands and failed permission checks are not bot errors.
    if isinstance(error, (commands.CommandNotFound, commands.CheckFailure)):
        return
    if ctx.command and ctx.command.has_error_handler():
        return
    print(f"[ERROR] command {ctx.command}:")
    traceback.print_exception(type(error), error, error.__traceback__)


@bot.command()
async def ping(ctx):
    await ctx.send(f"Pong! `{round(bot.latency * 1000)}ms`")

@bot.command()
async def about(ctx):
    await ctx.send(
        "**PENITENT**\n"
        "Advanced Moderation & Security Bot\n"
        f"Version: {Config.VERSION}"
    )

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")

bot.run(TOKEN)
