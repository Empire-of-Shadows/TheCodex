"""
Greeting Action Registry & Dispatcher

Named action system for greeting message component interactions.
Replaces freeform custom_id strings with a discoverable, multi-guild-safe registry.
"""

import time

from Features.NewMembers.greeting_store import GREETING_RECALLED, read_greeting
from storage.log import get_logger
from storage.settings.publishing import was_recalled
from utils.component_builders import strip_duplicate_suffix

logger = get_logger("GreetingActions")


def _answered(interaction) -> None:
    """Count one greeting button or menu pick once its answer was shown (owner rulings
    2026-12-09): a refusal ("not available", "no rules channel") and an error count nothing.
    The metric is the one the press had before, ``greeting:button``. Two are not counted
    here: ``join_house`` counts ``greeting:house_join`` when the house changed, and
    ``open_manage`` counts ``gamertags:manage_opened``."""
    from Features.usage_tracking import record_success
    record_success(interaction, "greeting", "button")

# ─────────────────────────────────────────────────────────────────────────────
# Action Registry
# ─────────────────────────────────────────────────────────────────────────────

VALID_ACTIONS = {
    "open_guide":      {"description": "Opens the server guide menu",           "params": []},
    "server_info":     {"description": "Shows server statistics",               "params": []},
    "channel_list":    {"description": "Shows channel overview",                "params": []},
    "getting_started": {"description": "Shows getting started tips",            "params": []},
    "suggest":         {"description": "Opens the suggestion submission form",  "params": []},
    "browse_drops":    {"description": "Browse available free gaming drops",    "params": []},
    "server_rules":    {"description": "Shows link to server rules channel",    "params": []},
    "role_info":       {"description": "Shows server roles overview",           "params": []},
    # The one action with a target: the house's role id, in the button's or option's
    # "target" as on the info board and in the guide. TheHost decides and gives the role.
    "house":           {"description": "Asks TheHost to put the clicker in that house, by its rules", "params": ["target"]},
    "gamertags":       {"description": "Opens the member's own gamertags, only they see it", "params": []},
}

_PREFIX = "gr"


# ─────────────────────────────────────────────────────────────────────────────
# Custom ID Encoding / Decoding
# ─────────────────────────────────────────────────────────────────────────────

def takes_target(action: str) -> bool:
    """Whether the action carries a ``target`` (only ``house`` does)."""
    return "target" in VALID_ACTIONS.get(action, {}).get("params", ())


def encode_custom_id(action: str, params: dict | None = None) -> str:
    """Encode an action name into a Discord custom_id string.

    Format: ``gr:<action_name>``, or ``gr:<action_name>:<target>`` for an action that
    takes a target (``gr:house:<role_id>``, from ``params["target"]``).
    """
    if takes_target(action):
        return f"{_PREFIX}:{action}:{(params or {}).get('target') or ''}"
    return f"{_PREFIX}:{action}"


def decode_custom_id(raw: str) -> tuple[str | None, dict]:
    """Decode a custom_id string back into (action_name, params).

    ``params`` is ``{"target": role_id}`` for ``gr:house:<role_id>`` and empty for every
    other action. Returns (None, {}) if the string doesn't match our prefix or names no
    action, for a house with no digits-only target, and for a parameterless action with
    anything after it. A repeat number added by the renderer (``gr:server_info~2``) is
    ignored.
    """
    if not raw.startswith(f"{_PREFIX}:"):
        return None, {}
    rest = strip_duplicate_suffix(raw)[len(_PREFIX) + 1:]
    action, _, target = rest.partition(":")
    if takes_target(action):
        if not target.isdigit():
            return None, {}
        return action, {"target": target}
    if rest not in VALID_ACTIONS:
        return None, {}
    return rest, {}


# ─────────────────────────────────────────────────────────────────────────────
# Handler Functions
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_open_guide(interaction, params: dict):
    from Features.Guide.guide import open_private_guide
    if await open_private_guide(interaction):
        _answered(interaction)


async def _handle_server_info(interaction, params: dict):
    import discord
    guild = interaction.guild
    embed = discord.Embed(
        title=f"{guild.name} Server Information",
        color=discord.Color.blue(),
    )

    if guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    embed.add_field(
        name="Statistics",
        value=(
            f"**Members:** {guild.member_count:,}\n"
            f"**Created:** <t:{int(guild.created_at.timestamp())}:F>\n"
            f"**Server ID:** {guild.id}"
        ),
        inline=False,
    )

    text_channels = len([c for c in guild.channels if isinstance(c, discord.TextChannel)])
    voice_channels = len([c for c in guild.channels if isinstance(c, discord.VoiceChannel)])

    embed.add_field(name="Channels", value=f"**Text:** {text_channels}\n**Voice:** {voice_channels}", inline=True)
    embed.add_field(name="Roles", value=f"**Total:** {len(guild.roles) - 1}", inline=True)

    if guild.premium_tier > 0:
        embed.add_field(
            name="Nitro Boost",
            value=f"**Level {guild.premium_tier}**\n**Boosts:** {guild.premium_subscription_count}",
            inline=True,
        )

    embed.set_footer(text="Welcome to our community!")
    embed.timestamp = discord.utils.utcnow()
    await interaction.response.send_message(embed=embed, ephemeral=True)
    _answered(interaction)


