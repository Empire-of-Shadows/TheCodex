/**
 * Codex-specific constants of the settings form.
 *
 * No list of choices lives here: a setting's choices are declared once in the bot's
 * storage/settings/layout.py, which the Discord panel reads too, and reach the page in the
 * settings answer (`LayoutTarget.options`, round J2, 2026-12-25).
 */

export const DROPS_TRACKER_BUCKETS = ["Updates", "Free", "Prime"] as const;

/** How many Panel Access roles a server may hand out. */
export const PANEL_ACCESS_ROLE_MAX = 10;
