// ── User & Guild ──────────────────────────────────────────────────────────

import type {
  Guild as EngineGuild,
  SessionUser,
} from "../_engine/api/types";

// Shapes that are the same across the fleet now live in the engine. Re-exported
// here so codex's own modules keep importing their types from one place.
export type {
  Channel,
  FeatureState,
  FeatureStatus,
  PanelRole,
  Role,
} from "../_engine/api/types";
// Also needed in local scope below - a `export type {...}` re-export does not bind.
import type { Channel, FeatureStatus, PanelRole, Role } from "../_engine/api/types";
import type { PublishingState } from "../_engine/api/publishingRoutes";
import type { HistoryCount, HistoryFeature, HistoryName } from "../_engine/api/history";

export interface User extends SessionUser {
  // codex's backend always populates these; narrow them back to non-null.
  username: string;
  discriminator: string;
  can_access_admin_any: boolean;
  can_access_settings_any: boolean;
}

// The engine leaves panel_role optional because TheDecree and ImperialReminder
// omit it. Codex's /api/guilds always sends it, so narrow it back to required.
//
// member_count is the same story with one twist: codex always sends the KEY, but
// the value is null for a guild with no ServerData snapshot yet - so it narrows
// to required-and-nullable, not required.
export interface Guild extends EngineGuild {
  panel_role: PanelRole;
  member_count: number | null;
}

// ── User Activity ────────────────────────────────────────────────────────

/** One day of a vote trend. `date` is YYYY-MM-DD in UTC. */
export interface TrendPoint {
  date: string;
  votes: number;
}

export interface WyrActivity {
  total_votes: number;
  // Five options: the poll question format carries up to five answers.
  //
  // Still returned by the endpoint, no longer rendered. Summing "option 1
  // votes" across unrelated questions is meaningless - option order is
  // arbitrary per question - so the bar that drew it has been removed.
  // Left on the wire rather than deleted; dropping it is its own change.
  option_breakdown: {
    option1: number;
    option2: number;
    option3: number;
    option4: number;
    option5: number;
  };
  /**
   * Votes by question format, from the format stamped on each vote document.
   * Open-ended questions post no vote buttons, so an "open" vote is never
   * recorded - the UI says "not counted", never zero. `unclassified` covers
   * votes from before the stamp existed whose question was deleted before the
   * backfill could classify them; render it only when non-zero.
   */
  format_breakdown: {
    wyr: number;
    poll: number;
    unclassified: number;
  };
  first_vote: string | null;
  last_vote: string | null;
  /** "voted within the last day". NOT a streak length - see streak_days. */
  streak_active: boolean;
  /** True consecutive-day count, from Daily.WYR_Votes.created_at. */
  streak_days: number;
  /** Real per-day history. Replaces the hardcoded sparkline array. */
  trend: TrendPoint[];
  days_voted_30d: number;
}

/** One of the user's own suggestions, with the outcome they came to see. */
export interface SuggestionItem {
  suggestion_id: string;
  text: string;
  status: string;
  votes: number;
  created_at: string | null;
}

export interface SuggestionsActivity {
  submitted: number;
  votes_cast: number;
  by_status: Record<string, number>;
  last_activity: string | null;
  items: SuggestionItem[];
}

/**
 * The member's own question submissions and what became of them.
 *
 * This closes the loop the whole question-bank feature exists to close: the
 * complaint that started it was that submitted questions never visibly get used.
 */
export interface SubmissionsActivity {
  sent: number;
  posted: number;
  waiting: number;
  declined: number;
  /** Submissions by intended question format, recorded at submit time. */
  by_format: {
    wyr: number;
    poll: number;
    open: number;
    unclassified?: number;
  };
  latest_posted: {
    question_id: number | null;
    posted_at: string | null;
    votes: number | null;
  } | null;
}

export interface TagTrackerGuild {
  guild_id: string;
  guild_name: string;
  server_tag: string;
  has_role: boolean | null;
}

