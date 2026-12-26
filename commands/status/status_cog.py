"""Bot presence admin commands.

Slash command group `/status` scoped to a single admin guild. Lets the bot
operator set the live presence and store named presets to switch between.
"""

import os

import discord
from discord import app_commands
from discord.ext import commands

from startup.bot import bot
from storage.log import get_logger
from Features.interaction_errors import SupportAwareLayoutView, SupportAwareModalMixin

logger = get_logger("StatusAdmin")

# The guild that owns the /status admin commands. Single source of truth shared
# with Codex.py's guild command sync, so the commands are always defined for
# exactly the guild they are synced to. Unset (0) disables the tool (setup()
# skips registering the cog).
#
# Read at import time on purpose: the group below is a class attribute, so its
# guild_ids must be known before the class body executes.
from startup.owner_guild import get_owner_guild_id

STATUS_ADMIN_GUILD_ID = get_owner_guild_id()

# Discord caps activity name at 128 chars.
MAX_NAME_LEN = 128
MAX_URL_LEN = 256
MAX_PRESET_NAME_LEN = 64
MAX_PRESETS_IN_SELECT = 25  # Discord select option cap.

ACTIVITY_TYPES: dict[str, discord.ActivityType | str] = {
    "playing": discord.ActivityType.playing,
    "watching": discord.ActivityType.watching,
    "listening": discord.ActivityType.listening,
    "competing": discord.ActivityType.competing,
    "streaming": "streaming",
    "custom": "custom",
}


def _build_activity(activity_type: str, name: str, url: str | None) -> discord.BaseActivity:
    if activity_type == "streaming":
        return discord.Streaming(name=name, url=url or "https://twitch.tv/")
    if activity_type == "custom":
        return discord.CustomActivity(name=name)
    return discord.Activity(type=ACTIVITY_TYPES[activity_type], name=name)


def _remember_activity(activity) -> None:
    """Keep the activity /status applied, so a gateway reconnect can restore it.

    The reconnect path in Codex.py re-sends the presence; without this it sent
    none and wiped whatever /status had set.
    """
    bot.status_activity = activity


async def _set_activity(activity) -> None:
    await bot.change_presence(activity=activity)
    _remember_activity(activity)


def _presets_collection():
    return bot.db_manager.get_collection_manager("bot_statuses")


async def _apply_preset(preset: dict) -> None:
    activity = _build_activity(
        preset["activity_type"], preset["name"], preset.get("url")
    )
    await _set_activity(activity)


def _validate_type(value: str) -> str | None:
    atype = value.strip().lower()
    return atype if atype in ACTIVITY_TYPES else None


# ── Modals ──────────────────────────────────────────────────────────────────


class SetStatusModal(SupportAwareModalMixin, discord.ui.Modal, title="Set Bot Status"):
    activity_type = discord.ui.TextInput(
        label="Type",
        placeholder="playing | watching | listening | competing | streaming | custom",
        max_length=16,
        required=True,
    )
    status_text = discord.ui.TextInput(
        label=f"Status text (max {MAX_NAME_LEN})",
        max_length=MAX_NAME_LEN,
        required=True,
    )
    url = discord.ui.TextInput(
        label="URL (streaming only, optional)",
        required=False,
        max_length=MAX_URL_LEN,
    )

    async def on_submit(self, interaction: discord.Interaction):
        atype = _validate_type(self.activity_type.value)
        if atype is None:
            await interaction.response.send_message(
                f"❌ Invalid type. Valid: {', '.join(ACTIVITY_TYPES)}",
                ephemeral=True,
            )
            return

        name = self.status_text.value.strip()
        if not name:
            await interaction.response.send_message("❌ The status text is blank.", ephemeral=True)
            return
        url = self.url.value.strip() or None

        try:
            await _set_activity(_build_activity(atype, name, url))
        except Exception as e:
            logger.error(f"Failed to set status: {e}", exc_info=True)
            await interaction.response.send_message(
                "❌ The status could not be set. The log has the reason.", ephemeral=True
            )
            return

        from Features.usage_tracking import record_success
        record_success(interaction, "admin", "status_set")
        logger.info(f"{interaction.user} set status: {atype}: {name}")
        await interaction.response.send_message(
            f"✅ Status set - **{atype}**: `{name}`", ephemeral=True
        )


