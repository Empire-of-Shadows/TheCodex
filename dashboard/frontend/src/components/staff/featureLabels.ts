/*
 * The ONE place a recorded feature name becomes words a person reads.
 *
 * The bot records each slash command by its qualified name ("question stats") and
 * each button or menu by a stable prefix of its id ("g:nav", "wyr:option1");
 * the API hands those raw names over unchanged. Anything not listed here is
 * shown as its raw name, so a feature the bot starts counting tomorrow still
 * appears, just without a friendly label until one is added below.
 */

import { DAILY_QUESTIONS } from "../dailyQuestions";

const COMMAND_LABELS: Record<string, string> = {
  help: "/help",
  privacy: "/privacy",
  drop: "/drop",
  suggest: "/suggest",
  suggestions: "/suggestions",
  whitelist: "/whitelist",
  "gamertag manage": "/gamertag manage",
  "gamertag view": "/gamertag view",
  "gamertag post": "/gamertag post",
  "admin panel": "/admin panel",
  "embed create": "/embed create",
  "embed edit": "/embed edit",
  "embed colors": "/embed colors",
  "embed features": "/embed features",
  "Clone Embed": "Clone Embed (message menu)",
  "question submit": "/question submit",
  "question stats": "/question stats",
  "question notify": "/question notify",
  "question results": "/question results",
  "question leaderboard": "/question leaderboard",
  "questionbank review": "/questionbank review",
  "questionbank add": "/questionbank add",
  "questionbank stats": "/questionbank stats",
  // The names these commands had until 2026-12-26: the days counted under them stay stored.
  "wyr submit": "/question submit (before the rename)",
  "wyr stats": "/question stats (before the rename)",
  "wyr notify": "/question notify (before the rename)",
  "wyr results": "/question results (before the rename)",
  "wyr leaderboard": "/question leaderboard (before the rename)",
  "wyrbank review": "/questionbank review (before the rename)",
  "wyrbank add": "/questionbank add (before the rename)",
  "wyrbank stats": "/questionbank stats (before the rename)",
  "status set": "/status set",
  "status save": "/status save",
  "status list": "/status list",
  "status clear": "/status clear",
};

const COMPONENT_LABELS: Record<string, string> = {
  // Guide
  "g:nav": "Guide: open page",
  "g:channel": "Guide: channel button",
  "g:role": "Guide: role button",
  "g:house": "Guide: join house",
  "g:gamertags": "Guide: gamertags button",
  "g:back": "Guide: Back button",
  "g:home": "Guide: Home button",
  "g:search": "Guide: Search button",
  "g:_select": "Guide: page dropdown",
  "g:_uselect": "Guide: custom dropdown",
  "g:_sections": "Guide: section dropdown",
  // Greeting
  "gr:open_guide": "Greeting: open guide",
  "gr:server_info": "Greeting: server info",
  "gr:channel_list": "Greeting: channel list",
  "gr:getting_started": "Greeting: getting started",
  "gr:suggest": "Greeting: suggest",
  "gr:browse_drops": "Greeting: browse drops",
  "gr:server_rules": "Greeting: server rules",
  "gr:role_info": "Greeting: role info",
  "gr:house": "Greeting: join house",
  "gr:gamertags": "Greeting: gamertags button",
  "gr:_select": "Greeting: dropdown",
  // Info Board
  "b:r": "Info Board: private reply",
  "b:channel": "Info Board: channel button",
  "b:role": "Info Board: role button",
  "b:house": "Info Board: join house",
  "b:gamertags": "Info Board: gamertags button",
  "b:_select": "Info Board: dropdown",
  // Daily Questions
  "wyr:option1": `${DAILY_QUESTIONS}: vote option 1`,
  "wyr:option2": `${DAILY_QUESTIONS}: vote option 2`,
  "wyr:option3": `${DAILY_QUESTIONS}: vote option 3`,
  "wyr:option4": `${DAILY_QUESTIONS}: vote option 4`,
  "wyr:option5": `${DAILY_QUESTIONS}: vote option 5`,
  "wyr:results": `${DAILY_QUESTIONS}: Show Results`,
  "wyr:notify": `${DAILY_QUESTIONS}: notification toggle`,
  "wyr:sub:approve": `${DAILY_QUESTIONS} submission: Approve`,
  "wyr:sub:reject": `${DAILY_QUESTIONS} submission: Reject`,
  "wyr:sub:nsfw": `${DAILY_QUESTIONS} submission: Mark NSFW`,
  // Suggestions
  upvote: "Suggestion: Upvote",
  downvote: "Suggestion: Downvote",
  love: "Suggestion: Love",
  thinking: "Suggestion: Thinking",
  // /help
  "codex:help:category": "Help topic menu",
  "codex:help:close": "Help close button",
};