export interface BoostActivity {
  is_boosting: boolean;
  boosts: {
    guild_id: string;
    guild_name: string;
    boost_start: string | null;
    /** Whole days boosting. The bot already computes this and dropped it. */
    duration_days: number | null;
  }[];
}

export interface UserActivity {
  wyr: WyrActivity;
  suggestions: SuggestionsActivity;
  tag_tracker: TagTrackerGuild[];
  boost: BoostActivity;
  submissions: SubmissionsActivity;
}

// ── Member entitlements ──────────────────────────────────────────────────

export interface EmbedFeatureEntitlement {
  key: string;
  label: string;
  /** Whether THIS member can use it, under the guild-keyed rule. */
  available: boolean;
  /** Whether the guild restricted it to specific tiers at all. */
  restricted: boolean;
}

export interface EmbedEntitlements {
  /** May open the embed builder at all (admin, or holds any tier role). */
  access: boolean;
  enabled: boolean;
  /** A role is mapped to a tier: off with this true means an admin switched embeds off. */
  set_up: boolean;
  tiers: string[];
  features: EmbedFeatureEntitlement[];
  colors: {
    /**
     * "free" = the guild opted into free colour access for everyone;
     * "palette" = the member's assigned sets below; "default_only" = no
     * palette assigned, embeds post with the server default colour.
     */
    mode: "free" | "palette" | "default_only";
    default_color: string | null;
    sets: { name: string; colors: Record<string, string> }[];
  };
  description_limit: number;
}

export interface CapabilityEntitlement {
  key: string;
  label: string;
  granted: boolean;
}

export interface ToggleRole {
  source: "board" | "guide";
  role_id: string;
  name: string | null;
  held: boolean;
}

export interface UserEntitlements {
  guild_id: string;
  /**
   * True when the member's roles could not be read from Discord. Every "do you
   * have this" answer below is derived from those roles, so when this is set they
   * are guesses that all read as "no" and the page must say so rather than state
   * them as fact.
   */
  roles_unavailable: boolean;
  /** Every section independently nullable - one failure never blanks the page. */
  embed: EmbedEntitlements | null;
  capabilities: CapabilityEntitlement[] | null;
  self_serve: {
    wyr_ping: { available: boolean; subscribed: boolean };
    toggle_roles: ToggleRole[];
  } | null;
  status: {
    screening_whitelisted: boolean;
    whitelist_role_held: boolean;
  } | null;
  submissions: { enabled: boolean; pending: number; max: number } | null;
}

// ── Guild overview (admin home) ──────────────────────────────────────────

export interface WyrToday {
  question_id: number | null;
  text: string;
  format: string;
  votes: number;
  voters: number;
  posted_at: string | null;
  /**
   * The post itself, for a jump link. There is deliberately no thread_id: the
   * bot never stores one, and deriving it from the message id would produce a
   * dead link on exactly the servers where opening the thread failed.
   */
  message_id: string | null;
  channel_id: string | null;
}

export interface WyrBank {
  /** Shared questions this guild is allowed to draw from. */
  global: number;
  /** Questions private to this guild. */
  guild: number;
  /** Questions the daily post can pick for this guild; `used_here` and `left` add up to it. */
  available: number;
  /** Those of `available` this guild has posted. */
  used_here: number;
  /** Those of `available` this guild has not posted yet. */
  left: number;
  formats: string[];
  /**
   * Questions in the bank whose format this guild does not post - they can
   * never appear, and are not part of `available`. Zero unless the guild
   * narrowed question_formats.
   */
  unpostable: number;
  /** The daily post would find no question for this guild, so none can go out. */
  nothing_to_post: boolean;
  /** Why (`BLOCKED_*` in storage/settings/wyr_rules.py); null when a question can go out. */
  blocked_by: "empty" | "type" | "category" | "channel" | null;
}

export interface WyrOverview {
  enabled: boolean;
  channel_id: string | null;
  next_post_at: string | null;
  today: WyrToday | null;
  trend: TrendPoint[];
  voters_30d: number;
  days_posted_30d: number;
  avg_votes_per_day: number;
  bank: WyrBank;
  submissions_pending: number;
}

