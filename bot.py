
import os
import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
PREFIX = os.getenv("PREFIX", "?")

intents = discord.Intents.default()
intents.members = True
intents.message_content = True

bot = commands.Bot(
    command_prefix=PREFIX,
    intents=intents,
    case_insensitive=True
)

@bot.event
async def on_ready():
    print("--------------------------------")
    print(f"Penitent is online as {bot.user}")
    print(f"Bot ID: {bot.user.id}")
    print(f"Prefix: {PREFIX}")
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
    raise RuntimeError("DISCORD_TOKEN environment variable is missing.")

bot.run(TOKEN)
