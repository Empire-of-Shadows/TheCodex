/**
 * The words for a switch's state, everywhere on this dashboard (owner ruling 2026-12-25):
 * the admin panel says the same two, never On / Off or Yes / No.
 */
export const ENABLED = "Enabled";
export const DISABLED = "Disabled";

/**
 * A feature with no switch of its own (Suggestions, Info Board, Announcements, Panel Access
 * Roles) is never Enabled or Disabled (owner ruling 2026-12-25): it is set up, or it needs
 * setup. A feature that is Enabled but misses what it cannot run without needs setup too.
 */
export const SET_UP = "Set up";
export const NEEDS_SETUP = "Needs setup";

export function stateWord(on: boolean): string {
  return on ? ENABLED : DISABLED;
}