export interface PendingSuggestion {
  suggestion_id: string;
  text: string;
  votes: number;
  created_at: string | null;
  message_id: string | null;
  /** The channel the post was made in; null on a record from before it was stored. */
  channel_id: string | null;
}

export interface SuggestionsOverview {
  total: number;
  by_status: Record<string, number>;
  /** The newest few, for the "Waiting on you" list; `pending_total` is the real count. */
  pending: PendingSuggestion[];
  pending_total: number;
  /**
   * The suggestions channel set now: the post link of a pending item that has no
   * `channel_id` of its own.
   */
  channel_id: string | null;
}

export interface MembersOverview {
  /** From the guild snapshot; null when no snapshot has been written yet. */
  total: number | null;
  joined_30d: number;
  left_30d: number;
  whitelisted: number;
  monthly: { month: string; joined: number }[];
  /**
   * When the guild snapshot was last written. ServerData refreshes on member
   * events, so a quiet server's totals lag - the UI says so rather than
   * presenting a stale number as current.
   */
  snapshot_at: string | null;
}

export interface DropsOverview {
  enabled: boolean;
  /** Messages posted in the tracked channels, whoever posted them: not drops posted. */
  this_month: number;
  all_time: number;
  /** Category order is stable so colours never move between renders. */
  categories: string[];
  monthly: { month: string; counts: Record<string, number> }[];
}

export interface ContentDoc {
  /** One is published. A draft never counts. */
  exists: boolean;
  /** Guide pages, private responses, or 1/0 for the greeting. */
  count: number;
  /** The guide and the greeting: the last publish or restore. */
  updated_at: string | null;
  updated_by: string | null;
}

/** `exists`: one is published. `count` and the stamp are of the layout that waits when none is;
 *  the stamp is who last saved it and when. */
export interface BoardContent extends ContentDoc {
  state: PublishingState;
  /** Where it stands in a few words, for example "Recalled" or "Published but not posted". */
  status: string;
  /** Only while the published board is posted. */
  posted_channel_id: string | null;
  posted_at: string | null;
}

export interface ContentOverview {
  guide: ContentDoc;
  board: BoardContent;
  greeting: ContentDoc;
}

/** One feature that has gone quiet: used during the baseline window, not once recently. */
export interface QuietFeature {
  feature: string;
  uses_before: number;
  last_used: string | null;
}

/**
 * Which parts of Codex are actually being used.
 *
 * Aggregate only - the underlying documents hold no user id at all, so nothing
 * here is personal data and no member can be profiled from it.
 *
 * `quiet` is the point of this section: features used during the baseline window
 * but not once in the recent one. That is the "I don't remember why I stopped
 * using those" list, which a popularity ranking buries.
 *
 * Read from the usage counts the staff page uses (since 2026-12-24), grouped by
 * feature: each `feature` is a top-level feature key, named for people by
 * `featureGroupLabel`. `counted_since` is the first day this server was counted
 * when that day is inside the baseline window, otherwise null.
 */
export interface FeatureUsageOverview {
  recent_days: number;
  baseline_days: number;
  counted_since: string | null;
  total_uses: number;
  active_features: number;
  known_features: number;
  quiet: QuietFeature[];
  least_used: { feature: string; uses: number }[];
  top: { feature: string; uses: number }[];
}

export interface TrackersOverview {
  tag: { enabled: boolean; server_tag: string | null; wearing: number | null };
  boost: { count: number; tier: number | null };
}

/** One entry in the server's recent-change trail. */
export interface ActivityEvent {
  event_type: string;
  /** Role or channel name, where the event has one. Null for member events. */
  name: string | null;
  /** Only set when the event was a rename. */
  previous_name: string | null;
  at: string;
}

/**
 * ServerData.Events - what has changed in this server in the last 30 days.
 *
 * The rows are dropped by a TTL index at 30 days, so this window is the whole
 * history that exists; there is nothing older to ask for.
 *
 * `joins` and `departures` are CHURN, not growth, and the tile says so. The
 * member section owns the real totals - those come from the snapshot and are
 * current, whereas these only count what happened inside the window.
 *
 * Member events are stored against a user id, but no id reaches this type: the
 * question the tile answers is what has been happening, not who. Members who
 * turned off the member snapshot are not recorded at all.
 */
