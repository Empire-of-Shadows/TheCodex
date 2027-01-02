"""``/gamertag``: save, look up and post gamertags (owner-approved 2027-01-01).

``manage`` is the private screen in ``manage.py``. ``view`` answers privately with the tags
somebody shares with the asker. ``post`` answers in the channel.
"""
from __future__ import annotations

import re
from typing import Any, Optional

import discord
from discord import app_commands, ui
from discord.ext import commands

from Features.Gamertags.access import (
    answer_switched_off,
    gamertag_settings,
    send_private,
)
from Features.Gamertags.manage import (
    ACCENT,
    NO_MENTIONS,
    NOT_CHECKED,
    USAGE,
    open_manage,
    sharing_text,
    shown,
)
from Features.Gamertags.store import gamertag_store
from Features.interaction_errors import send_unexpected_failure
from Features.usage_tracking import record_success
from storage.log import get_logger
from storage.settings.gamertag_rules import (
    BY_KEY,
    ENTRIES,
    SHARE_EVERYONE,
    tag_share,
    visible_to,
)

logger = get_logger("Gamertags")

#: The one answer for nothing saved, nothing shared with the asker, a member who is not in the
#: server and a bot. A second wording would tell somebody that a hidden tag exists.
NOTHING_TO_SHOW = "There are no gamertags of that member for you to see."
NOTHING_SAVED = "You have no gamertags saved in this server. Add them with `/gamertag manage`."
NOTHING_PUBLIC = (
    "None of your gamertags are shared with everyone in this server, so nothing was posted. "
    "You can post one anyway by picking it in the `tag` option, or share it with everyone under "
    "**Sharing** in `/gamertag manage`."
)
NOT_ONE_OF_YOURS = (
    "That is not one of your saved gamertags, so nothing was posted. Pick one from the list, or "
    "add it with `/gamertag manage`."
)
REMOVE_NOT_YOURS = "Only the member who posted these gamertags can remove them."


def _lines(tags: dict[str, dict], *, own: bool = False) -> str:
    return "\n".join(
        f"- **{BY_KEY[key].label}:** {shown(tag['value'])}"
        + (f" (seen by {sharing_text(tag)})" if own else "")
        for key, tag in tags.items())


def _card(member_id: int, lines: str, *rows: ui.ActionRow,
          timeout: Optional[float] = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=timeout)
    view.add_item(ui.Container(
        ui.TextDisplay(f"**Gamertags of <@{member_id}>**\n{lines}\n{NOT_CHECKED}"), *rows,
        accent_color=ACCENT))
    return view