/*
 * A feature's name, for the staff page and for the server overview's Feature
 * usage tile (owner ruling 2026-12-24: the tile names features from here, never
 * from a table of its own). A usage feature that is a feature of the settings layout has
 * its name there (round J5, 2026-12-25; pinned by test_settings_layout.py, since these
 * pages' answers carry no layout); the others are no settings feature.
 */
const FEATURE_GROUP_LABELS: Record<string, string> = {
  guide: "Guide",
  greeting: "Greetings",
  board: "Info Board",
  wyr: DAILY_QUESTIONS,
  suggestions: "Suggestions",
  gamertags: "Gamertags",
  drops: "Updates & Drops",
  embeds: "Embed Settings",
  announcements: "Announcements",
  admin: "Admin Panel",
  privacy: "Privacy",
  help: "Help",
};

/*
 * Looked up by metric alone, whatever the feature, so a name two features
 * share must mean the same thing in both (role_added on the Guide and the
 * Info Board, vote_cast on Daily Questions and Suggestions). Since
 * 2026-12-09 a direct action is counted only when it actually happened, and
 * an undo has its own metric. The older press counts (vote, notify,
 * review_nsfw_toggle, and the role buttons inside action) keep their labels
 * for the days they cover.
 */
const FEATURE_METRIC_LABELS: Record<string, string> = {
  nav: "Page navigation",
  search: "Searches",
  action: "Button actions",
  mention: "Bot mention Q&A",
  sent: "Greetings sent",
  button: "Greeting buttons",
  house_join: "House joins (IPC)",
  role_added: "Roles given",
  role_removed: "Roles removed",
  vote: "Votes",
  vote_cast: "Votes cast",
  vote_changed: "Votes changed",
  vote_removed: "Votes taken back",
  results: "Results viewed",
  notify: "Notification toggles",
  notify_menu: "Notification menu opened",
  pings_on: "Question pings turned on",
  pings_off: "Question pings turned off",
  submit_opened: "Submission forms opened",
  submit: "Submissions",
  reject_opened: "Reject forms opened",
  review: "Submission reviews",
  review_nsfw_toggle: "Age-restricted switches in review",
  review_marked_nsfw: "Marked age-restricted in review",
  review_unmarked_nsfw: "Age restriction removed in review",
  bank_review: "Question bank reviews opened",
  bank_add_opened: "Question bank add forms opened",
  bank_added: "Questions added to the shared bank",
  bank_stats: "Question bank totals viewed",
  stats: "Stats & leaderboards",
  posted: "Daily questions posted",
  submitted: "Suggestions submitted",
  view: "Views",
  browse: "Drops browsed",
  create_opened: "Embed builders opened",
  create: "Embeds created",
  edit_opened: "Embed builders opened for an edit",
  builder_step: "Embed builder steps",
  edit: "Embeds edited",
  components_create: "Components messages created",
  components_edit: "Components messages edited",
  clone_opened: "Clone pickers opened",
  clone: "Embeds cloned",
  utility: "Embed utilities",
  manage_opened: "Gamertag screens opened",
  tags_saved: "Gamertags saved",
  tag_changed: "Gamertags changed",
  tag_removed: "Gamertags removed",
  sharing_set: "Gamertag sharing changed",
  tags_posted: "Gamertags posted",
  post_removed: "Gamertag posts removed",
  thread_created: "Threads created",
  panel_open: "Panel opened",
  panel_action: "Panel actions",
  interact: "Menu interactions",
  command: "Other commands",
  status_set_opened: "Bot status forms opened",
  status_set: "Bot status set",
  status_save_opened: "Status preset forms opened",
  status_saved: "Status presets saved",
  status_list: "Status preset lists opened",
  status_cleared: "Bot status cleared",
  use: "Uses",
};

/** Readable label for a top-level feature key. */
export function featureGroupLabel(key: string): string {
  const known = FEATURE_GROUP_LABELS[key];
  if (known) return known;
  const cleaned = words(key);
  return cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1) : key;
}

/** Readable label for a feature sub-metric. */
export function featureMetricLabel(metric: string): string {
  const known = FEATURE_METRIC_LABELS[metric];
  if (known) return known;
  const cleaned = words(metric);
  return cleaned ? cleaned.charAt(0).toUpperCase() + cleaned.slice(1) : metric;
}

/** "panel_roles" -> "panel roles". */
function words(part: string): string {
  return part.replace(/[_-]+/g, " ").trim();
}

/** A readable label for a recorded command or button name; the raw name when unknown. */
export function featureLabel(name: string): string {
  const known = COMMAND_LABELS[name] ?? COMPONENT_LABELS[name];
  if (known) return known;
  // The admin panel and /privacy panel's own buttons: eos:<module>:<action>.
  const panel = /^eos:([^:]+):([^:]+)$/.exec(name);
  if (panel) {
    const label = `${words(panel[1])} ${words(panel[2])}`.trim();
    return label ? `Admin panel: ${label}` : name;
  }
  return name;
}