export interface ActivityOverview {
  window_days: number;
  total_events: number;
  breakdown: Record<string, number>;
  joins: number;
  departures: number;
  structural_changes: number;
  recent: ActivityEvent[];
}

/**
 * The settings layout's names for the numbers and facts the admin home shares with the panel
 * and the settings page (round J6b, 2026-12-25). Always present, whatever section failed.
 */
export interface OverviewLabels {
  suggestions_total: string;
  whitelisted_members: string;
  board_last_saved: string;
  tracked_posts: string;
  /** What the Guide reads while none is published. */
  no_guide: string;
  /** What Greeting Messages reads while its channel is set but no greeting is published. */
  no_greeting_message: string;
}

/**
 * Everything the admin home renders, in one round trip.
 *
 * Every section is independently nullable: a section that fails returns null
 * rather than failing the whole page, so one slow or broken collection cannot
 * blank the dashboard.
 */
export interface GuildOverview {
  guild_id: string;
  features: FeatureStatus[];
  labels: OverviewLabels;
  wyr: WyrOverview | null;
  suggestions: SuggestionsOverview | null;
  members: MembersOverview | null;
  drops: DropsOverview | null;
  content: ContentOverview | null;
  trackers: TrackersOverview | null;
  feature_usage: FeatureUsageOverview | null;
  activity: ActivityOverview | null;
}

// ── Component V2 types ───────────────────────────────────────────────────

export type ComponentType =
  | "text"
  | "separator"
  | "section"
  | "action_row"
  | "container"
  | "media_gallery";

export interface ComponentDef {
  _id: string; // temp UUID for builder
  type: ComponentType;
  [key: string]: unknown;
}

export interface TextComponent extends ComponentDef {
  type: "text";
  content: string;
}

export interface SeparatorComponent extends ComponentDef {
  type: "separator";
}

export interface ThumbnailAccessory {
  type: "thumbnail";
  media: string;
}

export interface ButtonDef {
  type: "button";
  style: "primary" | "secondary" | "success" | "danger" | "link";
  label: string;
  emoji?: string;
  action?: string;
  target?: string;
  url?: string;
  params?: Record<string, string>;
}

export interface SectionComponent extends ComponentDef {
  type: "section";
  content: { type: "text"; content: string }[];
  accessory: ThumbnailAccessory | ButtonDef;
}

export interface SelectOptionDef {
  label: string;
  action?: string;
  target?: string;
  description?: string;
  emoji?: string;
}

export interface SelectDef {
  placeholder?: string;
  options: SelectOptionDef[];
  min_values?: number;
  max_values?: number;
}

export interface ActionRowComponent extends ComponentDef {
  type: "action_row";
  buttons?: ButtonDef[];
  select?: SelectDef;
}

export interface ContainerComponent extends ComponentDef {
  type: "container";
  accent_color?: string | number;
  spoiler?: boolean;
  components: ComponentDef[];
}

export interface MediaItem {
  media: string;
  description?: string;
  spoiler?: boolean;
}

export interface MediaGalleryComponent extends ComponentDef {
  type: "media_gallery";
  items: MediaItem[];
}

// ── Discord resources ────────────────────────────────────────────────────
// Channel and Role are engine-owned; re-exported at the top of this file.

// ── Guide page tree ──────────────────────────────────────────────────────

export interface GuidePage {
  id: string;
  label: string;
  description?: string;
  icon?: string;
  order?: number;
  content?: {
    components: ComponentDef[];
  };
  children?: GuidePage[];
}

export interface GuideData {
  accent_color?: string | number;
  pages: GuidePage[];
}

// ── Greeting ──────────────────────────────────────────────────────────────

export interface GreetingData {
  accent_color?: string | number;
  components: ComponentDef[];
}

