
import os
import discord
from discord.ext import commands
from dotenv import load_dotenv

from database import db

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
PREFIX = os.getenv("PREFIX", "?")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

class Penitent(commands.Bot):

    async def setup_hook(self):
        await db.initialize()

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
    case_insensitive=True
)

@bot.event
async def on_ready():
    print("--------------------------------")
    print(f"PENITENT ONLINE: {bot.user}")
    print(f"BOT ID: {bot.user.id}")
    print(f"PREFIX: {PREFIX}")
    print("--------------------------------")

@bot.command()
async def ping(ctx):
    await ctx.send(f"Pong! `{round(bot.latency * 1000)}ms`")

@bot.command()
async def about(ctx):
    await ctx.send(
        "**PENITENT**\n"
        "Advanced Moderation & Security Bot\n"
        "Version: 1.0.0"
    )

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN is missing.")

bot.run(TOKEN)
