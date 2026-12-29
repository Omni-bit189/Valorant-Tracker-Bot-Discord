from __future__ import annotations

import logging
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ..comments import apply_guild_comments, load_comments
from ..config import Settings
from ..database import Database, DuplicatePlayerError, TrackedPlayer
from ..embeds import (
    build_leaderboard_embed,
    build_match_embed,
    build_recent_embed,
)
from ..modes import GAME_MODES, MODE_LABELS, VALID_MODE_KEYS
from ..provider import (
    AccountNotFoundError,
    ProviderError,
    RateLimitError,
)
from ..service import TrackerService
from ..stats import RiotId, RiotIdError, parse_riot_id

logger = logging.getLogger(__name__)

REGION_CHOICES = [
    app_commands.Choice(name="North America (NA)", value="na"),
    app_commands.Choice(name="Europe (EU)", value="eu"),
    app_commands.Choice(name="Asia-Pacific (AP)", value="ap"),
    app_commands.Choice(name="Korea (KR)", value="kr"),
    app_commands.Choice(name="Brazil (BR)", value="br"),
    app_commands.Choice(name="Latin America (LATAM)", value="latam"),
]
PLATFORM_CHOICES = [
    app_commands.Choice(name="PC", value="pc"),
    app_commands.Choice(name="Console", value="console"),
]


def _require_guild(interaction: discord.Interaction) -> discord.Guild:
    if interaction.guild is None:
        raise app_commands.CheckFailure("This command only works in a server.")
    return interaction.guild


def _require_manager(interaction: discord.Interaction) -> discord.Guild:
    guild = _require_guild(interaction)
    if not interaction.permissions.manage_guild:
        raise app_commands.CheckFailure(
            "You need the Manage Server permission to do that."
        )
    return guild


def _build_mode_embed(allowed: list[str] | None) -> discord.Embed:
    if not allowed:
        status = "Tracking **all game modes**."
    else:
        labels = ", ".join(MODE_LABELS.get(key, key) for key in allowed)
        status = f"Tracking only: **{labels}**."
    return discord.Embed(
        title="Tracked game modes",
        description=(
            f"{status}\n\nPick the modes to track in the menu below. "
            "Keep all modes selected to track every mode. "
            "Changes apply from the next poll."
        ),
        color=discord.Colour.blurple(),
    )


class _ModeSelect(discord.ui.Select):
    def __init__(
        self, cog: "TrackerCog", guild_id: int, allowed: list[str] | None
    ) -> None:
        self.cog = cog
        self.guild_id = guild_id
        options = [
            discord.SelectOption(
                label=mode.label,
                value=mode.key,
                default=allowed is None or mode.key in allowed,
            )
            for mode in GAME_MODES
        ]
        super().__init__(
            placeholder="Choose game modes to track",
            min_values=0,
            max_values=len(options),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction) -> None:
        chosen = list(self.values)
        if not chosen or set(chosen) == set(VALID_MODE_KEYS):
            allowed = None
        else:
            allowed = sorted(chosen)
        self.cog.db.set_allowed_modes(self.guild_id, allowed)
        for option in self.options:
            option.default = allowed is None or option.value in allowed
        view = self.view
        if isinstance(view, _ModeView):
            view.allowed = allowed
        await interaction.response.edit_message(
            embed=_build_mode_embed(allowed), view=view
        )


class _ModeView(discord.ui.View):
    def __init__(
        self, cog: "TrackerCog", guild_id: int, allowed: list[str] | None
    ) -> None:
        super().__init__(timeout=300)
        self.allowed = allowed
        self.add_item(_ModeSelect(cog, guild_id, allowed))


