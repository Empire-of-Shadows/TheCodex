"""
Help Command System

/help - ephemeral Components v2 panel: one accent-colored container per page
(Section + Thumbnail header, Separator, body text) with a category select for
navigation, a dashboard link, and a close button. Each select interaction
builds a fresh view and edits the original message, matching the admin panel
pattern. Category content lives in help_content.py.

Each page names its crest in help_content.py (a file in the bot-root ``assets/``
directory), sent as an attachment; a page without one falls back to the bot's avatar.
During a holiday the crest is that holiday's version (``assets/holidays/<holiday>/``,
same file name), unless the server switched holiday artwork off: /help and each
category pick ask ``utils/holiday_art.holiday_for_guild`` and hand the answer to the view.
"""

from functools import partial
from pathlib import Path
import secrets
from typing import Any, Awaitable, Callable

import discord
from discord import ui, app_commands
from discord.ext import commands

from storage.log import get_logger
from storage.settings.config_manager import get_config

from commands.help.help_content import (
    CATEGORIES,
    CATEGORY_ORDER,
    DASHBOARD_URL,
    DEFAULT_CATEGORY,
    SUPPORT_INVITE_URL,
    SUPPORT_LINE,
    WIKI_URL,
)
from Features.interaction_errors import SupportAwareViewMixin, who
from utils.assets import art_path, rejected_before_anything_changed
from utils.holiday_art import holiday_for_guild

logger = get_logger("Help")

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"


# Shown under a page whose picture had to be dropped. Discord checks Attach Files even
# on an ephemeral reply, so without it the whole reply would be refused.
MISSING_ATTACH_NOTE = (
    "-# This page's picture is hidden because I am missing the **Attach Files** "
    "permission here. An admin can grant it to my role."
)


def can_attach_files(interaction: discord.Interaction) -> bool:
    """May a reply to this interaction carry a file?

    ``app_permissions`` is what the bot holds where the interaction happened (Discord
    grants Attach Files automatically in DMs). Missing data counts as allowed, which
    is how /help behaved before this check existed.
    """
    perms = getattr(interaction, "app_permissions", None)
    return perms is None or bool(perms.attach_files)


class CodexHelpView(SupportAwareViewMixin, ui.LayoutView):
    """Ephemeral help panel with a category-selector dropdown."""

    def __init__(
        self,
        bot: commands.Bot,
        is_admin: bool,
        current_key: str = DEFAULT_CATEGORY,
        can_attach: bool = True,
        timeout: float = 300.0,
        holiday: str | None = None,
        with_picture: bool = True,
    ):
        super().__init__(timeout=timeout)
        self.bot = bot
        self.is_admin = is_admin
        # The holiday whose crests this server is shown (None = the standard set).
        self.holiday = holiday
        category = CATEGORIES.get(current_key)
        if category is None or (category.admin_only and not is_admin):
            current_key = DEFAULT_CATEGORY
        self.current_key = current_key
        # False when the bot lacks Attach Files here: pictures are dropped.
        self.can_attach = can_attach
        # False once Discord refused this page's picture (send_help_page): it is dropped
        # without the note, because a missing permission is not why.
        self.with_picture = with_picture
        # Files the sender must attach alongside this view (page thumbnail).
        self.files: list[discord.File] = []
        self._populate()

    def _visible_keys(self) -> list[str]:
        return [
            key for key in CATEGORY_ORDER
            if self.is_admin or not CATEGORIES[key].admin_only
        ]

    def _populate(self) -> None:
        category = CATEGORIES[self.current_key]

        # The holiday version when there is one (same file name), else the standard
        # crest. A missing file only costs the page its picture.
        crest = art_path(category.thumbnail, self.holiday) if category.thumbnail else None
        if crest is None and category.thumbnail and (ASSETS_DIR / category.thumbnail).is_file():
            crest = ASSETS_DIR / category.thumbnail
        if crest is not None and self.can_attach and self.with_picture:
            media = f"attachment://{category.thumbnail}"
            self.files = [discord.File(crest, filename=category.thumbnail)]
        else:
            media = str(self.bot.user.display_avatar.url)
            self.files = []

        header = ui.Section(accessory=ui.Thumbnail(media=media))
        header.add_item(ui.TextDisplay(f"# {category.emoji} {category.label}"))
        header.add_item(ui.TextDisplay(category.blurb))

        container = ui.Container()
        container.accent_color = category.accent
        container.add_item(header)
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(category.body))
        if category.thumbnail and not self.can_attach:
            container.add_item(ui.TextDisplay(MISSING_ATTACH_NOTE))
        self.add_item(container)

        nonce = secrets.token_hex(4)
        select = ui.Select(
            custom_id=f"codex:help:category:{nonce}",
            placeholder="Pick a help category...",
            options=[
                discord.SelectOption(
                    label=CATEGORIES[key].label,
                    value=key,
                    description=CATEGORIES[key].description,
                    emoji=CATEGORIES[key].emoji,
                    default=(key == self.current_key),
                )
                for key in self._visible_keys()
            ],
        )
        select.callback = self._on_select
        self.add_item(ui.ActionRow(select))

        dashboard_btn = ui.Button(label="Dashboard", url=DASHBOARD_URL)
        # This bot's own invite, so joining through it gives the member this bot's role.
        support_btn = ui.Button(label="Support Server", url=SUPPORT_INVITE_URL)
        wiki_btn = ui.Button(label="Wiki", url=WIKI_URL)
        close_btn = ui.Button(
            label="Close",
            style=discord.ButtonStyle.secondary,
            custom_id=f"codex:help:close:{nonce}",
        )
        close_btn.callback = self._on_close
        self.add_item(ui.ActionRow(dashboard_btn, wiki_btn, support_btn, close_btn))

    async def _on_select(self, interaction: discord.Interaction) -> None:
        selected = (interaction.data or {}).get("values", [DEFAULT_CATEGORY])[0]
        # Asked again on every pick, never taken from when /help opened: a member who
        # lost panel access since then gets the pages everyone gets.
        is_admin = await has_panel_access(interaction.user)
        build = partial(
            CodexHelpView,
            self.bot,
            is_admin,
            current_key=selected,
            can_attach=can_attach_files(interaction),
            timeout=self.timeout or 300.0,
            holiday=await holiday_for_guild(interaction.guild_id),
        )
        await send_help_page(build, lambda page: interaction.response.edit_message(
            view=page, attachments=page.files
        ))
        self.stop()

    async def _on_close(self, interaction: discord.Interaction) -> None:
        closed = ui.LayoutView()
        closed.add_item(ui.TextDisplay("Help closed. Run /help any time."))
        await interaction.response.edit_message(view=closed, attachments=[])
        self.stop()


