"""
Embed Config constants shared by the admin panel.

Tier names/labels and feature-access options consumed by the generic panel
engine (panel_engine.py / panel_configs.py). Role Tier Mapping and Feature
Access views have been migrated to the generic panel engine; the old color tiers
were replaced by the Color Set system (color_views.py), shown as Color Sets.

The labels (each tier's, each feature's) are declared once, in the settings layout
(``storage/settings/layout.py``), which the panel and the dashboard share (2026-12-23).
"""

from storage.settings.layout import embed_feature_label, tier_label


# ── Tier Names ────────────────────────────────────────────────────────────
TIER_NAMES = ["tier_1", "tier_2", "tier_3", "tier_4", "tier_5"]
TIER_LABELS = {t: tier_label(t) for t in TIER_NAMES}


# ── Feature Access constants ──────────────────────────────────────────
def _feature(key: str, description: str) -> tuple[str, str, str]:
    return (key, embed_feature_label(key), description)


FEATURE_OPTIONS = [
    _feature("basic_embed", "Create basic embeds with title and description"),
    _feature("title_link", "Make the title a clickable link"),
    _feature("author_line", "Add an author line with a small picture"),
    _feature("image_field", "Add a thumbnail and a large image"),
    _feature("footer_field", "Add footer text with a small picture"),
    _feature("embed_fields", "Add titled fields, side by side or stacked"),
    _feature("timestamp", "Add timestamps to embeds"),
    _feature("component_message", "Build messages of text, dividers and containers"),
    _feature("component_containers", "Group text in a colored container"),
    _feature("component_dividers", "Add divider lines and spacing between text"),
    _feature("component_images", "Add image galleries and a picture beside text"),
]
