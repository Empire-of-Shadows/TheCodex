"""
Embed Config constants shared by the admin panel.

Tier names/labels and feature-access options consumed by the generic panel
engine (panel_engine.py / panel_configs.py). Role Tier Mapping and Feature
Access views have been migrated to the generic panel engine; the old color tiers
were replaced by the Color Set system (color_views.py), shown as Color Sets.

The labels (each tier's, each feature's) are declared once, in the settings layout
(``storage/settings/layout.py``), which the panel and the dashboard share (2026-12-23); the
keys and their order are read through ``storage/settings/embed_rules.py`` (round G3a).
"""

from storage.settings.embed_rules import EMBED_FEATURES, TIERS
from storage.settings.layout import embed_feature_label, tier_label


# ── Tier Names ────────────────────────────────────────────────────────────
TIER_NAMES = list(TIERS)
TIER_LABELS = {t: tier_label(t) for t in TIER_NAMES}


# ── Feature Access constants ──────────────────────────────────────────
# What each builder part lets a member do, by key; the keys and their order are
# EMBED_FEATURES (a key missing here fails at import).
_FEATURE_DESCRIPTIONS = {
    "basic_embed": "Create basic embeds with title and description",
    "title_link": "Make the title a clickable link",
    "author_line": "Add an author line with a small picture",
    "image_field": "Add a thumbnail and a large image",
    "footer_field": "Add footer text with a small picture",
    "embed_fields": "Add titled fields, side by side or stacked",
    "timestamp": "Add timestamps to embeds",
    "component_message": "Build messages of text, dividers and containers",
    "component_containers": "Group text in a colored container",
    "component_dividers": "Add divider lines and spacing between text",
    "component_images": "Add image galleries and a picture beside text",
}

FEATURE_OPTIONS = [
    (key, embed_feature_label(key), _FEATURE_DESCRIPTIONS[key]) for key in EMBED_FEATURES
]
