import logging
import re
import time
from typing import Dict, Tuple, Set, Optional
import discord
from discord import app_commands, Interaction
from discord.ext import commands, tasks

from Features.interaction_errors import who
from Features.ce_utilities.embed_drafts import drafts
from Features.ce_utilities.embed_edit_rights import SAVE_GRACE_SECONDS, edit_rights
from Features.ce_utilities.embed_channels import channel_refusal
from Features.ce_utilities.embed_switch import EmbedsOff, answer_embeds_off, embeds_off_state
from Features.ce_utilities.helpers.embed_builder_flow import (
    dispatch_builder_interaction,
    editable_kind,
    open_create,
    open_edit,
)
from Features.ce_utilities.helpers.embed_config_loader import EmbedConfigLoader
from storage.settings.embed_rules import EMBED_FEATURES
from Features.ce_utilities.helpers.embed_modal import (
    get_allowed_colors,
    get_allowed_features,
    get_free_color_access,
)
from storage.log import get_logger, log_context, log_performance
from storage.settings.config_manager import get_config
from admin.setup_notice import setup_notice_embed
from Features.error_handler import mark_error_handled
from commands.help.help_content import SUPPORT_LINE

logger = get_logger("CreateEmbed")

# Global embed config loader - initialized on cog load (no db_manager needed)
embed_config: Optional[EmbedConfigLoader] = None


async def is_admin_check(interaction: Interaction) -> bool:
    """
    Return True if the user holds the fleet admin tier: Manage Server or a
    configured Panel Access role - the same tier that opens /admin panel.
    """
    perms = getattr(interaction.user, "guild_permissions", None)
    if interaction.guild is None or perms is None:
        return False
    if perms.manage_guild:
        return True

    guild_config = await get_config(interaction.guild.id)
    user_role_ids = {role.id for role in interaction.user.roles}
    admin_set = set(guild_config.roles["admin_role_ids"])

    return bool(user_role_ids & admin_set)


async def has_embed_access(interaction: Interaction) -> bool:
    """Whether this member may use the embed commands at all.

    Uses dynamic role configuration from guild config. The builder asks again
    on Post, because a role can be taken away while a builder is open.
    """
    if not interaction.guild:
        return False

    # Fleet admin tier: Manage Server or a Panel Access role (checked below).
    if interaction.user.guild_permissions.manage_guild:
        return True

    guild_config = await get_config(interaction.guild.id)
    user_role_ids = {role.id for role in interaction.user.roles}

    if user_role_ids & set(guild_config.roles["admin_role_ids"]):
        return True

    tier_role_ids = set(guild_config.get_all_tier_role_ids())
    if user_role_ids & tier_role_ids:
        return True

    return False


def has_embed_permissions():
    """App command check for embed creation permissions (``has_embed_access``)."""
    return app_commands.check(has_embed_access)


def _parse_message_ref(message_link_or_channel_id: str, message_id: Optional[str]) -> Tuple[int, int]:
    """
    Robustly parse a Discord message link or a pair of channel_id/message_id strings.
    Returns (channel_id, message_id) as integers or raises ValueError.
    """
    if message_id is None:
        link = message_link_or_channel_id.strip()
        pattern = r"(?:https?://)?(?:\w+\.)?discord(?:app)?\.com/channels/(?:@me|\d+)/(\d+)/(\d+)$"
        m = re.search(pattern, link)
        if m:
            return int(m.group(1)), int(m.group(2))
        parts = link.split("/")
        if len(parts) >= 2 and parts[-2].isdigit() and parts[-1].isdigit():
            return int(parts[-2]), int(parts[-1])
        raise ValueError("Invalid message link format.")
    if not message_link_or_channel_id.isdigit() or not message_id.isdigit():
        raise ValueError("Channel ID and Message ID must be numeric.")
    return int(message_link_or_channel_id), int(message_id)


async def _build_colors_embed(guild_id: int, user_roles: Set[int]) -> discord.Embed:
    """
    Build an embed listing allowed colors grouped by color set name (per-guild).
    """
    grouped = await embed_config.get_colors_grouped_by_set(guild_id, user_roles)

    embed = discord.Embed(
        title="Available Colors",
        description="Here are the embed colors you can use based on your roles.",
        color=discord.Color.blurple(),
    )
    for set_name, colors in grouped.items():
        lines = [f"`{name}`: #{code:06X}" for name, code in colors]
        # Discord takes 1024 characters a field: say how many are left out.
        shown = len(lines)
        while len(value := "\n".join(lines[:shown] + (
                [f"and {len(lines) - shown} more in the embed builder"] if shown < len(lines) else [])
        )) > 1024:
            shown -= 1
        embed.add_field(name=set_name, value=value, inline=False)
    embed.set_footer(text="Note: Color usage is restricted by your roles.")

    return embed