// ── Info Board ───────────────────────────────────────────────────────────

/** One named private reply a board button or dropdown option can reveal. */
export interface BoardResponse {
  id: string;
  label?: string;
  accent_color?: string | number;
  components: ComponentDef[];
}

export interface BoardData {
  accent_color?: string | number;
  components: ComponentDef[];
  responses?: BoardResponse[];
}

/** The "gamertags" action in the board, guide and greeting pickers. It has no target. */
export const GAMERTAGS_OPTION_LABEL = "Open my gamertags";
const GAMERTAGS_DESCRIPTION = "Opens the member's own gamertags, only they see it";

/** What a board button or option does. Mirrors board_actions.VALID_ACTIONS. */
export const BOARD_ACTIONS: Record<string, { label: string; description: string }> = {
  reply: { label: "Private reply", description: "Sends one of your responses, only the clicker sees it" },
  channel: { label: "Jump to channel", description: "Points the clicker at a channel" },
  role: { label: "Toggle role", description: "Gives or removes a self-assignable role" },
  house: { label: "Join house", description: "Asks TheHost to put the clicker in that house, by its rules" },
  gamertags: { label: GAMERTAGS_OPTION_LABEL, description: GAMERTAGS_DESCRIPTION },
};

// ── Builder mode ─────────────────────────────────────────────────────────

export type BuilderMode = "guide" | "greeting" | "board";

// ── Simulation action ────────────────────────────────────────────────────

export interface SimulationAction {
  type:
    | "navigate"
    | "back"
    | "home"
    | "search"
    | "greeting_action"
    | "channel"
    | "role"
    | "house"
    | "gamertags"
    | "board_reply";
  target?: string;
  action?: string;
}

// ── Greeting valid actions ────────────────────────────────────────────────

export const VALID_ACTIONS: Record<string, { description: string }> = {
  open_guide: { description: "Opens the server guide menu" },
  server_info: { description: "Shows server statistics" },
  channel_list: { description: "Shows channel overview" },
  getting_started: { description: "Shows getting started tips" },
  suggest: { description: "Opens the suggestion submission form" },
  browse_drops: { description: "Browse available free gaming drops" },
  server_rules: { description: "Shows link to server rules channel" },
  role_info: { description: "Shows server roles overview" },
  /** The one action with a target: the house's role id. */
  house: { description: "Asks TheHost to put the clicker in that house, by its rules" },
  gamertags: { description: GAMERTAGS_DESCRIPTION },
};


// ── Audit log ────────────────────────────────────────────────────────────

/** An entry as stored, with the names the settings layout gives it (null: show what is stored). */
export interface AuditLogEntry extends HistoryName {
  guild_id: string;
  actor_id: string;
  actor_name: string;
  source: "discord" | "dashboard";
  section: string;
  key: string;
  old_value: unknown;
  new_value: unknown;
  action: "set" | "clear" | "toggle" | "create" | "remove";
  created_at: string;
}

export interface AuditLogResponse {
  entries: AuditLogEntry[];
  next_cursor: string | null;
  /** What the section filter lists: every settings feature, then the other named sections. */
  features: HistoryFeature[];
}

/**
 * Totals over the whole audit log for one guild, independent of the page of
 * entries on screen. `by_source` and `by_feature` only carry what actually
 * occurs, so an untouched feature is absent rather than zero.
 */
export interface AuditLogSummary {
  total: number;
  by_source: Record<string, number>;
  by_feature: HistoryCount[];
  distinct_actors: number;
  oldest_at: string | null;
  retention_days: number;
}


// ── Settings ─────────────────────────────────────────────────────────────

// PanelRole is engine-owned (admin-only fleet-wide, no Mod tier); re-exported above.

export interface RolesSection {
  admin_role_ids: string[];
  tiers?: Record<string, unknown>;
}

export interface ServerSection {
  admin_channel_id: string | null;
  /** Holiday Artwork: on when never set (utils/holiday_art.py). */
  holiday_art_enabled?: boolean;
}

