from __future__ import annotations

from discord import app_commands

from bot import ValorantTrackerBot
from valorant_bot.cogs.tracker import TrackerCog
from valorant_bot.config import Settings


def _track_group() -> app_commands.Group:
    group = getattr(TrackerCog, "track", None)
    if isinstance(group, app_commands.Group):
        return group
    for command in getattr(TrackerCog, "__cog_app_commands__", []):
        if isinstance(command, app_commands.Group):
            return command
    raise AssertionError("No /track group found on TrackerCog")


def test_track_group_exposes_expected_commands():
    group = _track_group()
    assert group.name == "track"
    assert group.guild_only is True
    assert {command.name for command in group.commands} == {
        "add",
        "edit",
        "modes",
        "remove",
        "channel",
        "list",
        "matches",
        "leaderboard",
        "status",
        "comments",
    }
    comments = group.get_command("comments")
    assert isinstance(comments, app_commands.Group)
    assert {command.name for command in comments.commands} == {
        "thresholds",
        "add",
        "remove",
    }


async def test_cog_registers_the_track_group_on_the_command_tree(tmp_path):
    settings = Settings(
        discord_token="test-token",
        henrik_api_key="test-key",
        database_path=tmp_path / "bot.db",
    )
    client = ValorantTrackerBot(settings)
    cog = TrackerCog(client, client.db, client.service, settings)
    try:
        await client.add_cog(cog)
        group = client.tree.get_command("track")
        assert isinstance(group, app_commands.Group)
        assert group.guild_only is True
        for name in [
            "add",
            "edit",
            "modes",
            "remove",
            "channel",
            "list",
            "matches",
            "leaderboard",
            "status",
            "comments",
        ]:
            assert group.get_command(name) is not None

        add_command = group.get_command("add")
        assert add_command is not None
        assert [option.name for option in add_command.parameters] == [
            "riot_id",
            "member",
            "region",
            "platform",
        ]
        assert add_command.parameters[0].required is True

        edit_command = group.get_command("edit")
        assert edit_command is not None
        assert [option.name for option in edit_command.parameters] == [
            "player",
            "new_riot_id",
            "member",
            "region",
            "platform",
            "clear_member",
        ]
        assert edit_command.parameters[0].required is True
    finally:
        await client.remove_cog(cog.__cog_name__)
        await client.close()
