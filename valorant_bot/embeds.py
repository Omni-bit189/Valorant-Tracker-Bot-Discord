from __future__ import annotations

from datetime import datetime, timezone

import discord

from .comments import CommentBook
from .database import LeaderboardRow, TrackedPlayer
from .stats import MatchSummary, PlayerMatchStats, parse_riot_id

COLOR_WIN = discord.Colour.from_rgb(46, 204, 113)
COLOR_LOSS = discord.Colour.from_rgb(231, 76, 60)
COLOR_NEUTRAL = discord.Colour.from_rgb(114, 137, 218)

_RESULT_ICONS = {
    "Win": "✅",
    "Loss": "❌",
    "Draw": "➖",
    "Unknown": "❔",
}

_RANK_MEDALS = {
    1: "🥇",
    2: "🥈",
    3: "🥉",
}


def _icon(result: str) -> str:
    return _RESULT_ICONS.get(result, "❔")


def _score_line(player: PlayerMatchStats) -> str:
    if player.team_score is None or player.enemy_score is None:
        return ""
    return f"{player.team_score}–{player.enemy_score}"


def _result_line(player: PlayerMatchStats) -> str:
    line = f"{_icon(player.result)} **{player.result}**"
    score = _score_line(player)
    if score:
        line += f" {score}"
    return line


def player_value(
    player: PlayerMatchStats,
    *,
    include_profile_link: bool = True,
    comment: str | None = None,
) -> str:
    first = f"{_result_line(player)} • {player.agent}"
    if player.tier:
        first += f" • {player.tier}"

    stats_parts = [f"**{player.kills}/{player.deaths}/{player.assists}** K/D/A"]
    if player.acs is not None:
        stats_parts.append(f"**{player.acs}** ACS")
    if player.adr is not None:
        stats_parts.append(f"**{player.adr}** ADR")
    if player.performance_score is not None:
        stats_parts.append(f"**{player.performance_score}/500** Score")
    if player.kast is not None:
        stats_parts.append(f"**{player.kast:.0f}%** KAST")
    second = " • ".join(stats_parts)

    third_parts = [f"{player.damage_dealt:,} dmg"]
    if player.headshot_pct is not None:
        third_parts.append(f"{player.headshot_pct:.0f}% HS")
    third_parts.append(f"**{player.first_bloods}** First Bloods")
    third_parts.append(f"**{player.first_deaths}** First Deaths")
    third = " • ".join(third_parts)
    if include_profile_link:
        third += f" • [Tracker.gg profile]({player.profile_url})"

    lines = [first, second, third]
    if comment:
        lines.append(f"💬 *{comment}*")
    return "\n".join(lines)


def build_match_embed(
    match: MatchSummary,
    tracked_players: list[TrackedPlayer],
    *,
    comments: CommentBook | None = None,
) -> discord.Embed:
    tracked_keys = {player.riot_key for player in tracked_players}
    participants = [
        player for player in match.players if player.riot_key in tracked_keys
    ]
    results = {player.result for player in participants}

    if results == {"Win"}:
        title = "✅ Match won"
        color = COLOR_WIN
    elif results == {"Loss"}:
        title = "❌ Match lost"
        color = COLOR_LOSS
    elif results == {"Draw"}:
        title = "➖ Match draw"
        color = COLOR_NEUTRAL
    else:
        title = "🎮 Match finished"
        color = COLOR_NEUTRAL

    title += f" — {match.map_name}"
    if participants and len(results) == 1:
        score = _score_line(participants[0])
        if score:
            title += f" ({score})"

    embed = discord.Embed(title=title[:256], url=match.tracker_url, color=color)
    description_parts = [match.queue_name]
    if match.started_at_ts:
        description_parts.append(f"<t:{match.started_at_ts}:R>")
    embed.description = " • ".join(description_parts)

    if not participants:
        embed.add_field(
            name="No tracked players",
            value="No tracked member was found in this match.",
            inline=False,
        )
    tracked_by_key = {player.riot_key: player for player in tracked_players}
    for player in participants:
        comment = None
        if comments is not None:
            tracked = tracked_by_key.get(player.riot_key)
            comment = comments.pick(
                player.performance_score,
                riot_key=player.riot_key,
                discord_user_id=tracked.discord_user_id if tracked else None,
            )
        embed.add_field(
            name=player.riot_id[:256],
            value=player_value(player, comment=comment)[:1024],
            inline=False,
        )

    embed.set_footer(text="Match data: HenrikDev Valorant API • Open in tracker.gg")
    if match.started_at_ts:
        embed.timestamp = datetime.fromtimestamp(match.started_at_ts, tz=timezone.utc)
    return embed


