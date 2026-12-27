"""What a member's roles give them in the embed builder, and the input parsers.

The lookups the builder asks on every press (description limit, colors,
features) and the checks for a typed color or image link. The builder itself
is ``embed_builder.py`` (model and layout) and ``embed_builder_flow.py``
(presses and forms); the one-form ``EmbedModal`` this file was named for was
replaced by it on 2026-12-18.
"""
import logging
import re
from typing import Optional, Set, TYPE_CHECKING

from storage.log import get_logger, log_context

if TYPE_CHECKING:
    from Features.ce_utilities.helpers.embed_config_loader import EmbedConfigLoader

logger = get_logger("EmbedModal", level=logging.INFO)

# Will be set by create_embed.py when the cog loads
_embed_config: Optional['EmbedConfigLoader'] = None

def set_embed_config(config: 'EmbedConfigLoader') -> None:
    """Set the global embed config loader instance."""
    global _embed_config
    _embed_config = config


async def get_max_description_length(guild_id: int, user_roles: Set[int]) -> int:
    """
    Return the maximum embed description length allowed for the given roles.
    Roles do not stack; we choose the highest limit among the user's roles.
    The absolute ceiling is aligned to Discord's 4000 TextInput limit.
    """
    if _embed_config is None:
        raise RuntimeError("Embed config not initialized. Call set_embed_config() first.")

    with log_context(logger, f"Calculating max description length for {len(user_roles)} roles", level=logging.DEBUG):
        allowed = await _embed_config.get_description_limit_for_user(guild_id, user_roles)
        final_limit = min(allowed, 4000)

        logger.debug(f"Max allowed: {allowed}, final limit: {final_limit}")
        return final_limit


async def get_allowed_colors(guild_id: int, user_roles: Set[int]) -> dict[str, int]:
    """Get allowed colors for user based on their roles in a guild.

    Resolves tier assignments and direct role assignments from the Color Set DB.
    """
    if _embed_config is None:
        raise RuntimeError("Embed config not initialized. Call set_embed_config() first.")

    with log_context(logger, f"Determining allowed colors for {len(user_roles)} roles", level=logging.DEBUG):
        allowed_colors = await _embed_config.get_available_colors(guild_id, user_roles)
        logger.info(f"User has access to {len(allowed_colors)} colors in guild {guild_id}")
        return allowed_colors


async def get_user_color_sets(guild_id: int, user_roles: Set[int]) -> list[dict]:
    """Get the color sets a user's roles/tiers grant, dropping empty ones.

    The embed builder's Color panel offers these as dropdowns. An empty result means no
    dropdown, and no Color button at all unless the server switched free colors on
    (``get_free_color_access``), which is what offers the "Type a color" form.
    """
    if _embed_config is None:
        raise RuntimeError("Embed config not initialized. Call set_embed_config() first.")

    sets = await _embed_config.get_user_color_sets(guild_id, user_roles)
    return [cs for cs in sets if cs.get("colors")]


async def get_allowed_features(guild_id: int, user_roles: Set[int]) -> Set[str]:
    """Get the embed features this member may use in this guild."""
    if _embed_config is None:
        raise RuntimeError("Embed config not initialized. Call set_embed_config() first.")
    return await _embed_config.get_allowed_features(guild_id, user_roles)


async def get_free_color_access(guild_id: int) -> bool:
    """Whether this guild lets every member use any hex color."""
    if _embed_config is None:
        raise RuntimeError("Embed config not initialized. Call set_embed_config() first.")
    return await _embed_config.get_free_color_access(guild_id)


async def get_default_color(guild_id: int) -> Optional[int]:
    """Get the server default embed color, or None if not set."""
    if _embed_config is None:
        raise RuntimeError("Embed config not initialized. Call set_embed_config() first.")
    return await _embed_config.get_default_color(guild_id)

def _is_valid_image_url(url: str) -> bool:
    """Validate if URL is a valid image URL."""
    logger.debug(f"Validating image URL: {url[:50]}{'...' if len(url) > 50 else ''}")

    if not url or not url.startswith("https://"):
        logger.debug(f"URL validation failed: Invalid protocol or empty URL")
        return False

    # Discord refuses a link with a space in it or without a real host (a name
    # with a dot), and the whole builder edit fails with it.
    if not re.fullmatch(r"https://[^\s/]+\.[^\s/]+/\S*", url):
        logger.debug("URL validation failed: whitespace, or no host with a dot")
        return False

    is_valid = bool(re.search(r"\.(png|jpe?g|gif|webp|bmp|svg)(?:\?.*)?$", url, flags=re.IGNORECASE))
    logger.debug(f"URL validation result: {is_valid}")
    return is_valid


def _parse_color_to_int(color_str: str) -> Optional[int]:
    """
    Parse color string to integer.
    Accepts:
    - #RRGGBB, #RGB
    - 0xRRGGBB
    - RRGGBB
    Returns int or None if invalid.
    """
    logger.debug(f"Parsing color string: '{color_str}'")

    s = color_str.strip().lower()
    if not s:
        logger.debug("Empty color string provided")
        return None

    original_format = "unknown"
    if s.startswith("#"):
        s = s[1:]
        original_format = "hex with #"
    elif s.startswith("0x"):
        s = s[2:]
        original_format = "hex with 0x"
    else:
        original_format = "raw hex"

    if not re.fullmatch(r"[0-9a-f]{3}|[0-9a-f]{6}", s):
        logger.debug(f"Color validation failed: Invalid hex format for '{s}' (original format: {original_format})")
        return None

    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
        logger.debug(f"Expanded 3-digit hex to 6-digit: {s}")

    try:
        color_int = int(s, 16)
        logger.debug(
            f"Successfully parsed color '{color_str}' ({original_format}) to integer: {color_int} (0x{color_int:06X})")
        return color_int
    except ValueError as e:
        logger.warning(f"Failed to parse color '{color_str}' to integer: {e}")
        return None