async def _handle_channel_list(interaction, params: dict):
    import discord
    guild = interaction.guild
    embed = discord.Embed(
        title=f"{guild.name} - All Channels",
        color=discord.Color.green(),
    )

    categories = guild.categories
    text_channels = [c for c in guild.text_channels if c.category is None]
    voice_channels = [c for c in guild.voice_channels if c.category is None]

    if categories:
        category_info = []
        for category in categories[:10]:
            category_info.append(f"**{category.name}** ({len(category.channels)} channels)")
        embed.add_field(name="Channel Categories", value="\n".join(category_info) or "None", inline=False)

    if text_channels:
        embed.add_field(name="Uncategorized Text Channels", value=f"{len(text_channels)} channels", inline=True)

    if voice_channels:
        embed.add_field(name="Uncategorized Voice Channels", value=f"{len(voice_channels)} channels", inline=True)

    embed.add_field(
        name="Channel Summary",
        value=(
            f"**Total Categories:** {len(categories)}\n"
            f"**Total Text Channels:** {len([c for c in guild.channels if isinstance(c, discord.TextChannel)])}\n"
            f"**Total Voice Channels:** {len([c for c in guild.channels if isinstance(c, discord.VoiceChannel)])}"
        ),
        inline=False,
    )

    embed.set_footer(text="Explore all our channels!")
    await interaction.response.send_message(embed=embed, ephemeral=True)
    _answered(interaction)


async def _handle_getting_started(interaction, params: dict):
    import discord
    guild = interaction.guild
    embed = discord.Embed(
        title="Getting Started Guide",
        description="Here's how to make the most of your time in our server!",
        color=discord.Color.gold(),
    )

    embed.add_field(
        name="Things to Try",
        value=(
            "- Vote on the daily question and see how others voted with `/question stats`\n"
            "- Browse free Prime Gaming games with `/drop`\n"
            "- See every command with `/help`"
        ),
        inline=False,
    )

    embed.add_field(
        name="Community Features",
        value=(
            "- Share suggestions with `/suggest`\n"
            "- Get help by mentioning our bot\n"
            "- Join voice channels for events\n"
            "- Participate in community discussions"
        ),
        inline=False,
    )

    rules_ch = discord.utils.find(
        lambda c: 'rules' in c.name.lower() and isinstance(c, discord.TextChannel),
        guild.channels,
    )
    rules_mention = f"<#{rules_ch.id}>" if rules_ch else "the rules channel"

    embed.add_field(
        name="Quick Tips",
        value=(
            f"- Read the rules in {rules_mention}\n"
            "- Introduce yourself in chat\n"
            "- Join voice channels when active\n"
            "- Have fun and be respectful!"
        ),
        inline=False,
    )

    embed.set_footer(text="Welcome to the community!")
    await interaction.response.send_message(embed=embed, ephemeral=True)
    _answered(interaction)


async def _handle_suggest(interaction, params: dict):
    from Features.suggestion.suggest import SuggestionModal
    await interaction.response.send_modal(SuggestionModal("Bot Feature"))
    _answered(interaction)


async def _handle_browse_drops(interaction, params: dict):
    from datetime import datetime, timezone

    cog = interaction.client.get_cog("PrimeDrops")
    if cog is None or cog.collection_manager is None:
        await interaction.response.send_message("Drops feature is not currently available.", ephemeral=True)
        return

    try:
        now = datetime.now(timezone.utc)
        drops = await cog.collection_manager.find_many(
            {"$or": [
                # ``expires`` is text for people; ``expires_at`` is the date.
                {"expires_at": {"$gt": now}},
                {"expires_at": {"$exists": False}},
            ]},
            sort=[("expires", 1)],
        )
    except Exception:
        drops = None

    if not drops:
        await interaction.response.send_message("No free gaming drops available right now. Check back later!", ephemeral=True)
        # An empty list is an answer; a failed read shown the same way is not a use.
        if drops is not None:
            _answered(interaction)
        return

    from utils.assets import ART_DROPS, interaction_can_attach, send_with_art

    # Every refusal above was answered directly. The summary is private and carries an
    # upload, so the press is answered privately at once and the summary follows,
    # leaving the upload out of Discord's three-second window. An error from here on
    # reaches the member privately through the dispatcher's followup.
    await interaction.response.defer(ephemeral=True, thinking=True)
    embeds = cog._create_drop_embeds(drops, "Free Gaming Drops")
    # The summary has no thumbnail of its own, so it carries the drops crest there
    # (send_with_art leaves an embed that already has a thumbnail alone).
    await send_with_art(
        interaction.followup.send, ART_DROPS,
        lambda: {"embed": embeds[0], "ephemeral": True},
        can_attach=interaction_can_attach(interaction),
        guild_id=interaction.guild_id,
    )
    _answered(interaction)


