"""
Embed Config constants shared by the admin panel.

Tier names/labels and feature-access options consumed by the generic panel
engine (panel_engine.py / panel_configs.py). Role Tier Mapping and Feature
Access views have been migrated to the generic panel engine; the old color tiers
were replaced by the Color Set system (color_views.py), shown as Color Sets.
"""


# ── Tier Names ────────────────────────────────────────────────────────────
TIER_NAMES = ["tier_1", "tier_2", "tier_3", "tier_4", "tier_5"]
TIER_LABELS = {
    "tier_1": "Tier 1",
    "tier_2": "Tier 2",
    "tier_3": "Tier 3",
    "tier_4": "Tier 4",
    "tier_5": "Tier 5",
}


# ── Feature Access constants ──────────────────────────────────────────
FEATURE_OPTIONS = [
    ("basic_embed", "Basic Embed", "Create basic embeds with title and description"),
    ("title_link", "Title Link", "Make the title a clickable link"),
    ("author_line", "Author Line", "Add an author line with a small picture"),
    ("image_field", "Images", "Add a thumbnail and a large image"),
    ("footer_field", "Footer", "Add footer text with a small picture"),
    ("embed_fields", "Fields", "Add titled fields, side by side or stacked"),
    ("timestamp", "Timestamp", "Add timestamps to embeds"),
    ("component_message", "Components Message", "Build messages of text, dividers and containers"),
    ("component_containers", "Containers", "Group text in a colored container"),
    ("component_dividers", "Dividers", "Add divider lines and spacing between text"),
    ("component_images", "Component Images", "Add image galleries and a picture beside text"),
]
