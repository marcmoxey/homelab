"""Discord bot: /status and /start for friends. It never touches Docker; it asks the manager."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import aiohttp

log = logging.getLogger("gamebot.bot")

ICONS = {"online": "🟢", "starting": "🟡", "stopping": "🟠", "asleep": "💤", "unknown": "🔴", "missing": "⚫"}


class ManagerError(Exception):
    pass


class ManagerClient:
    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {token}"}
        self._session: aiohttp.ClientSession | None = None

    async def _s(self) -> aiohttp.ClientSession:
        if self._session is None:
            self._session = aiohttp.ClientSession(headers=self.headers, timeout=aiohttp.ClientTimeout(total=90))
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def _json(self, method: str, path: str):
        s = await self._s()
        try:
            async with s.request(method, self.base_url + path) as r:
                body = await r.json(content_type=None)
                if r.status >= 400:
                    raise ManagerError(body.get("error", f"HTTP {r.status}") if isinstance(body, dict) else r.status)
                return body
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise ManagerError(f"manager unreachable: {e or 'timeout'}") from None

    async def servers(self) -> list[dict]:
        return await self._json("GET", "/servers")

    async def server(self, name: str) -> dict:
        return await self._json("GET", f"/servers/{name}")

    async def start(self, name: str) -> str:
        return (await self._json("POST", f"/servers/{name}/start?source=discord"))["result"]

    async def wait_online(self, name: str, timeout: float, every: float = 15.0,
                          sleep: Callable[[float], object] = asyncio.sleep) -> dict | None:
        """Poll until the game answers (online), or None after timeout."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            s = await self.server(name)
            if s["status"] == "online":
                return s
            await sleep(every)
        return None


# ---------- pure helpers (tested without Discord) ----------