class SavePresetModal(SupportAwareModalMixin, discord.ui.Modal, title="Save Status Preset"):
    preset_name = discord.ui.TextInput(
        label="Preset name",
        max_length=MAX_PRESET_NAME_LEN,
        required=True,
    )
    activity_type = discord.ui.TextInput(
        label="Type",
        placeholder="playing | watching | listening | competing | streaming | custom",
        max_length=16,
        required=True,
    )
    status_text = discord.ui.TextInput(
        label=f"Status text (max {MAX_NAME_LEN})",
        max_length=MAX_NAME_LEN,
        required=True,
    )
    url = discord.ui.TextInput(
        label="URL (streaming only, optional)",
        required=False,
        max_length=MAX_URL_LEN,
    )

    def __init__(self, apply_now: bool = False):
        super().__init__()
        self._apply_now = apply_now

    async def on_submit(self, interaction: discord.Interaction):
        atype = _validate_type(self.activity_type.value)
        if atype is None:
            await interaction.response.send_message(
                f"❌ Invalid type. Valid: {', '.join(ACTIVITY_TYPES)}",
                ephemeral=True,
            )
            return

        name = self.status_text.value.strip()
        if not name:
            await interaction.response.send_message("❌ The status text is blank.", ephemeral=True)
            return
        url = self.url.value.strip() or None
        pname = self.preset_name.value.strip()
        if not pname:
            await interaction.response.send_message("❌ The preset name is blank.", ephemeral=True)
            return

        doc = {"preset_name": pname, "activity_type": atype, "name": name, "url": url}

        try:
            await _presets_collection().update_one(
                {"preset_name": pname},
                {"$set": doc},
                upsert=True,
            )
        except Exception as e:
            logger.error(f"Failed to save preset {pname!r}: {e}", exc_info=True)
            await interaction.response.send_message(
                "❌ The preset could not be saved. The log has the reason.", ephemeral=True
            )
            return

        from Features.usage_tracking import record_success
        record_success(interaction, "admin", "status_saved")
        msg = f"✅ Saved preset **{pname}** - {atype}: `{name}`"
        if self._apply_now:
            try:
                await _apply_preset(doc)
                msg += "\n✅ Applied as current status."
            except Exception as e:
                logger.error(f"Failed to apply preset {pname!r}: {e}", exc_info=True)
                msg += "\n⚠️ Saved, but it could not be applied. The log has the reason."

        logger.info(f"{interaction.user} saved preset {pname!r}")
        await interaction.response.send_message(msg, ephemeral=True)


# ── Components V2 list view ─────────────────────────────────────────────────


