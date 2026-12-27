import type { BuilderMode } from "../../api/types";

/**
 * Each builder's name: its entry's name in the settings layout (round J5, 2026-12-25, owner
 * ruling 2026-12-23: the panel's names on both sides). Neither the builder's, the server
 * list's nor the overview's answer carries the layout, so the names are written here and
 * pinned to it by test_settings_layout.py.
 */
export const BUILDER_NAMES: Record<BuilderMode, string> = {
  guide: "Guide JSON Builder",
  greeting: "Greeting Message Builder",
  board: "Board Builder",
};

/** Under the Guide builder's header while the server has no guide of its own. */
export const STARTER_GUIDE_NOTE =
  "This is the starter guide members see now. Nothing is saved until you press Save.";
