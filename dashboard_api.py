
import os
import aiosqlite
import aiohttp
import discord

from flask import Blueprint, jsonify, request, session
from config import Config

dashboard_api = Blueprint("dashboard_api", __name__)

DISCORD_API = "https://discord.com/api/v10"


async def discord_request(url, token):
    headers = {
        "Authorization": f"Bearer {token}"
    }

    async with aiohttp.ClientSession() as http:
        async with http.get(url, headers=headers) as response:
            if response.status != 200:
                return None

            return await response.json()


async def get_user():
    token = session.get("access_token")

    if not token:
        return None

    return await discord_request(
        f"{DISCORD_API}/users/@me",
        token
    )


async def get_member_permissions(guild_id, user_id):
    token = session.get("access_token")

    if not token:
        return None

    member = await discord_request(
        f"{DISCORD_API}/users/@me/guilds/{guild_id}/member",
        token
    )

    if not member:
        return None

    user = member.get("user", {})

    if str(user.get("id")) != str(user_id):
        return None

    permissions = int(member.get("permissions", "0"))

    required = (
        discord.Permissions.manage_guild.flag
        | discord.Permissions.administrator.flag
    )

    if permissions & required:
        return True

    return False


async def get_guild_config(guild_id):
    async with aiosqlite.connect(Config.DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row

        cursor = await db.execute(
            """
            SELECT *
            FROM guild_config
            WHERE guild_id = ?
            """,
            (guild_id,)
        )

        row = await cursor.fetchone()

        return dict(row) if row else None


async def save_guild_config(guild_id, settings):
    allowed = {
        "log_channel",
        "mod_log_channel",
        "security_log_channel",
        "prefix"
    }

    if not settings or not set(settings).issubset(allowed):
        return False

    async with aiosqlite.connect(Config.DATABASE_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO guild_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        for key, value in settings.items():
            if key == "prefix":
                if not isinstance(value, str) or not 1 <= len(value) <= 5:
                    return False
            elif value is not None:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    return False

                if value <= 0:
                    return False

            await db.execute(
                f"UPDATE guild_config SET {key} = ? WHERE guild_id = ?",
                (value, guild_id)
            )

        await db.commit()

    return True


@dashboard_api.get("/api/guild/<int:guild_id>/config")
async def api_get_config(guild_id):
    user = await get_user()

    if not user:
        return jsonify({"error": "Not authenticated"}), 401

    permitted = await get_member_permissions(guild_id, user["id"])

    if permitted is not True:
        return jsonify({"error": "Missing server permissions"}), 403

    config = await get_guild_config(guild_id)

    if not config:
        config = {
            "guild_id": guild_id,
            "log_channel": None,
            "mod_log_channel": None,
            "security_log_channel": None,
            "prefix": "?"
        }

    return jsonify(config)


@dashboard_api.post("/api/guild/<int:guild_id>/config")
async def api_update_config(guild_id):
    user = await get_user()

    if not user:
        return jsonify({"error": "Not authenticated"}), 401

    permitted = await get_member_permissions(guild_id, user["id"])

    if permitted is not True:
        return jsonify({"error": "Missing server permissions"}), 403

    settings = request.get_json(silent=True)

    if not isinstance(settings, dict):
        return jsonify({"error": "Invalid JSON body"}), 400

    success = await save_guild_config(guild_id, settings)

    if not success:
        return jsonify({"error": "Invalid configuration"}), 400

    return jsonify({
        "success": True,
        "message": "Configuration updated."
    })


@dashboard_api.get("/api/guild/<int:guild_id>/automod")
async def api_get_automod(guild_id):
    user = await get_user()

    if not user:
        return jsonify({"error": "Not authenticated"}), 401

    permitted = await get_member_permissions(guild_id, user["id"])

    if permitted is not True:
        return jsonify({"error": "Missing server permissions"}), 403

    async with aiosqlite.connect(Config.DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row

        cursor = await db.execute(
            """
            SELECT *
            FROM automod_config
            WHERE guild_id = ?
            """,
            (guild_id,)
        )

        row = await cursor.fetchone()

    return jsonify(dict(row) if row else {
        "guild_id": guild_id,
        "enabled": 0,
        "anti_spam": 1,
        "anti_links": 0,
        "anti_mentions": 1,
        "max_mentions": 5
    })


@dashboard_api.post("/api/guild/<int:guild_id>/automod")
async def api_update_automod(guild_id):
    user = await get_user()

    if not user:
        return jsonify({"error": "Not authenticated"}), 401

    permitted = await get_member_permissions(guild_id, user["id"])

    if permitted is not True:
        return jsonify({"error": "Missing server permissions"}), 403

    settings = request.get_json(silent=True)

    allowed = {
        "enabled",
        "anti_spam",
        "anti_links",
        "anti_mentions",
        "max_mentions"
    }

    if not isinstance(settings, dict) or not settings:
        return jsonify({"error": "Invalid JSON body"}), 400

    if not set(settings).issubset(allowed):
        return jsonify({"error": "Unknown setting"}), 400

    for key, value in settings.items():
        if key == "max_mentions":
            if not isinstance(value, int) or isinstance(value, bool):
                return jsonify({"error": "Invalid mention limit"}), 400

            if not 1 <= value <= 50:
                return jsonify({"error": "Mention limit must be 1-50"}), 400
        elif value not in (0, 1) or isinstance(value, bool):
            return jsonify({"error": f"Invalid value for {key}"}), 400

    async with aiosqlite.connect(Config.DATABASE_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO automod_config (guild_id) VALUES (?)",
            (guild_id,)
        )

        for key, value in settings.items():
            await db.execute(
                f"UPDATE automod_config SET {key} = ? WHERE guild_id = ?",
                (value, guild_id)
            )

        await db.commit()

    return jsonify({
        "success": True,
        "message": "AutoMod configuration updated."
    })