def _build_unrestricted_colors_embed() -> discord.Embed:
    """The listing shown when this server has turned on free color access.

    Every member may type any hex in that state, so the listing has to say so.
    """
    embed = discord.Embed(
        title="Available Colors",
        description=(
            "This server lets everyone pick their own embed color, so you can use "
            "**any** color you like.\n\n"
            "Type a hex code in the Color field, for example `#FF0000` or `#5865F2`."
        ),
        color=discord.Color.blurple(),
    )
    embed.set_footer(text="If your roles also come with color palettes, you can pick from those too.")
    return embed


def _build_no_palette_colors_embed() -> discord.Embed:
    """The listing shown when colors are role-restricted and the member has none.

    Strict is the default: with no palette assigned to any of their roles, the
    member gets no color choice at all and their embeds use the server's default
    color. Saying that plainly beats showing an empty list.
    """
    embed = discord.Embed(
        title="Available Colors",
        description=(
            "Embed colors on this server come with your roles, and none of yours "
            "has a color palette yet.\n\n"
            "Your embeds will use the server's default color. If you think you "
            "should have a palette, ask a server admin."
        ),
        color=discord.Color.blurple(),
    )
    embed.set_footer(text="Color palettes are handed out per role by the server admins.")
    return embed


# Only the flags the builder actually honours are listed. Anything not here does
# nothing, so advertising it would be a promise the builder cannot keep.
FEATURE_DESCRIPTIONS = {
    "basic_embed": "Create embeds with a title, description, and color",
    "title_link": "Make the title of your embed a clickable link",
    "author_line": "Add an author line with a small picture above the title",
    "image_field": "Add a thumbnail and a large image to your embed",
    "footer_field": "Add footer text with a small picture to your embed",
    "embed_fields": "Add titled fields to your embed, side by side or stacked",
    "timestamp": "Show the time your embed was created, next to the footer",
    "component_message": "Build Components messages: free text with dividers and containers",
    "component_containers": "Group text in a colored container in a Components message",
    "component_dividers": "Add divider lines and spacing to a Components message",
    "component_images": "Add image galleries and a picture beside text in a Components message",
}


async def _build_features_embed(
    guild_id: int,
    user_roles: Set[int],
    *,
    guild: Optional[discord.Guild] = None,
    viewer: Optional[discord.Member] = None,
) -> discord.Embed:
    """
    Build an embed showing which embed features the member can use.

    Access is decided per feature, not per member: a feature no role was given
    is open to everyone, and a feature that was given to roles belongs only to
    the members holding one. The listing shows all three outcomes so a member
    can tell "everyone gets this" from "you earned this" from "not yours yet".

    guild/viewer are kept on the signature for the caller; they are no longer
    read now that every state has a plain-language line of its own.
    """
    states = await embed_config.describe_feature_access(guild_id, user_roles)

    available_lines = []
    locked_lines = []
    for name in EMBED_FEATURES:
        description = FEATURE_DESCRIPTIONS[name]
        state = states.get(name, "open")
        if state == "open":
            available_lines.append(f"{description} - open to everyone")
        elif state == "granted":
            available_lines.append(f"{description} - unlocked by your roles")
        else:
            locked_lines.append(f"{description} - needs a role you do not have yet")

    embed = discord.Embed(title="Available Features", color=discord.Color.green())

    if available_lines:
        embed.description = "Embed features you can use right now:\n\n" + "\n".join(available_lines)
    else:
        embed.description = "None of the embed features are available to your roles yet."

    if locked_lines:
        embed.add_field(
            name="Not available to you yet",
            value="\n".join(locked_lines),
            inline=False,
        )
        embed.set_footer(text="Upgrade your role to unlock more features!")
    else:
        embed.set_footer(text="You have every embed feature this server offers.")

    return embed