def format_status(servers: list[dict]) -> str:
    if not servers:
        return "No game servers configured."
    lines = []
    for s in servers:
        icon = ICONS.get(s["status"], "❔")
        detail = s["status"]
        if s["status"] == "online":
            n = s.get("players") or 0
            detail = f"online · {n} player{'s' if n != 1 else ''}"
            if n == 0 and s.get("managed") and s.get("idle_seconds") is not None:
                left = max(0, s["idle_minutes"] - s["idle_seconds"] // 60)
                detail += f" · sleeps in ~{left} min if nobody joins"
        elif s["status"] == "asleep":
            detail = "asleep · `/start " + s["name"] + "` to wake it"
        lines.append(f"{icon} **{s['title']}** — {detail}")
    return "\n".join(lines)


def is_allowed(role_ids: list[int], allowed_role_id: int) -> bool:
    return allowed_role_id in role_ids


@dataclass
class Cooldown:
    seconds: float
    clock: Callable[[], float] = time.monotonic
    last: dict[int, float] = field(default_factory=dict)

    def remaining(self, user_id: int) -> float:
        """0 if the user may go now (and records it); otherwise seconds left."""
        now = self.clock()
        prev = self.last.get(user_id)
        if prev is not None and now - prev < self.seconds:
            return self.seconds - (now - prev)
        self.last[user_id] = now
        return 0.0


def ready_ping(mode: str, role_id: int) -> str:
    """Who the "server is up" message pings: everyone, the gamer role, or nobody."""
    if mode == "everyone":
        return "@everyone "
    if mode == "role":
        return f"<@&{role_id}> "
    if mode == "none":
        return ""
    raise ValueError(f"READY_MENTION must be everyone, role or none (got {mode!r})")


def ready_text(ready: dict, ping: str) -> str:
    join = f" Join: `{ready['join']}`" if ready.get("join") else ""
    return f"{ping}✅ **{ready['title']}** is up!{join}"


# ---------- the Discord side ----------

@dataclass(frozen=True)
class BotConfig:
    token: str
    guild_id: int
    allowed_role_id: int
    manager_url: str
    manager_token: str
    cooldown_seconds: float = 60.0
    ready_timeout_seconds: float = 600.0
    ready_mention: str = "everyone"           # everyone | role | none


def run_bot(cfg: BotConfig) -> None:
    import discord
    from discord import app_commands

    manager = ManagerClient(cfg.manager_url, cfg.manager_token)
    cooldown = Cooldown(cfg.cooldown_seconds)
    guild = discord.Object(id=cfg.guild_id)
    waiting: set[str] = set()                 # games someone is already waiting on
    ready_prefix = ready_ping(cfg.ready_mention, cfg.allowed_role_id)
    # Only the "is up" message may ping; every other message stays silent.
    ready_mentions = discord.AllowedMentions(everyone=cfg.ready_mention == "everyone",
                                             roles=cfg.ready_mention == "role", users=False)

    class MyClient(discord.Client):
        def __init__(self, *, intents: discord.Intents):
            super().__init__(intents=intents)
            # The tree holds our slash commands; sync() uploads them to Discord.
            self.tree = app_commands.CommandTree(self)

        async def setup_hook(self):
            # Runs once at startup (on_ready can run again on every reconnect).
            # Copy the commands to our one server so they show up instantly, then upload them.
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            log.info("synced %d command(s) to guild %s", len(synced), cfg.guild_id)

        async def close(self):
            await manager.close()
            await super().close()

    # Default intents only: slash commands arrive as interactions, no message content needed.
    bot = MyClient(intents=discord.Intents.default())
    bot.allowed_mentions = discord.AllowedMentions.none()   # nothing pings unless a message opts in

    @bot.event
    async def on_ready():
        print(f"Logged in as {bot.user} (ID: {bot.user.id})")
        print("------")

    @bot.tree.command(name="ping", description="Check the bot is alive")
    async def ping(interaction: discord.Interaction) -> None:
        await interaction.response.send_message("pong")

    def member_roles(interaction: discord.Interaction) -> list[int]:
        user = interaction.user
        return [r.id for r in getattr(user, "roles", [])]

    @bot.tree.command(name="status", description="Which game servers are up, asleep, and who's on")
    async def status(interaction: discord.Interaction) -> None:
        try:
            text = format_status(await manager.servers())
        except ManagerError as e:
            log.warning("status: %s", e)
            text = "⚠️ Can't reach the server manager right now. Try again in a few minutes."
        await interaction.response.send_message(text)

    async def game_autocomplete(interaction: discord.Interaction, current: str):
        try:
            servers = await manager.servers()
        except ManagerError:
            return []
        return [app_commands.Choice(name=s["title"][:100], value=s["name"])
                for s in servers if current.lower() in (s["name"] + s["title"]).lower()][:25]

    @bot.tree.command(name="start", description="Wake up a game server")
    @app_commands.describe(game="Which game")
    @app_commands.autocomplete(game=game_autocomplete)
    async def start(interaction: discord.Interaction, game: str) -> None:
        if interaction.guild_id != cfg.guild_id:
            await interaction.response.send_message("This only works in the homelab server.", ephemeral=True)
            return
        if not is_allowed(member_roles(interaction), cfg.allowed_role_id):
            await interaction.response.send_message("You need the gamer role to start servers.", ephemeral=True)
            return
        try:
            info = await manager.server(game)
        except ManagerError:
            await interaction.response.send_message(f"I don't know a game called `{game}`. Try `/status`.",
                                                    ephemeral=True)
            return
        if info["status"] == "online":
            join = f" Join: `{info['join']}`" if info.get("join") else ""
            await interaction.response.send_message(f"🟢 **{info['title']}** is already up.{join}")
            return
        if game in waiting or info["status"] in ("starting", "stopping"):
            await interaction.response.send_message(
                f"🟡 **{info['title']}** is already {info['status']}. I'll post when it's ready.", ephemeral=True)
            return
        left = cooldown.remaining(interaction.user.id)
        if left:
            await interaction.response.send_message(f"Slow down — try again in {int(left) + 1}s.", ephemeral=True)
            return

        await interaction.response.send_message(f"🟡 Starting **{info['title']}**… usually 1–3 min.")
        waiting.add(game)
        try:
            result = await manager.start(game)
            log.info("%s asked to start %s: %s", interaction.user, game, result)
            if result == "busy":
                await interaction.followup.send(f"🟠 **{info['title']}** is shutting down right now. "
                                                "Try `/start` again in a minute.")
                return
            ready = await manager.wait_online(game, cfg.ready_timeout_seconds)
            if ready:
                await interaction.followup.send(ready_text(ready, ready_prefix), allowed_mentions=ready_mentions)
            else:
                await interaction.followup.send(
                    f"⚠️ **{info['title']}** is taking longer than usual. Try `/status` in a few minutes.")
        except ManagerError as e:
            log.warning("start %s: %s", game, e)
            await interaction.followup.send(f"⚠️ Couldn't start **{info['title']}**. Marc will take a look.")
        finally:
            waiting.discard(game)

    bot.run(cfg.token, log_handler=None)