def build_recent_embed(
    tracked: TrackedPlayer, matches: list[MatchSummary]
) -> discord.Embed:
    riot = parse_riot_id(tracked.riot_id)
    embed = discord.Embed(
        title=f"Recent games — {riot.display}"[:256],
        url=riot.tracker_url,
        color=COLOR_NEUTRAL,
    )
    if not matches:
        embed.description = "No recent completed games found for this player."
        embed.set_footer(text="Match data: HenrikDev Valorant API")
        return embed

    embed.description = (
        f"{tracked.region.upper()} • {tracked.platform.title()} • "
        f"latest {len(matches)} completed game(s)"
    )

    for match in matches[:10]:
        player = next(
            (item for item in match.players if item.riot_key == tracked.riot_key),
            None,
        )
        if player is None:
            continue

        score = _score_line(player)
        field_name = f"{_icon(player.result)} {match.map_name} • {match.queue_name}"
        if score:
            field_name += f" • {score}"

        parts = [f"**{player.kills}/{player.deaths}/{player.assists}** K/D/A"]
        if player.acs is not None:
            parts.append(f"**{player.acs}** ACS")
        if player.performance_score is not None:
            parts.append(f"**{player.performance_score}/500** Score")
        if player.headshot_pct is not None:
            parts.append(f"{player.headshot_pct:.0f}% HS")
        parts.append(player.agent)

        when = f"<t:{match.started_at_ts}:R> • " if match.started_at_ts else ""
        value = (
            f"{' • '.join(parts)}\n"
            f"{when}[Open on tracker.gg]({match.tracker_url})"
        )
        embed.add_field(name=field_name[:256], value=value[:1024], inline=False)

    embed.set_footer(text="Match data: HenrikDev Valorant API")
    return embed


def build_leaderboard_embed(rows: list[LeaderboardRow], days: int) -> discord.Embed:
    embed = discord.Embed(
        title=f"Server leaderboard — last {days} day(s)",
        color=COLOR_NEUTRAL,
    )
    if not rows:
        embed.description = (
            "No completed games stored for this period yet. "
            "The bot saves games as it polls tracked players."
        )
        return embed

    embed.description = (
        "Competitive games only. Ranked by average Performance Score, then ACS. "
        "Games are saved as the bot polls tracked players."
    )
    for index, row in enumerate(rows[:25], start=1):
        first_line = (
            f"{row.games} games • {row.win_rate:.0f}% win rate • "
            f"K/D {row.kd:.2f}"
        )
        second_parts = []
        if row.average_performance is not None:
            second_parts.append(f"Avg Score {row.average_performance:.0f}")
        if row.acs is not None:
            second_parts.append(f"ACS {row.acs:.0f}")
        if row.adr is not None:
            second_parts.append(f"ADR {row.adr:.0f}")
        if row.headshot_pct is not None:
            second_parts.append(f"HS {row.headshot_pct:.0f}%")
        value = first_line
        if second_parts:
            value += "\n" + " • ".join(second_parts)
        medal = _RANK_MEDALS.get(index)
        field_name = f"{medal + ' ' if medal else ''}#{index} {row.riot_id}"
        embed.add_field(
            name=field_name[:256],
            value=value[:1024],
            inline=False,
        )

    if len(rows) > 25:
        embed.set_footer(text=f"Showing top 25 of {len(rows)} tracked players.")
    else:
        embed.set_footer(text="Match data: HenrikDev Valorant API")
    return embed