# guild_only: every embed command reads the member's roles and the server's
# config, so the group is registered DM-unavailable like every other member command.
@app_commands.guild_only()
class EmbedGroup(commands.GroupCog, name="embed", description="Create and edit embeds with role-based limits"):
    """
    Group cog providing:
    - /embed create (opens the builder, helpers/embed_builder_flow.py)
    - /embed edit (opens the builder on a posted embed)
    - /embed colors (lists allowed colors)
    - /embed features (lists available features)
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        logger.info("Initializing EmbedGroup cog")
        self.cleanup_cache.start()
        logger.info("EmbedGroup cog initialized successfully")

    def cog_unload(self) -> None:
        logger.info("Unloading EmbedGroup cog")
        self.cleanup_cache.cancel()
        self.bot.remove_listener(dispatch_builder_interaction, "on_interaction")

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """The Embed Settings switch, asked for every ``/embed`` command.

        discord.py runs this before a command's own checks, so while embeds are off
        nothing about tiers, roles or permissions is read or answered (admins included).
        """
        if interaction.guild is not None:
            try:
                state = await embeds_off_state(interaction.guild.id)
            except Exception as e:
                # Only an app command error reaches the handlers that answer the member.
                raise app_commands.AppCommandError(f"Could not read the embed switch: {e!r}") from e
            if state is not None:
                raise EmbedsOff(state)
        return True

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ):
        """Answer an ``/embed`` command refused before it ran: embeds are switched off,
        or the embed-permission check failed.

        Without this the global handler answers a bare "Command Unavailable", which
        on a fresh server is misleading - nothing is wrong, embed access simply has
        not been handed to any role yet.
        """
        if not isinstance(error, app_commands.CheckFailure):
            # The per-command handler below has already logged and answered it.
            return

        mark_error_handled(interaction)
        try:
            if isinstance(error, EmbedsOff):
                await answer_embeds_off(interaction, error.state)
                return
            embed = await setup_notice_embed(
                interaction.guild,
                what="embed access for your roles",
                path="Embed Settings -> Role Tier Mapping",
                viewer=interaction.user if isinstance(interaction.user, discord.Member) else None,
                detail=(
                    "Embed commands are opened up per role. Yours has not been given "
                    "access yet."
                ),
                title="Embed Access Required",
            )
            if interaction.response.is_done():
                await interaction.followup.send(embed=embed, ephemeral=True)
            else:
                await interaction.response.send_message(embed=embed, ephemeral=True)
        except Exception as e:
            logger.debug(f"Could not deliver embed permission notice: {e}")

    @tasks.loop(minutes=10)
    async def cleanup_cache(self):
        """Periodically remove expired embed edit rights.

        The collection's TTL index clears them as well, but TTL runs late; this
        keeps the stored set close to what is actually live. Every read checks
        the expiry itself, so neither is needed for correctness.
        """
        # A failure here must not skip the drafts below: each sweep stands alone.
        try:
            removed = await edit_rights.purge_expired()
        except Exception as e:
            logger.error(f"Could not clean up expired embed edit rights: {e}")
        else:
            if removed:
                logger.info(f"Cleaned up {removed} expired embed edit rights")
        # Unfinished embeds past their day, same reasoning: TTL clears them
        # too, only later, and every read checks the expiry itself.
        try:
            removed = await drafts.purge_expired()
        except Exception as e:
            logger.error(f"Could not clean up expired embed drafts: {e}")
            return
        if removed:
            logger.info(f"Cleaned up {removed} expired embed drafts")

    @cleanup_cache.before_loop
    async def _before_cleanup_cache(self):
        await self.bot.wait_until_ready()

    # /embed create
    @app_commands.command(
        name="create",
        description="Build an embed step by step with a live preview, then post it."
    )
    @has_embed_permissions()
    async def create(self, interaction: discord.Interaction):
        """
        Open the embed builder: one private reply with a live preview, edited in
        place. An unfinished embed is stored, so running this again reopens it.
        """
        with log_context(logger, f"embed_create_command", logging.INFO):
            logger.info(f"Command /embed create invoked by {interaction.user} in guild {interaction.guild_id}")
            user_roles = {role.id for role in interaction.user.roles}
            guild_id = interaction.guild.id

            # Embed Channels (owner ruling 2026-12-29): in a channel members may not use
            # nothing opens. Outside the try below: settings that cannot be read end in
            # the command error handler's answer, as the switch's own check does.
            refusal = await channel_refusal(interaction)
            if refusal is not None:
                await interaction.response.send_message(refusal, ephemeral=True)
                return

            try:
                # The builder makes two kinds of message, each behind its own
                # feature. Guild-keyed: a feature nobody was granted is open to
                # everyone, but once it names roles only those role holders
                # have it. With neither, there is nothing to open.
                allowed_features = await get_allowed_features(guild_id, user_roles)
                if not {"basic_embed", "component_message"} & set(allowed_features):
                    await interaction.response.send_message(
                        "Your role does not have access to embed creation.", ephemeral=True
                    )
                    return

                # False: the builder's storage did not answer and the member
                # was told so; nothing was opened, so nothing is counted.
                if await open_create(interaction):
                    from Features.usage_tracking import record_success
                    record_success(interaction, "embeds", "create_opened")
            except Exception as e:
                logger.error(f"Error opening the embed builder for {who(interaction)}: {e}", exc_info=True)
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        f"❌ An internal error occurred while opening the builder.\n\n{SUPPORT_LINE}",
                        ephemeral=True,
                    )

    # /embed colors
    @app_commands.command(
        name="colors",
        description="List the embed colors you are allowed to use."
    )
    @has_embed_permissions()
    async def colors(self, interaction: discord.Interaction):
        """Display a list of accessible colors based on user roles."""
        with log_context(logger, f"embed_colors_command", logging.INFO):
            user_roles = {role.id for role in interaction.user.roles}
            guild_id = interaction.guild.id

            # Three states, and the listing must match what the builder does:
            # free access on -> any color; off with a palette -> that palette;
            # off without one -> no color choice at all.
            if await get_free_color_access(guild_id):
                embed = _build_unrestricted_colors_embed()
            elif await get_allowed_colors(guild_id, user_roles):
                embed = await _build_colors_embed(guild_id, user_roles)
            else:
                embed = _build_no_palette_colors_embed()
            await interaction.response.send_message(embed=embed, ephemeral=True)

    # /embed features
    @app_commands.command(
        name="features",
        description="List the embed features you can access based on your roles."
    )
    @has_embed_permissions()
    async def features(self, interaction: discord.Interaction):
        """Display available features based on user roles."""
        with log_context(logger, f"embed_features_command", logging.INFO):
            user_roles = {role.id for role in interaction.user.roles}
            guild_id = interaction.guild.id

            embed = await _build_features_embed(
                guild_id, user_roles, guild=interaction.guild, viewer=interaction.user
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)

    # /embed edit
    @app_commands.command(
        name="edit",
        description="Edit an existing bot embed by link or by channel/message IDs."
    )
    @app_commands.describe(
        message_link_or_channel_id="A full message link, or a channel ID if message_id is provided",
        message_id="Message ID (optional if a full message link is provided)"
    )
    async def edit(
            self,
            interaction: discord.Interaction,
            message_link_or_channel_id: str,
            message_id: Optional[str] = None,
    ):
        """
        Edit a bot-authored embed if authorized. Non-admins must be the creator of the embed
        and within the authorization window.
        """
        with log_context(logger, f"embed_edit_command", logging.INFO):
            logger.info(f"Command /embed edit invoked by {interaction.user}")

            try:
                channel_id, parsed_message_id = _parse_message_ref(message_link_or_channel_id, message_id)
            except ValueError:
                await interaction.response.send_message(
                    "❌ That is not a message link. Right-click the message, choose Copy Message "
                    "Link, and paste it here.",
                    ephemeral=True,
                )
                return

            if await is_admin_check(interaction):
                pass
            else:
                now = time.time()
                try:
                    data = await edit_rights.get(parsed_message_id)
                except Exception as e:
                    logger.error(f"Could not read edit rights for embed {parsed_message_id} for {who(interaction)}: {e}", exc_info=True)
                    await interaction.response.send_message(
                        f"❌ Could not check whether you can edit this embed. Please try again.\n\n{SUPPORT_LINE}",
                        ephemeral=True,
                    )
                    return
                if data is None:
                    await interaction.response.send_message(
                        "❌ You can only edit an embed or message you posted with `/embed create` "
                        "in the last hour. An admin can edit it for you.",
                        ephemeral=True,
                    )
                    return

                if str(data.get("user_id")) != str(interaction.user.id):
                    await interaction.response.send_message(
                        "❌ Only the member who posted this, or an admin, can edit it.",
                        ephemeral=True,
                    )
                    return
                expires_at = int(data.get("expires_at") or 0)
                if expires_at <= now:
                    # A builder opened inside the hour may still be saved for
                    # SAVE_GRACE_SECONDS after it. Running the command again is
                    # how a member gets a builder back that a busy channel
                    # pushed away, so inside that grace an edit already under
                    # way is reopened, and the right is left for its Save. A
                    # NEW edit is refused at the hour, as always.
                    in_grace = expires_at + SAVE_GRACE_SECONDS > now
                    under_way = None
                    if in_grace:
                        try:
                            under_way = await drafts.load(
                                interaction.guild.id, interaction.user.id, str(parsed_message_id)
                            )
                        except Exception as e:
                            logger.warning(f"Could not look for an open edit of embed {parsed_message_id}: {e}")
                    if under_way is None:
                        if not in_grace:
                            try:
                                await edit_rights.revoke(parsed_message_id)
                            except Exception as e:
                                logger.warning(f"Could not remove expired edit rights for embed {parsed_message_id}: {e}")
                        await interaction.response.send_message(
                            "❌ Your hour to edit this is over. An admin can still edit it.",
                            ephemeral=True,
                        )
                        return

            try:
                channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
                message = await channel.fetch_message(parsed_message_id)
            except discord.NotFound:
                await interaction.response.send_message("❌ Message or channel not found.", ephemeral=True)
                return
            except discord.Forbidden:
                await interaction.response.send_message("❌ Access to this channel or message is forbidden.",
                                                        ephemeral=True)
                return
            except Exception as e:
                logger.error(f"Fetch error for channel {channel_id} / message {parsed_message_id} for {who(interaction)}: {e}", exc_info=True)
                await interaction.response.send_message(
                    f"❌ Failed to fetch the message.\n\n{SUPPORT_LINE}", ephemeral=True
                )
                return

            # Only TheCodex's own messages: another bot's embed would open the edit
            # modal and then fail on submit, because nobody can edit a message
            # another account posted.
            # Only this server's messages. A message link can name a channel in
            # ANY server the bot is in, and the admin check above is about the
            # server the command was run in: without this, an admin of one
            # server could rewrite the bot's embeds in another.
            if getattr(message.guild, "id", None) != interaction.guild.id:
                await interaction.response.send_message(
                    "❌ That message is not in this server.", ephemeral=True
                )
                return

            if message.author.id != self.bot.user.id or editable_kind(message) is None:
                # A Components message of mine with buttons, pictures or other
                # parts the builder cannot rebuild would lose them on Save, and
                # one larger than the builder can show cannot be opened in it.
                if message.author.id == self.bot.user.id and message.components:
                    await interaction.response.send_message(
                        "❌ That message has parts the builder cannot edit, or is too large for it.",
                        ephemeral=True,
                    )
                    return
                await interaction.response.send_message("❌ This is not a valid bot embed.", ephemeral=True)
                return

            # The builder, loaded with the posted embed. It applies the same
            # gates the create flow applies, on every press.
            try:
                # False: the builder's storage did not answer and the member
                # was told so; nothing was opened, so nothing is counted.
                if await open_edit(interaction, message):
                    from Features.usage_tracking import record_success
                    record_success(interaction, "embeds", "edit_opened")
            except Exception as e:
                logger.error(f"Failed to open the embed builder for an edit by {who(interaction)}: {e}", exc_info=True)
                if not interaction.response.is_done():
                    await interaction.response.send_message(
                        f"❌ Failed to open the embed builder.\n\n{SUPPORT_LINE}", ephemeral=True
                    )

    # Unified error handlers for subcommands. A failed access check is answered
    # once, by cog_app_command_error above; these only cover unexpected errors.
    async def _handle_command_error(self, interaction: discord.Interaction,
                                    error: app_commands.AppCommandError, label: str) -> None:
        if isinstance(error, app_commands.CheckFailure):
            return
        mark_error_handled(interaction)
        try:
            logger.error(f"Unhandled error in {label} for {who(interaction)}: {error}", exc_info=True)
            # Answer after a defer too: the tree handler stays quiet for these
            # commands, so this is the member's only reply.
            message = f"❌ Something went wrong. Please try again later.\n\n{SUPPORT_LINE}"
            if interaction.response.is_done():
                await interaction.followup.send(message, ephemeral=True)
            else:
                await interaction.response.send_message(message, ephemeral=True)
        except discord.errors.NotFound:
            pass
        except Exception as inner_e:
            logger.error(f"Error in {label} error handler for {who(interaction)}: {inner_e}", exc_info=True)

    @create.error
    async def _create_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        await self._handle_command_error(interaction, error, "/embed create")

    @edit.error
    async def _edit_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        await self._handle_command_error(interaction, error, "/embed edit")

    @colors.error
    async def _colors_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        await self._handle_command_error(interaction, error, "/embed colors")

    @features.error
    async def _features_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        await self._handle_command_error(interaction, error, "/embed features")


async def setup(bot: commands.Bot):
    global embed_config

    logger.info("Setting up EmbedGroup cog")

    # Initialize embed config loader (no db_manager needed, uses storage.config_manager)
    embed_config = EmbedConfigLoader()
    logger.info("Embed configuration loader initialized (storage-backed)")

    # Set the config in the modal module
    from Features.ce_utilities.helpers import embed_modal
    embed_modal.set_embed_config(embed_config)
    logger.info("Embed configuration set in modal module")

    await bot.add_cog(EmbedGroup(bot))
    # The builder's buttons are answered from the stored draft by a raw
    # listener, so they keep working after a restart.
    bot.add_listener(dispatch_builder_interaction, "on_interaction")
    logger.info("EmbedGroup cog setup completed")
