import type { GuildSettings, NewMembersSection, SettingsSection } from "../../api/types";

/*
 * What a switched-on feature cannot run without (added 2026-11-20).
 *
 * The page shows each problem in red on the field that fixes it and keeps that
 * section's Save button off until it is fixed or the feature is switched off.
 *
 * Keys are the field names inside the section. A rule that either of two fields
 * can satisfy marks both: the full message on the first, "Or ..." on the second.
 *
 * Round E1 (2026-12-22, owner ruling "the bot ignores settings that are not set"): a
 * feature switches on needing only what is server-wide, so a channel or role still to
 * pick no longer holds Save off. It is a plain note instead (`sectionNotes`), in the
 * words of the manifest's `Pending` notes (storage/settings/permissions.py, the panel's
 * "Still to set up" block), pinned by test_round_e1_codex.py. Round E2
 * (2026-12-22, owner ruling): Greeting Messages and the Whitelist have no switch, so they
 * have no rule and no note either (`greetingOn` / `whitelistOn`). Only server tags still
 * block (the server refuses the same, settings.py NO_SERVER_TAGS).
 */

export type FieldErrors = Record<string, string>;

function blank(v: unknown): boolean {
  return v === null || v === undefined || (typeof v === "string" && v.trim() === "");
}

/**
 * Whether a stored setting holds a value: the storage engine's `has_value`
 * (storage/permissions/manifest.py), which the manifest's `on_while_set` and the bot's
 * `greeting_is_on` / `whitelist_is_on` use (round E3, 2026-12-22: one test of "set", so
 * the page, the bot and the manifest never disagree). null, undefined, false and 0 are
 * not set; text is set unless blank; a list or object is set when any member is.
 */
export function hasValue(v: unknown): boolean {
  if (v === null || v === undefined || v === false) return false;
  if (typeof v === "string") return v.trim() !== "";
  if (typeof v === "number") return v !== 0;
  if (Array.isArray(v)) return v.some(hasValue);
  if (typeof v === "object") return Object.values(v as Record<string, unknown>).some(hasValue);
  return true;
}

/**
 * Whether join greetings run (owner ruling 2026-12-22): New Members Processing on AND a
 * Greeting Channel set; there is no switch. The bot's own rule,
 * storage/settings/config_manager.py `greeting_is_on`; change both together.
 */
export function greetingOn(n: NewMembersSection): boolean {
  return !!n.enabled && hasValue(n.greeting_channel_id);
}

/**
 * Whether the whitelist runs (owner ruling 2026-12-22): New Members Processing on AND a
 * Whitelist Role set, a picked role or a role name that is not blank; there is no switch.
 * The bot's own rule, storage/settings/config_manager.py `whitelist_is_on`.
 */
export function whitelistOn(n: NewMembersSection): boolean {
  return !!n.enabled && (hasValue(n.whitelist_role_id) || hasValue(n.whitelist_role_name));
}

/** Same words as dashboard/routers/settings.py NO_SERVER_TAGS. */
export const NO_SERVER_TAGS =
  "This server cannot have a server tag yet. Server tags are a boost perk: once " +
  "Discord unlocks them for this server, set your tag in Server Settings and then " +
  "switch the Tag Tracker on.";

/** Facts about the server the rules need beyond the draft itself. */
export interface RuleContext {
  /** GUILD_TAGS from Discord; null/undefined when unknown (never blocks). */
  tagTrackerAvailable?: boolean | null;
  /** The saved value: switching it OFF and back ON is not "switching on". */
  tagTrackerWasOn?: boolean;
}

export function sectionErrors(
  section: SettingsSection,
  d: GuildSettings,
  ctx: RuleContext = {},
): FieldErrors {
  const out: FieldErrors = {};
  switch (section) {
    // No announcement rule: auto-create defaults on with no channel, which is
    // that feature's normal "off" state. See settings.py for the reasoning.
    case "tag_tracker":
      if (d.tag_tracker.enabled && ctx.tagTrackerAvailable === false && !ctx.tagTrackerWasOn) {
        out.enabled = NO_SERVER_TAGS;
      }
      break;
    default:
      break;
  }
  return out;
}

/**
 * The manifest's `Pending` notes (round E1): what a switched-on feature still waits for,
 * shown on the page and never holding Save off. Same words as the panel's "Still to set
 * up" block, without its bold marks.
 */
export const PENDING_NOTES = {
  wyrChannel: "Pick a Question Channel: no question is posted until one is set.",
  wyrReview:
    "Set a Review Channel or a Who Can Review role: until one is set, members' suggestions are refused.",
  tagRole: "Pick a Tracked Role: no role is handed out until one is set.",
  boostChannel: "Pick a Boost Log Channel: boosts are not logged until one is set.",
  dropsChannel: "Pick a Drops Channel: no drops are posted until one is set.",
} as const;

/** The notes of one section, keyed by the field that settles each (shown only while the
 *  feature that waits is on, as the panel shows them). */
export function sectionNotes(section: SettingsSection, d: GuildSettings): FieldErrors {
  const out: FieldErrors = {};
  switch (section) {
    case "wyr":
      if (d.wyr.enabled && blank(d.wyr.channel_id)) out.channel_id = PENDING_NOTES.wyrChannel;
      if (
        d.wyr.submissions_enabled &&
        blank(d.wyr.submission_review_channel_id) &&
        blank(d.wyr.submission_moderator_role_id)
      ) {
        out.submission_review_channel_id = PENDING_NOTES.wyrReview;
      }
      break;
    case "drops":
      if (d.drops.enabled && blank(d.drops.channel_id)) out.channel_id = PENDING_NOTES.dropsChannel;
      break;
    case "boost":
      if (d.boost.enabled && blank(d.boost.channel_id)) out.channel_id = PENDING_NOTES.boostChannel;
      break;
    case "tag_tracker":
      if (d.tag_tracker.enabled && blank(d.tag_tracker.role_id)) out.role_id = PENDING_NOTES.tagRole;
      break;
    default:
      break;
  }
  return out;
}

/** The section-level messages, one per rule, for the save bar. */
export function sectionProblems(
  section: SettingsSection,
  d: GuildSettings,
  ctx: RuleContext = {},
): string[] {
  return Object.values(sectionErrors(section, d, ctx)).filter((m) => !m.startsWith("Or "));
}