export interface WyrSection {
  enabled: boolean;
  channel_id: string | null;
  ping_role_id: string | null;
  post_hour: number;
  post_minute: number;
  timezone: string;
  default_category: string;
  thread_name_format: string;
  thread_starter_message: string;
  thread_auto_archive: number;
  mapping_cleanup_days: number;
  subscribe_prompt_enabled: boolean;
  // Which bank the server draws from: "both" | "global_only" | "guild_only".
  question_source: string;
  // Which question formats the server posts. A list, not an enum -
  // "wyr" | "poll" | "open", any combination.
  question_formats: string[];
  submissions_enabled: boolean;
  submission_review_channel_id: string | null;
  submission_moderator_role_id: string | null;
  submission_max_pending: number;
  // Separate thread templates per format - one shared template cannot work,
  // because a saved WYR starter message hard-codes its {option_1} lines.
  thread_name_format_poll: string;
  thread_starter_message_poll: string;
  thread_name_format_open: string;
  thread_starter_message_open: string;
}

export interface NewMembersSection {
  enabled: boolean;
  account_age_requirement_days: number;
  auto_kick: boolean;
  greeting_channel_id: string | null;
  whitelist_role_id: string | null;
  whitelist_role_name: string;
}

export interface AnnouncementSection {
  channel_id: string | null;
  thread_auto_create: boolean;
  thread_name_format: string;
  thread_auto_archive_duration: number;
  thread_welcome_message: string;
  auto_delete_threads: boolean;
}

export interface TagTrackerSection {
  enabled: boolean;
  /** Filled in by the bot from members wearing the tag; read-only here. */
  server_tag: string | null;
  role_id: string | null;
}

export interface DropsSection {
  enabled: boolean;
  channel_id: string | null;
  tracker_channels: Record<string, string | null>;
  manager_role_id: string | null;
  post_hour: number;
  post_minute: number;
  timezone: string;
}

export interface SuggestionsSection {
  channel_id: string | null;
}

/** Gamertags: the switch and the platform roles the bot reads. No member's tag is ever here. */
export interface GamertagsSection {
  enabled: boolean;
  pc_role_id: string | null;
  xbox_role_id: string | null;
  playstation_role_id: string | null;
  switch_role_id: string | null;
}

export interface BoostSection {
  enabled: boolean;
  channel_id: string | null;
}

export interface GuideSection {
  channel_id: string | null;
}

/** Embed Settings' description limits: the default for everyone, and a limit per tier
 *  (`tier_1` ... `tier_5`; a tier with none uses the default). Saved as numbers; while
 *  being typed the draft holds the text when it is not a number yet, which the save
 *  refuses in the panel's words. (The older per-role limits were removed in round H1,
 *  2026-12-23; a server whose stored config still holds them until migration m23 gets
 *  them back in the answer, and the page sends them back untouched.) */
export interface EmbedDescriptionLimits {
  default_limit?: number | string;
  tier_limits?: Record<string, number | string>;
}

/** Embed Settings (round G3a, 2026-12-23). Color Sets (`default_color`,
 *  `free_color_access`) are never part of it: since round G3b they have a draft and a
 *  Save of their own (`ColorSetsState`, `api.saveColorSets`). */
export interface EmbedSection {
  enabled: boolean;
  /** Role id -> the tiers that role is in (one role can be in several). */
  role_tier: Record<string, string[]>;
  description_limits: EmbedDescriptionLimits;
  /** Feature key -> the tiers that may use it; a feature not listed is open to
   *  everyone who can use /embed create. */
  feature_access: Record<string, string[]>;
  /** Embed Channels: where members may use embeds; no ids is every channel. */
  channels?: { mode: string; ids: string[]; damaged?: boolean };
  /** Ping Rules: who may ping whom in a Components message. Saved as `{ rules, was }`
   *  (`components/settings/pingRules.ts`). */
  ping_rules?: PingRule[];
  /** Never Ping. `damaged`: part of what is stored cannot be read. */
  never_ping?: { roles: string[]; members: string[]; damaged?: boolean };
  /** Ping Channels: where members' pings may notify others; no ids is every channel. */
  ping_channels?: { mode: string; ids: string[]; damaged?: boolean };
}