async def _handle_server_rules(interaction, params: dict):
    import discord
    guild = interaction.guild
    rules_ch = discord.utils.find(
        lambda c: 'rules' in c.name.lower() and isinstance(c, discord.TextChannel),
        guild.channels,
    )

    if rules_ch is None:
        await interaction.response.send_message("No rules channel found in this server.", ephemeral=True)
        return

    embed = discord.Embed(
        title="Server Rules",
        description=f"Please read the rules in <#{rules_ch.id}> to stay up to date with our community guidelines.",
        color=discord.Color.red(),
    )
    embed.set_footer(text="Following the rules keeps our community safe!")
    await interaction.response.send_message(embed=embed, ephemeral=True)
    _answered(interaction)


async def _handle_role_info(interaction, params: dict):
    import discord
    guild = interaction.guild
    roles = [r for r in guild.roles if r.name != "@everyone" and not r.is_bot_managed()]
    roles.sort(key=lambda r: r.position, reverse=True)

    if not roles:
        await interaction.response.send_message("No roles to display.", ephemeral=True)
        _answered(interaction)   # an empty overview is still the overview
        return

    # Cap at 20 to avoid embed limits
    displayed = roles[:20]
    role_lines = [f"{r.mention} - {len(r.members)} member{'s' if len(r.members) != 1 else ''}" for r in displayed]

    embed = discord.Embed(
        title=f"{guild.name} - Roles Overview",
        description="\n".join(role_lines),
        color=discord.Color.blurple(),
    )
    if len(roles) > 20:
        embed.set_footer(text=f"Showing top 20 of {len(roles)} roles")
    await interaction.response.send_message(embed=embed, ephemeral=True)
    _answered(interaction)


async def _handle_house(interaction, params: dict):
    """Ask TheHost to put the clicker in a house. Counts itself, so no ``_answered``."""
    from Features.house_join import join_house
    await join_house(interaction, params["target"], feature="greeting")


async def _handle_gamertags(interaction, params: dict):
    """Open the clicker's own gamertags. Counts and fails itself, so no ``_answered``."""
    from Features.Gamertags.manage import open_manage
    await open_manage(interaction, arrived=params["arrived"])


# ─────────────────────────────────────────────────────────────────────────────
# Handler Dispatch Table
# ─────────────────────────────────────────────────────────────────────────────

_HANDLERS = {
    "open_guide":      _handle_open_guide,
    "server_info":     _handle_server_info,
    "channel_list":    _handle_channel_list,
    "getting_started": _handle_getting_started,
    "suggest":         _handle_suggest,
    "browse_drops":    _handle_browse_drops,
    "server_rules":    _handle_server_rules,
    "role_info":       _handle_role_info,
    "house":           _handle_house,
    "gamertags":       _handle_gamertags,
}


# ─────────────────────────────────────────────────────────────────────────────
# Dispatcher
# ─────────────────────────────────────────────────────────────────────────────

async def dispatch_greeting_action(interaction) -> bool:
    """Dispatch a component interaction to the matching action handler.

    Returns True if handled, False if the custom_id doesn't match our prefix. Beside what the id
    holds, a handler gets ``params["arrived"]``, when the press arrived (``time.monotonic()``,
    before the recall read): the gamertags form has to be sent within three seconds of it.
    """
    arrived = time.monotonic()
    component_type = interaction.data.get("component_type")

    if component_type == 3:  # Select menu - action is in the selected value
        values = interaction.data.get("values", [])
        if not values:
            return False
        raw_id = values[0]
    else:
        raw_id = interaction.data.get("custom_id", "")

    action_name, params = decode_custom_id(raw_id)
    if action_name is None:
        return False

    handler = _HANDLERS.get(action_name)
    if handler is None:
        logger.warning(f"Action '{action_name}' is registered but has no handler")
        return False

    # A raw on_interaction listener never reaches a view's on_error, so this is
    # the only thing between an exception and a bare "This interaction failed".
    try:
        guild = interaction.guild
        if guild is not None and was_recalled(await read_greeting(guild.id)):
            await interaction.response.send_message(GREETING_RECALLED, ephemeral=True)
            return True
        await handler(interaction, {**params, "arrived": arrived})
    except Exception as e:
        from Features.interaction_errors import send_unexpected_failure
        await send_unexpected_failure(interaction, e, f"greeting action {action_name!r}")

    return True
