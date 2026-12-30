"""Clone Embed - admin message context-menu command.

Right-click a message TheCodex posted that has an embed, or is a Components message,
-> Apps -> "Clone Embed", then pick a destination (this channel, or another one) to re-post it
as a clean bot message. Replaces the old prefix `.embed clone / preview / batch` commands.

Why a context menu instead of a slash command:
  - It only shows on right-click for members with Manage Messages, so it stays
    out of the way of regular users (the reason the old commands were prefix-based
    and hidden from the slash picker).
  - It is for this bot's own messages only (owner, 2026-12-29). Its purpose is a copy
    without the "Original message was deleted" line Discord draws above an embed posted
    from the builder.
  - The clone is posted with ``channel.send()`` rather than as the interaction
    response, so there is no "Username used <command>" attribution line above it -
    a clean copy of just the embed(s).

Context menus take no parameters, so the destination is collected through an
ephemeral picker (a channel select + a "Clone here" button) shown after the
right-click.
"""

from __future__ import annotations

import discord
from discord import app_commands

from storage.log import get_logger
from Features.ce_utilities.embed_switch import (
    answer_embeds_off,
    embeds_off_notice,
    embeds_off_state,
)
from Features.interaction_errors import SupportAwareViewMixin, who
from commands.help.help_content import SUPPORT_LINE

logger = get_logger("CloneEmbed")

NOT_MINE = "I can only clone messages I posted myself."
NOTHING_TO_CLONE = "That message has no embed or Components message to clone."
CLONE_HAS_CONTROLS = (
    "I can only clone embeds and Components messages, not a message with buttons or menus."
)


def _is_components_message(message: discord.Message) -> bool:
    """A Components v2 message. Discord allows no embeds in one, so ``message.embeds`` is
    always empty there."""
    return bool(getattr(getattr(message, "flags", None), "components_v2", False))


def _components_copy(message: discord.Message) -> discord.ui.LayoutView:
    """A fresh view holding every part of a Components message as it was posted."""
    return discord.ui.LayoutView.from_message(message, timeout=None)


def _components_refusal(message: discord.Message) -> str | None:
    """Why this Components message cannot be copied, or None. The builder makes no buttons, so
    one with working buttons is another post of this bot (the Info Board, a guide), whose
    buttons belong to the original."""
    items = list(_components_copy(message).walk_children())
    if not items:
        return NOTHING_TO_CLONE
    if any(item.is_dispatchable()
           or (isinstance(item, discord.ui.Button) and not item.url) for item in items):
        return CLONE_HAS_CONTROLS
    return None


class _CloneDestinationView(SupportAwareViewMixin, discord.ui.View):
    """Ephemeral picker: choose where the cloned message should be posted.

    ``components`` is the source when it is a Components message; its embeds are empty."""

    def __init__(self, embeds: list[discord.Embed], source_message_id: int,
                 components: discord.Message | None = None):
        super().__init__(timeout=120)
        self._embeds = embeds
        self._components = components
        self._source_id = source_message_id
        self._interaction: discord.Interaction | None = None

    async def on_timeout(self) -> None:
        if self._interaction is not None:
            try:
                await self._interaction.edit_original_response(
                    content="Clone timed out - run it again if you still want to copy the message.",
                    view=None,
                )
            except discord.HTTPException:
                pass

    async def _clone_to(self, interaction: discord.Interaction, channel) -> None:
        # Embeds may have been switched off since the picker was opened.
        off = await embeds_off_notice(interaction.guild_id)
        if off is not None:
            await interaction.response.edit_message(content=off, view=None)
            self.stop()
            return
        # The bot must be able to post embeds in the destination...
        bot_perms = channel.permissions_for(interaction.guild.me)
        if not (bot_perms.send_messages and bot_perms.embed_links):
            await interaction.response.edit_message(
                content=f"I don't have permission to post embeds in {channel.mention}.",
                view=None,
            )
            self.stop()
            return
        # ...and the person cloning must be able to write there themselves.
        own_perms = channel.permissions_for(interaction.user)
        if not (own_perms.view_channel and own_perms.send_messages):
            await interaction.response.edit_message(
                content="You can only clone into a channel you can write in yourself.", view=None,
            )
            self.stop()
            return

        try:
            if self._components is not None:
                # Text in a Components message can ping, unlike an embed's. A copy pings nobody.
                await channel.send(view=_components_copy(self._components),
                                   allowed_mentions=discord.AllowedMentions.none())
            else:
                # All embeds in one message, exactly as they appeared on the source.
                await channel.send(embeds=self._embeds)
        except discord.HTTPException as e:
            logger.error(f"Failed to clone a message for {who(interaction)}: {e}", exc_info=True)
            await interaction.response.edit_message(
                content=f"Couldn't clone the message. Please try again.\n\n{SUPPORT_LINE}", view=None,
            )
            self.stop()
            return

        from Features.usage_tracking import record_feature
        record_feature(getattr(interaction, "client", None), interaction.guild_id, "embeds", "clone")
        n = len(self._embeds)
        what = ("the Components message" if self._components is not None
                else f"{n} embed{'s' if n != 1 else ''}")
        logger.info(
            f"{interaction.user} ({interaction.user.id}) cloned {what} from "
            f"message {self._source_id} to channel {channel.id} (guild {interaction.guild_id})"
        )
        await interaction.response.edit_message(
            content=f"Cloned {what} to {channel.mention}.",
            view=None,
        )
        self.stop()

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.text, discord.ChannelType.news],
        placeholder="Clone to another channel...",
        min_values=1,
        max_values=1,
    )
    async def pick_channel(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        channel = interaction.guild.get_channel(select.values[0].id)
        if channel is None:
            await interaction.response.edit_message(
                content="That channel could not be resolved.", view=None,
            )
            self.stop()
            return
        await self._clone_to(interaction, channel)

    @discord.ui.button(label="Clone here", style=discord.ButtonStyle.primary, emoji="📋")
    async def clone_here(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._clone_to(interaction, interaction.channel)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content="Cancelled.", view=None)
        self.stop()


@app_commands.default_permissions(manage_messages=True)
@app_commands.guild_only()
async def clone_embed(interaction: discord.Interaction, message: discord.Message):
    """Ask where to clone, then re-post the target message's embed(s) or Components layout cleanly."""
    off = await embeds_off_state(interaction.guild_id)
    if off is not None:
        await answer_embeds_off(interaction, off)
        return

    if message.author.id != interaction.client.user.id:
        await interaction.response.send_message(NOT_MINE, ephemeral=True)
        return

    components = _is_components_message(message)
    refusal = (_components_refusal(message) if components
               else None if message.embeds else NOTHING_TO_CLONE)
    if refusal is not None:
        await interaction.response.send_message(refusal, ephemeral=True)
        return

    n = len(message.embeds)
    what = "this Components message" if components else f"{n} embed{'s' if n != 1 else ''}"
    view = _CloneDestinationView(
        list(message.embeds), message.id, components=message if components else None)
    await interaction.response.send_message(
        f"Clone {what} - post it in this channel, or pick another below.",
        view=view,
        ephemeral=True,
    )
    from Features.usage_tracking import record_success
    record_success(interaction, "embeds", "clone_opened")
    # Stored so the view can clear itself on timeout.
    view._interaction = interaction


async def setup(bot):
    """Register the message context-menu command on the command tree."""
    bot.tree.add_command(
        app_commands.ContextMenu(name="Clone Embed", callback=clone_embed)
    )
    logger.info("Clone Embed context menu registered")