/** One rule of Ping Rules. `id` is "" for one that is not saved yet; a `damaged` one allows
 *  nothing and can only be removed. */
export interface PingRule {
  id: string;
  from: { roles: string[]; members: string[] };
  to: { roles: string[]; members: string[] };
  damaged?: boolean;
}

/** A line the save answers for the page (the panel's followups): Embed creation switched
 *  on by a first tier save, or Color Sets lines skipped or colors already present. (A tier
 *  chosen that holds no role is refused since 2026-12-24, never a notice.) */
export interface SaveNotice {
  tone: "success" | "warning";
  text: string;
}

// ── Color Sets (round G3b, 2026-12-23: a draft and a Save of their own) ─────

export interface ColorSetColor {
  name: string;
  value: number;
}

/** An assignment that no longer gives anyone the set (what Remove missing removes). */
export interface ColorSetTarget {
  type: "tier" | "role";
  id: string;
  label: string;
}

/** One saved set as the panel shows it: its tiers (of the five) and its roles still on
 *  the server. */
export interface ColorSetView {
  id: string;
  name: string;
  colors: ColorSetColor[];
  tiers: string[];
  roles: string[];
  missing: ColorSetTarget[];
}

/** The panel's numbers, from storage/settings/color_rules.py (the page hard-codes none). */
export interface ColorSetLimits {
  max_colors_per_set: number;
  min_colors_per_set: number;
  set_name_min: number;
  set_name_max: number;
  colors_text_max: number;
  default_color_text_max: number;
  set_role_pick_max: number;
}

/** The panel's texts the page shows, without their Discord marks. */
export interface ColorSetWords {
  setup_title: string;
  setup_body: string[];
  free_on: string;
  free_off: string;
  colors_hint: string;
  unnamed_set: string;
}

/** `color_sets` of the settings answer, and of every Color Sets save. */
export interface ColorSetsState {
  /** "#RRGGBB", or null while no default color is stored (the setup step). */
  default_color: string | null;
  free_color_access: boolean;
  /** Whether the starter palettes were handed out (or the server already had sets). */
  seeded: boolean;
  sets: ColorSetView[];
  limits: ColorSetLimits;
  words: ColorSetWords;
}

/** One set of a save: a new one (`id` null) or a change to a saved one. */
export interface ColorSetSaveEntry {
  key: string;
  id: string | null;
  name?: string;
  colors_text?: string;
  /** `[place, value]` of each color to remove, as loaded. */
  removed?: [number, number][];
  add_text?: string;
  tiers?: string[];
  shown_tiers?: string[];
  roles?: string[];
  shown_roles?: string[];
  remove_missing?: boolean;
  deleted?: boolean;
}

/** PUT /guilds/{id}/settings/color-sets. */
export interface ColorSetsSave {
  default_color_text?: string;
  free_color_access?: boolean;
  sets?: ColorSetSaveEntry[];
  /** Sent after the admin agreed to the confirmations a 409 answered. */
  confirmed?: boolean;
}

export interface ColorSetsSaveResult {
  color_sets: ColorSetsState;
  notices: SaveNotice[];
}

/** A 400 refusal, in the panel's words, naming the set it is about (null: the page). A
 *  change another admin made first, found during the writes, also says what was applied
 *  and the state now. */
export interface ColorSetRefusal {
  set: string | null;
  title: string;
  body: string;
  code: string;
  applied?: string[];
  color_sets?: ColorSetsState | null;
}

/** A 503: some writes could not be made. What was applied, and the state now (null when
 *  it could not be read either). */
export interface ColorSetsFailure {
  message: string;
  applied: string[];
  color_sets: ColorSetsState | null;
}

export interface GuildSettings {
  roles: RolesSection;
  server: ServerSection;
  wyr: WyrSection;
  new_members: NewMembersSection;
  announcement: AnnouncementSection;
  tag_tracker: TagTrackerSection;
  drops: DropsSection;
  suggestions: SuggestionsSection;
  gamertags: GamertagsSection;
  boost: BoostSection;
  guide: GuideSection;
  embed: EmbedSection;
  setup_complete: boolean;
}