async def send_help_page(
    build: Callable[..., CodexHelpView], send: Callable[[CodexHelpView], Awaitable[Any]],
) -> None:
    """Send the page ``build()`` makes, and once more without its picture when Discord
    refuses the send that carries it: any 4xx changed nothing (the rule in
    ``utils/assets.py``). A 5xx, and a refusal of a page with no file, is raised as is."""
    page = build()
    try:
        await send(page)
    except discord.HTTPException as e:
        if not page.files or not rejected_before_anything_changed(e):
            raise
        logger.warning(
            f"Help page {page.current_key} with its picture rejected ({e.status}/{e.code}); "
            "retrying once without it"
        )
        await send(build(with_picture=False))


async def has_panel_access(member) -> bool:
    """The fleet admin tier: Manage Server or a configured Panel Access role.

    The same rule that opens /admin panel, so everyone who can open the panel
    also sees the Admin help page. Fails closed on a config read error - the
    member still gets every non-admin page.
    """
    perms = getattr(member, "guild_permissions", None)
    if perms is not None and perms.manage_guild:
        return True
    guild = getattr(member, "guild", None)
    if guild is None:
        return False
    try:
        config = await get_config(guild.id)
        admin_ids = {int(r) for r in (config.roles.get("admin_role_ids") or [])}
    except Exception as e:
        logger.warning(f"Could not read Panel Access roles for guild {guild.id}: {e}")
        return False
    return bool(admin_ids & {role.id for role in getattr(member, "roles", [])})


class HelpCommands(commands.Cog):
    """Public /help command. Ephemeral, browses categories via dropdown."""

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        logger.info("HelpCommands cog initialized")

    @app_commands.command(name="help", description="\N{BOOKS} View bot commands and documentation")
    @app_commands.guild_only()
    async def help(self, interaction: discord.Interaction):
        try:
            is_admin = await has_panel_access(interaction.user)
            build = partial(
                CodexHelpView,
                self.bot, is_admin, can_attach=can_attach_files(interaction),
                holiday=await holiday_for_guild(interaction.guild_id),
            )
            await send_help_page(build, lambda page: interaction.response.send_message(
                view=page, files=page.files, ephemeral=True
            ))
            logger.info(
                f"Help command invoked by {interaction.user} (Admin: {is_admin})",
                extra={
                    "user_id": str(interaction.user.id),
                    "is_admin": is_admin,
                },
            )
        except Exception as e:
            logger.error(f"Error in help command for {who(interaction)}: {e}", exc_info=True)
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    "An error occurred while loading the help menu. Please try again later."
                    f"\n\n{SUPPORT_LINE}",
                    ephemeral=True,
                )


async def setup(bot: commands.Bot):
    await bot.add_cog(HelpCommands(bot))
    logger.info("HelpCommands cog loaded successfully")