class PresetSelect(discord.ui.Select):
    def __init__(self, presets: list[dict]):
        options = [
            discord.SelectOption(
                label=p["preset_name"][:100],
                description=f"{p['activity_type']}: {p['name'][:50]}",
                value=p["preset_name"],
            )
            for p in presets[:MAX_PRESETS_IN_SELECT]
        ]
        super().__init__(
            placeholder="Pick a preset…",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        pname = self.values[0]
        preset = await _presets_collection().find_one({"preset_name": pname})
        if not preset:
            await interaction.response.send_message(
                f"❌ Preset `{pname}` no longer exists.", ephemeral=True
            )
            return
        try:
            await _apply_preset(preset)
        except Exception as e:
            logger.error(f"Failed to apply preset {pname!r}: {e}", exc_info=True)
            await interaction.response.send_message(
                "❌ The preset could not be applied. The log has the reason.", ephemeral=True
            )
            return
        await interaction.response.send_message(
            f"✅ Applied **{pname}** - {preset['activity_type']}: `{preset['name']}`",
            ephemeral=True,
        )


class DeletePresetSelect(discord.ui.Select):
    def __init__(self, presets: list[dict], page: int = 1):
        self.page = page
        options = [
            discord.SelectOption(label=p["preset_name"][:100], value=p["preset_name"])
            for p in presets[:MAX_PRESETS_IN_SELECT]
        ]
        super().__init__(
            placeholder="Delete a preset…",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        pname = self.values[0]
        deleted = await _presets_collection().delete_one({"preset_name": pname})
        if deleted:
            # The list is drawn again without it.
            await interaction.response.edit_message(
                view=build_preset_layout(await _load_presets(), self.page)
            )
            await interaction.followup.send(f"🗑️ Deleted preset **{pname}**.", ephemeral=True)
        else:
            await interaction.response.send_message(
                f"❌ Preset `{pname}` not found.", ephemeral=True
            )


async def _load_presets() -> list[dict]:
    return await _presets_collection().find_many({}, sort=[("preset_name", 1)], limit=1000)


def build_preset_layout(presets: list[dict], page: int = 1) -> discord.ui.LayoutView:
    """One page of presets, as many as a menu can offer."""
    total = len(presets)
    pages = max(1, -(-total // MAX_PRESETS_IN_SELECT))
    page = min(max(1, page), pages)
    presets = presets[(page - 1) * MAX_PRESETS_IN_SELECT:page * MAX_PRESETS_IN_SELECT]
    # Support-aware: the preset selects below carry callbacks that can raise.
    layout = SupportAwareLayoutView(timeout=300.0)
    layout.add_item(discord.ui.TextDisplay("## Bot Status Presets"))

    if not presets:
        layout.add_item(discord.ui.TextDisplay("_No presets saved yet. Use `/status save`._"))
        return layout

    summary = "\n".join(
        f"• **{p['preset_name']}** - {p['activity_type']}: `{p['name']}`"
        for p in presets[:MAX_PRESETS_IN_SELECT]
    )
    layout.add_item(discord.ui.TextDisplay(summary))
    layout.add_item(discord.ui.Separator())

    apply_row = discord.ui.ActionRow()
    apply_row.add_item(PresetSelect(presets))
    layout.add_item(apply_row)

    delete_row = discord.ui.ActionRow()
    delete_row.add_item(DeletePresetSelect(presets, page))
    layout.add_item(delete_row)

    if pages > 1:
        layout.add_item(discord.ui.TextDisplay(
            f"_Page {page} of {pages}, {total} presets. Use `/status list page` for another._"
        ))
    return layout


# ── Cog ─────────────────────────────────────────────────────────────────────


def _is_bot_owner():
    """Allow only the bot's owner. Guild scoping keeps /status out of sight; this
    is the actual gate, matching /questionbank (see startup/owner_guild.py)."""
    async def predicate(interaction: discord.Interaction) -> bool:
        return await interaction.client.is_owner(interaction.user)
    return app_commands.check(predicate)


class StatusAdmin(commands.Cog):
    """Admin commands for the bot's Discord presence."""

    status_group = app_commands.Group(
        name="status",
        description="Manage the bot's Discord presence",
        guild_ids=[STATUS_ADMIN_GUILD_ID],
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @status_group.command(name="set", description="Set the bot's current status")
    @_is_bot_owner()
    async def set_cmd(self, interaction: discord.Interaction):
        await interaction.response.send_modal(SetStatusModal())

    @status_group.command(name="save", description="Save a new status preset")
    @_is_bot_owner()
    @app_commands.describe(apply="Apply immediately after saving")
    async def save_cmd(self, interaction: discord.Interaction, apply: bool = False):
        await interaction.response.send_modal(SavePresetModal(apply_now=apply))

    @status_group.command(name="list", description="List saved status presets")
    @_is_bot_owner()
    @app_commands.describe(page="Which page to show, 25 presets each")
    async def list_cmd(self, interaction: discord.Interaction,
                       page: app_commands.Range[int, 1] = 1):
        await interaction.response.send_message(
            view=build_preset_layout(await _load_presets(), page), ephemeral=True
        )

    @status_group.command(name="clear", description="Clear the bot's current activity")
    @_is_bot_owner()
    async def clear_cmd(self, interaction: discord.Interaction):
        await _set_activity(None)
        await interaction.response.send_message("✅ Activity cleared.", ephemeral=True)


async def setup(bot: commands.Bot):
    if not STATUS_ADMIN_GUILD_ID:
        logger.info("OWNER_GUILD_ID unset - /status admin commands disabled")
        return
    await bot.add_cog(StatusAdmin(bot))
    logger.info(f"StatusAdmin cog loaded (guild-scoped to {STATUS_ADMIN_GUILD_ID})")