export type SettingsSection = keyof Omit<GuildSettings, "setup_complete">;

export type SettingsPatch = Partial<{
  [K in SettingsSection]: Partial<GuildSettings[K]>;
}>;

export interface SettingsResponse {
  config: GuildSettings;
  defaults: GuildSettings;
  panel_role: PanelRole;
  /** Whether Discord lets this server have a server tag (GUILD_TAGS feature).
   *  null when the dashboard could not ask Discord. */
  tag_tracker_available?: boolean | null;
  /** The settings layout (round G1b, 2026-12-23): the rail, the order and the names, read
   *  through the engine's `asSettingsLayout` (`_engine/api/layout.ts`). */
  layout?: unknown;
  /** Color Sets (round G3b, 2026-12-23), beside the config, never inside `config.embed`;
   *  null when they could not be read (the rest of the page still loads). */
  color_sets?: ColorSetsState | null;
  /** Every channel Embed Channels can list; empty when they could not be read. */
  embed_channel_choices?: Channel[];
  /** Every role Ping Rules and Never Ping can name, managed ones included; empty when they
   *  could not be read. */
  ping_role_choices?: Role[];
}

// ── Fleet staff dashboard ─────────────────────────────────────────────────

/** GET /api/staff/me - the session's fleet staff permissions; anyone holding none gets a 404, read as no permissions. */
export interface StaffMe {
  permissions: string[];
}

/** One responsibility: something that needs a person. Only items the viewer holds. */
export interface StaffItem {
  id: string;
  label: string;
  /** How many are waiting; null when it could not be counted. */
  count: number | null;
  /** Where it is handled, as an app path. */
  path: string;
}

/** GET /api/staff/summary */
export interface StaffSummary {
  /** The viewer's own Codex staff permissions. */
  permissions: string[];
  /** Servers the bot is in. Null until the bot has filled its server list. */
  servers: number | null;
  /** Members across the servers whose member count is known. */
  members: number | null;
  /** How many servers `members` covers. */
  members_known_for: number | null;
  items: StaffItem[];
}

/** One server in GET /api/staff/servers - these fields and nothing else. */
export interface StaffServer {
  guild_id: string;
  name: string | null;
  icon_url: string | null;
  member_count: number | null;
  /** ISO-8601: when the bot first recorded this server. */
  first_seen_at: string | null;
  /** Uses in the last 30 days; null until any use is recorded. */
  usage_30d: number | null;
  /** Per-feature uses in the last 30 days (feature key -> count). */
  features_30d?: Record<string, number>;
}

export interface StaffServerList {
  servers: StaffServer[];
  /** Servers the bot has left (not listed). Null until the server list is filled. */
  left_count: number | null;
  /** Feature keys active in any server over the last 30 days. */
  available_features?: string[];
}

/** One command, button, or sub-metric, ranked by use. */
export interface UsageFeature {
  name: string;
  count: number;
  /** How many servers used it in the window. */
  servers: number;
}

/** One tracked feature rolled up across the window, with its sub-metrics. */
export interface FeatureUsage {
  key: string;
  total: number;
  /** How many servers used this feature in the window. */
  servers: number;
  metrics: UsageFeature[];
}

/** GET /api/staff/usage */
export interface StaffUsage {
  days: number;
  /** When narrowed to one feature, its key; otherwise null. */
  feature?: string | null;
  /** Null while the bot has not recorded any use yet; then every list is empty. */
  total: number | null;
  /** Present server count for adoption context ("used in X of Y servers"). */
  active_server_count?: number | null;
  /** Every day of the window, oldest first, zero days included. */
  daily: { date: string; total: number }[];
  features?: FeatureUsage[];
  commands: UsageFeature[];
  components: UsageFeature[];
  top_servers: { guild_id: string; name: string | null; total: number }[];
}

export type UsageWindowDays = 7 | 30 | 90;