class RemovePostButton(ui.DynamicItem[ui.Button], template=r"gt:rm:(?P<owner>[0-9]+)"):
    """Remove on a posted card. The id holds who posted it, so the button still works after a
    restart. It works while the feature is switched off too: it only takes something away."""

    def __init__(self, owner_id: int):
        super().__init__(ui.Button(label="Remove", style=discord.ButtonStyle.secondary,
                                   custom_id=f"gt:rm:{owner_id}"))
        self.owner_id = owner_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Item[Any],
                             match: re.Match[str], /) -> "RemovePostButton":
        return cls(int(match["owner"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        # discord.py only logs what a dynamic item raises, so the member is told here.
        try:
            if interaction.user.id != self.owner_id:
                await send_private(interaction, REMOVE_NOT_YOURS)
                return
            await interaction.response.defer()
            # Through the press itself, which needs no permission in the channel.
            try:
                await interaction.delete_original_response()
            except discord.NotFound:
                return
            record_success(interaction, USAGE, "post_removed")
        except Exception as e:
            await send_unexpected_failure(interaction, e, "the Remove button of a gamertag post")


async def view_gamertags(interaction: discord.Interaction, member: Any) -> None:
    """Answer ``/gamertag view``, always privately, so it can be deferred before the reads."""
    await interaction.response.defer(ephemeral=True, thinking=True)
    settings = await gamertag_settings(interaction.guild_id)
    if not settings.get("enabled", False):
        await answer_switched_off(interaction, settings)
        return
    own = member.id == interaction.user.id
    tags = await gamertag_store().tags(interaction.guild_id, member.id)
    if not own:
        # Discord answers the option with a Member only for somebody who is in the server.
        here = isinstance(member, discord.Member) and not member.bot
        tags = {key: tag for key, tag in tags.items()
                if here and visible_to(tag, interaction.user.id)}
    if not tags:
        await send_private(interaction, NOTHING_SAVED if own else NOTHING_TO_SHOW)
        return
    await interaction.followup.send(
        view=_card(member.id, _lines(tags, own=own)), ephemeral=True,
        allowed_mentions=NO_MENTIONS)
    record_success(interaction, USAGE, "view")


def _named(tags: dict[str, dict], typed: str) -> Optional[str]:
    """The key of the member's own saved tag the option names: a pick from the list sends the
    key, and a platform typed out in full counts too."""
    wanted = typed.strip().casefold()
    return next((key for key in tags
                 if wanted in (key, BY_KEY[key].label.casefold())), None)


async def post_gamertags(interaction: discord.Interaction, tag: Optional[str]) -> None:
    """Answer ``/gamertag post``: in the channel once it is sure what may be shown there, and
    privately for everything else. Never deferred: a public defer would make every refusal
    public, and a private one the post private."""
    settings = await gamertag_settings(interaction.guild_id)
    if not settings.get("enabled", False):
        await answer_switched_off(interaction, settings)
        return
    member_id = interaction.user.id
    tags = await gamertag_store().tags(interaction.guild_id, member_id)
    if not tags:
        await send_private(interaction, NOTHING_SAVED)
        return
    if tag is not None:
        key = _named(tags, tag)
        if key is None:
            await send_private(interaction, NOT_ONE_OF_YOURS)
            return
        posted = {key: tags[key]}
    else:
        posted = {key: saved for key, saved in tags.items()
                  if tag_share(saved) == SHARE_EVERYONE}
        if not posted:
            await send_private(interaction, NOTHING_PUBLIC)
            return
    await interaction.response.send_message(
        view=_card(member_id, _lines(posted), ui.ActionRow(RemovePostButton(member_id))),
        allowed_mentions=NO_MENTIONS)
    record_success(interaction, USAGE, "tags_posted")


async def own_tag_choices(interaction: discord.Interaction,
                          current: str) -> list[app_commands.Choice[str]]:
    """The asker's own saved tags, and nobody else's. Seen by the asker alone."""
    try:
        if not (await gamertag_settings(interaction.guild_id)).get("enabled", False):
            return []
        tags = await gamertag_store().tags(interaction.guild_id, interaction.user.id)
    except Exception as e:
        # A list cannot carry an error; the command itself says it when it is run.
        logger.warning(f"The gamertag list could not be read ({type(e).__name__})")
        return []
    typed = current.strip().casefold()
    return [app_commands.Choice(
                name=f"{entry.label} (seen by {sharing_text(tags[entry.key])})", value=entry.key)
            for entry in ENTRIES if entry.key in tags and typed in entry.label.casefold()]


@app_commands.guild_only()
class GamertagCog(commands.GroupCog, name="gamertag",
                  description="Save your gamertags and choose who sees them"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    async def cog_load(self) -> None:
        self.bot.add_dynamic_items(RemovePostButton)

    async def cog_unload(self) -> None:
        self.bot.remove_dynamic_items(RemovePostButton)

    @app_commands.command(name="manage",
                          description="Add, change, remove and share your gamertags")
    async def manage(self, interaction: discord.Interaction):
        await open_manage(interaction)

    # A User, not a Member: for somebody who left, a Member option answers with an error of its
    # own, which would tell them apart from a member with nothing to show.
    @app_commands.command(name="view", description="See the gamertags a member shares with you")
    @app_commands.describe(member="Whose gamertags you want to see")
    async def view(self, interaction: discord.Interaction, member: discord.User):
        await view_gamertags(interaction, member)

    @app_commands.command(name="post", description="Post your gamertags in this channel")
    @app_commands.describe(
        tag="One of your gamertags. Leave it out to post the ones everyone in this server can see")
    async def post(self, interaction: discord.Interaction, tag: Optional[str] = None):
        await post_gamertags(interaction, tag)

    @post.autocomplete("tag")
    async def post_tag(self, interaction: discord.Interaction, current: str):
        return await own_tag_choices(interaction, current)


async def setup(bot: commands.Bot):
    await bot.add_cog(GamertagCog(bot))