class TrackerCog(commands.Cog):
    track = app_commands.Group(
        name="track",
        description="Track VALORANT games for server members.",
        guild_only=True,
    )
    comments = app_commands.Group(
        name="comments",
        description="Manage match result comments for this server.",
        parent=track,
        default_permissions=discord.Permissions(manage_guild=True),
    )

    def __init__(
        self,
        bot: commands.Bot,
        db: Database,
        service: TrackerService,
        settings: Settings,
    ) -> None:
        self.bot = bot
        self.db = db
        self.service = service
        self.settings = settings
        self._last_poll_at: datetime | None = None
        self._last_poll_error: str | None = None
        self.poll_loop = self._build_poll_loop()

    def _build_poll_loop(self) -> tasks.Loop[None]:
        @tasks.loop(seconds=self.settings.poll_interval_seconds)
        async def poll_loop() -> None:
            await self._poll_cycle()

        @poll_loop.before_loop
        async def before_poll_loop() -> None:
            await self.bot.wait_until_ready()

        return poll_loop

    async def cog_load(self) -> None:
        if not self.poll_loop.is_running():
            self.poll_loop.start()

    async def cog_unload(self) -> None:
        self.poll_loop.cancel()

    async def _poll_cycle(self) -> None:
        try:
            delivered = await self.service.poll_all(self._send_match_announcement)
            if delivered:
                logger.info("Announced %d new match(es).", delivered)
            self._last_poll_error = None
        except Exception as exc:
            self._last_poll_error = str(exc)
            logger.exception("Match polling failed")
        finally:
            self._last_poll_at = datetime.now(timezone.utc)

    async def _send_match_announcement(
        self,
        guild_id: int,
        channel_id: int,
        match,
        tracked_players: list[TrackedPlayer],
    ) -> bool:
        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
                logger.warning(
                    "Could not fetch announcement channel %s in guild %s: %s",
                    channel_id,
                    guild_id,
                    exc,
                )
                return False

        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            logger.warning(
                "Channel %s in guild %s cannot receive match embeds.",
                channel_id,
                guild_id,
            )
            return False

        comments = load_comments(self.settings.comments_file)
        high_threshold, low_threshold = self.db.get_comment_thresholds(guild_id)
        comments = apply_guild_comments(
            comments,
            high_threshold=high_threshold,
            low_threshold=low_threshold,
            player_comments=self.db.list_player_comments(guild_id),
        )
        embed = build_match_embed(match, tracked_players, comments=comments)
        mentions = [
            f"<@{player.discord_user_id}>"
            for player in tracked_players
            if player.discord_user_id
        ]
        content = " ".join(mentions) if mentions else None
        await channel.send(
            content=content,
            embed=embed,
            allowed_mentions=discord.AllowedMentions(users=True),
        )
        return True

    async def cog_app_command_error(
        self,
        interaction: discord.Interaction,
        error: app_commands.AppCommandError,
    ) -> None:
        cause = (
            error.original
            if isinstance(error, app_commands.CommandInvokeError)
            else error
        )
        if isinstance(cause, app_commands.CheckFailure):
            message = str(cause) or "You cannot use this command."
        else:
            logger.error("Slash command failed: %r", cause)
            message = "Something went wrong. Check the bot logs."

        try:
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.HTTPException:
            logger.exception("Could not send a command error message.")

    @track.command(name="add", description="Start tracking a player's VALORANT games.")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        riot_id="Riot ID with tag, for example Player#EU1",
        member="Discord member to mention when this player finishes a game",
        region="Region for this player. Uses DEFAULT_REGION if omitted",
        platform="Platform for this player. Uses DEFAULT_PLATFORM if omitted",
    )
    @app_commands.choices(region=REGION_CHOICES, platform=PLATFORM_CHOICES)
    async def add(
        self,
        interaction: discord.Interaction,
        riot_id: str,
        member: discord.Member | None = None,
        region: app_commands.Choice[str] | None = None,
        platform: app_commands.Choice[str] | None = None,
    ) -> None:
        guild = _require_manager(interaction)
        try:
            riot = parse_riot_id(riot_id)
        except RiotIdError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        chosen_region = region.value if region else self.settings.default_region
        chosen_platform = platform.value if platform else self.settings.default_platform

        if self.db.get_player(guild.id, riot.key) is not None:
            await interaction.response.send_message(
                f"**{riot.display}** is already tracked in this server.",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        try:
            summaries = await self.service.fetch_matches_for_identity(
                riot,
                chosen_region,
                chosen_platform,
                size=self.settings.history_limit,
            )
        except AccountNotFoundError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except RateLimitError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except ProviderError as exc:
            await interaction.followup.send(
                f"Could not check that Riot ID now: {exc}", ephemeral=True
            )
            return

        try:
            tracked = self.db.add_player(
                guild.id,
                riot,
                chosen_region,
                chosen_platform,
                discord_user_id=member.id if member else None,
            )
        except DuplicatePlayerError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return

        self.service.record_history(guild.id, summaries)
        completed_count = sum(1 for match in summaries if match.is_completed)

        lines = [
            f"Now tracking **{tracked.riot_id}** in "
            f"**{chosen_region.upper()}** ({chosen_platform})."
        ]
        if member is not None:
            lines.append(f"Linked to @{member.display_name}.")
        lines.append(
            f"Skipped {completed_count} existing game(s), so old games are not announced."
        )
        if self.db.get_channel(guild.id) is None:
            lines.append("Set an announcement channel with `/track channel`.")
        await interaction.followup.send("\n".join(lines), ephemeral=True)

    @track.command(
        name="edit",
        description="Change the member, region, platform or Riot ID of a tracked player.",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        player="Tracked Riot ID to change, for example Player#EU1",
        new_riot_id="New Riot ID, if the player changed name",
        member="New Discord member to link",
        region="New region",
        platform="New platform",
        clear_member="Remove the linked Discord member",
    )
    @app_commands.choices(region=REGION_CHOICES, platform=PLATFORM_CHOICES)
    async def edit(
        self,
        interaction: discord.Interaction,
        player: str,
        new_riot_id: str | None = None,
        member: discord.Member | None = None,
        region: app_commands.Choice[str] | None = None,
        platform: app_commands.Choice[str] | None = None,
        clear_member: bool = False,
    ) -> None:
        guild = _require_manager(interaction)
        try:
            current_riot = parse_riot_id(player)
        except RiotIdError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        current = self.db.get_player(guild.id, current_riot.key)
        if current is None:
            await interaction.response.send_message(
                f"**{current_riot.display}** is not tracked in this server.",
                ephemeral=True,
            )
            return

        if member is not None and clear_member:
            await interaction.response.send_message(
                "Give `member` or `clear_member`, not both.", ephemeral=True
            )
            return

        new_riot = None
        if new_riot_id is not None:
            try:
                new_riot = parse_riot_id(new_riot_id)
            except RiotIdError as exc:
                await interaction.response.send_message(str(exc), ephemeral=True)
                return

        has_change = any(
            (
                new_riot is not None and new_riot.key != current.riot_key,
                member is not None,
                clear_member,
                region is not None and region.value != current.region,
                platform is not None and platform.value != current.platform,
            )
        )
        if not has_change:
            await interaction.response.send_message(
                "Give at least one change: `new_riot_id`, `member`, "
                "`clear_member`, `region` or `platform`.",
                ephemeral=True,
            )
            return

        if member is not None:
            member_id = member.id
            update_member = True
        elif clear_member:
            member_id = None
            update_member = True
        else:
            member_id = None
            update_member = False

        try:
            updated = self.db.update_player(
                guild.id,
                current.riot_key,
                riot=new_riot,
                region=region.value if region else None,
                platform=platform.value if platform else None,
                discord_user_id=member_id,
                update_member=update_member,
            )
        except DuplicatePlayerError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        if updated is None:
            await interaction.response.send_message(
                "That player is no longer tracked.", ephemeral=True
            )
            return

        lines = [
            f"Updated **{updated.riot_id}** — "
            f"**{updated.region.upper()}** ({updated.platform})."
        ]
        if updated.discord_user_id:
            linked = guild.get_member(updated.discord_user_id)
            label = (
                f"@{linked.display_name}"
                if linked is not None
                else f"user {updated.discord_user_id}"
            )
            lines.append(f"Linked member: {label}.")
        else:
            lines.append("No linked Discord member.")
        if new_riot is not None and new_riot.key != current.riot_key:
            lines.append("Saved stats now follow the new Riot ID.")
        lines.append("The bot uses the new details from the next poll.")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    @track.command(
        name="modes",
        description="Choose which game modes the bot tracks for this server.",
    )
    @app_commands.default_permissions(manage_guild=True)
    async def modes(self, interaction: discord.Interaction) -> None:
        guild = _require_manager(interaction)
        allowed = self.db.get_allowed_modes(guild.id)
        view = _ModeView(self, guild.id, allowed)
        await interaction.response.send_message(
            embed=_build_mode_embed(allowed), view=view, ephemeral=True
        )

    @track.command(name="remove", description="Stop tracking a player in this server.")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(riot_id="Riot ID to remove, for example Player#EU1")
    async def remove(self, interaction: discord.Interaction, riot_id: str) -> None:
        guild = _require_manager(interaction)
        try:
            riot = parse_riot_id(riot_id)
        except RiotIdError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return

        removed = self.db.remove_player(guild.id, riot.key)
        if removed is None:
            await interaction.response.send_message(
                f"**{riot.display}** is not tracked in this server.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"Stopped tracking **{removed.riot_id}**. "
            "Saved game stats stay in the local database.",
            ephemeral=True,
        )

    @track.command(
        name="channel",
        description="Choose where the bot posts finished-game results.",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(channel="Text channel for match results")
    async def set_channel(
        self, interaction: discord.Interaction, channel: discord.TextChannel
    ) -> None:
        guild = _require_manager(interaction)
        if channel.guild.id != guild.id:
            await interaction.response.send_message(
                "Choose a channel in this server.", ephemeral=True
            )
            return

        member = guild.me
        if member is not None:
            permissions = channel.permissions_for(member)
            if not (permissions.send_messages and permissions.embed_links):
                await interaction.response.send_message(
                    f"I need **Send Messages** and **Embed Links** in {channel.mention}.",
                    ephemeral=True,
                )
                return

        self.db.set_channel(guild.id, channel.id)
        await interaction.response.send_message(
            f"Match results will be posted in {channel.mention}.", ephemeral=True
        )

    @track.command(name="list", description="Show players tracked in this server.")
    async def list_players(self, interaction: discord.Interaction) -> None:
        guild = _require_guild(interaction)
        players = self.db.list_players(guild.id)
        if not players:
            await interaction.response.send_message(
                "No players are tracked yet. A server manager can use `/track add`.",
                ephemeral=True,
            )
            return

        lines = []
        for player in players[:40]:
            label = (
                f"**{player.riot_id}** — {player.region.upper()} • "
                f"{player.platform.title()}"
            )
            if player.discord_user_id:
                member = guild.get_member(player.discord_user_id)
                if member is not None:
                    label += f" — @{member.display_name}"
                else:
                    label += f" — linked user {player.discord_user_id}"
            lines.append(label)

        embed = discord.Embed(
            title=f"Tracked players ({len(players)})",
            description="\n".join(lines)[:4096],
            color=discord.Colour.blurple(),
        )
        if len(players) > 40:
            embed.set_footer(text="Showing the first 40 tracked players.")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @comments.command(
        name="thresholds",
        description="View or change the comment score thresholds for this server.",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        high_threshold="Show high comments above this score (0-500)",
        low_threshold="Show low comments below this score (0-500)",
    )
    async def comments_thresholds(
        self,
        interaction: discord.Interaction,
        high_threshold: app_commands.Range[int, 0, 500] | None = None,
        low_threshold: app_commands.Range[int, 0, 500] | None = None,
    ) -> None:
        guild = _require_manager(interaction)
        current_high, current_low = self.db.get_comment_thresholds(guild.id)
        if current_high is None or current_low is None:
            file_book = load_comments(self.settings.comments_file)
            if current_high is None:
                current_high = file_book.high_threshold
            if current_low is None:
                current_low = file_book.low_threshold

        if high_threshold is None and low_threshold is None:
            await interaction.response.send_message(
                f"Comment thresholds: high above **{current_high}**, "
                f"low below **{current_low}**.",
                ephemeral=True,
            )
            return

        self.db.set_comment_thresholds(
            guild.id,
            high_threshold=high_threshold,
            low_threshold=low_threshold,
        )
        updated_high, updated_low = self.db.get_comment_thresholds(guild.id)
        if updated_high is None:
            updated_high = current_high
        if updated_low is None:
            updated_low = current_low
        await interaction.response.send_message(
            f"Comment thresholds updated: high above **{updated_high}**, "
            f"low below **{updated_low}**.",
            ephemeral=True,
        )

    @comments.command(
        name="add",
        description="Add a custom comment for a player in this server.",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        player="Riot ID to add a comment for, for example Player#EU1",
        comment="Comment text to show on match results",
        tier="Show the comment for high or low scores",
    )
    @app_commands.choices(
        tier=[
            app_commands.Choice(name="High score", value="high"),
            app_commands.Choice(name="Low score", value="low"),
        ]
    )
    async def comments_add(
        self,
        interaction: discord.Interaction,
        player: str,
        comment: str,
        tier: app_commands.Choice[str],
    ) -> None:
        guild = _require_manager(interaction)
        try:
            riot = parse_riot_id(player)
        except RiotIdError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        text = comment.strip()
        if not text:
            await interaction.response.send_message(
                "The comment cannot be empty.", ephemeral=True
            )
            return
        self.db.add_player_comment(guild.id, riot.key, tier.value, text)
        await interaction.response.send_message(
            f"Added a {tier.value} comment for **{riot.display}**.",
            ephemeral=True,
        )

    @comments.command(
        name="remove",
        description="Remove custom comments for a player in this server.",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        player="Riot ID to remove comments for, for example Player#EU1",
        tier="Only remove comments from this tier",
        comment="Only remove this exact comment",
    )
    @app_commands.choices(
        tier=[
            app_commands.Choice(name="High score", value="high"),
            app_commands.Choice(name="Low score", value="low"),
        ]
    )
    async def comments_remove(
        self,
        interaction: discord.Interaction,
        player: str,
        tier: app_commands.Choice[str] | None = None,
        comment: str | None = None,
    ) -> None:
        guild = _require_manager(interaction)
        try:
            riot = parse_riot_id(player)
        except RiotIdError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        removed = self.db.remove_player_comments(
            guild.id,
            riot.key,
            tier=tier.value if tier else None,
            comment=comment,
        )
        if removed == 0:
            await interaction.response.send_message(
                f"No matching custom comments found for **{riot.display}**.",
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            f"Removed {removed} custom comment(s) for **{riot.display}**.",
            ephemeral=True,
        )

    @track.command(
        name="matches", description="Show recent VALORANT stats for a tracked player."
    )
    @app_commands.describe(
        player="Tracked Riot ID. Uses your linked player if omitted",
        count="How many games to show (1-10)",
    )
    async def matches(
        self,
        interaction: discord.Interaction,
        player: str | None = None,
        count: app_commands.Range[int, 1, 10] = 5,
    ) -> None:
        guild = _require_guild(interaction)
        players = self.db.list_players(guild.id)
        if not players:
            raise app_commands.CheckFailure(
                "No players are tracked yet. A server manager can use `/track add`."
            )

        tracked: TrackedPlayer | None = None
        if player:
            try:
                riot = parse_riot_id(player)
            except RiotIdError as exc:
                raise app_commands.CheckFailure(str(exc)) from exc
            tracked = self.db.get_player(guild.id, riot.key)
            if tracked is None:
                raise app_commands.CheckFailure(
                    f"**{riot.display}** is not tracked in this server."
                )
        else:
            linked = self.db.list_players_for_discord_user(
                guild.id, interaction.user.id
            )
            if len(linked) == 1:
                tracked = linked[0]
            elif len(linked) > 1:
                raise app_commands.CheckFailure(
                    "You have more than one linked player. "
                    "Give a Riot ID in the `player` option."
                )
            elif len(players) == 1:
                tracked = players[0]
            else:
                raise app_commands.CheckFailure(
                    "Link your Discord user to a tracked player, or give a tracked "
                    "Riot ID in the `player` option."
                )

        await interaction.response.defer(thinking=True)
        try:
            summaries = await self.service.fetch_matches_for_tracked(
                tracked, size=count
            )
        except RateLimitError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except AccountNotFoundError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except ProviderError as exc:
            await interaction.followup.send(
                f"Could not load matches now: {exc}", ephemeral=True
            )
            return

        recent = sorted(
            (match for match in summaries if match.is_completed),
            key=lambda match: (match.started_at_ts, match.match_id),
            reverse=True,
        )[:count]
        self.service.store_matches(guild.id, recent)
        await interaction.followup.send(embed=build_recent_embed(tracked, recent))

    @track.command(
        name="leaderboard", description="Show server stats for tracked players."
    )
    @app_commands.describe(days="Only count games from the last N days (1-365)")
    async def leaderboard(
        self,
        interaction: discord.Interaction,
        days: app_commands.Range[int, 1, 365] = 30,
    ) -> None:
        guild = _require_guild(interaction)
        rows = self.db.get_leaderboard(guild.id, days)
        await interaction.response.send_message(
            embed=build_leaderboard_embed(rows, days)
        )

    @track.command(
        name="status", description="Show bot status and tracking setup for this server."
    )
    async def status(self, interaction: discord.Interaction) -> None:
        guild = _require_guild(interaction)
        players = self.db.list_players(guild.id)
        channel_id = self.db.get_channel(guild.id)
        channel_text = f"<#{channel_id}>" if channel_id else "Not set (use `/track channel`)"
        last_poll = (
            f"<t:{int(self._last_poll_at.timestamp())}:R>"
            if self._last_poll_at is not None
            else "Not yet"
        )

        allowed = self.db.get_allowed_modes(guild.id)
        if allowed:
            modes_text = ", ".join(MODE_LABELS.get(key, key) for key in allowed)
        else:
            modes_text = "All game modes"

        lines = [
            f"**Tracked players:** {len(players)}",
            f"**Tracked modes:** {modes_text}",
            f"**Announcement channel:** {channel_text}",
            f"**Poll interval:** every {self.settings.poll_interval_seconds} seconds",
            f"**Last poll:** {last_poll}",
            "**Data source:** HenrikDev Valorant API (unofficial Riot data)",
        ]
        if self._last_poll_error:
            lines.append(f"**Last poll error:** {self._last_poll_error[:200]}")
        await interaction.response.send_message("\n".join(lines), ephemeral=True)
