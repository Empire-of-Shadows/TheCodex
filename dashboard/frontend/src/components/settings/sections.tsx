import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import type {
  Channel,
  EmbedSection,
  GuildSettings,
  Role,
  SettingsSection,
} from "../../api/types";
import {
  ChannelField,
  FRow,
  MultiOptionField,
  MultiRoleField,
  OptionSelect,
  RoleField,
  TextareaField,
  TextField,
  ToggleField,
} from "../../_engine/components/settings/fields";
import {
  ARCHIVE_OPTIONS,
  HOUR_OPTIONS,
  MINUTE_OPTIONS,
} from "../../_engine/components/settings/options";
import { TimezoneField } from "../../_engine/components/settings/timezone";
import { ReadySwitch } from "../../_engine/components/permissions/SwitchReadiness";
import type { LockedReduction } from "../../_engine/components/permissions/SwitchReadiness";
import type { ChannelNames } from "../../_engine/components/permissions/PermissionProblem";
import type { SwitchReadinessResponse } from "../../_engine/api/permissions";
import type {
  LayoutPiece,
  LayoutRenderers,
  LayoutTarget,
  LayoutUnit,
} from "../../_engine/components/settings/LayoutForm";
import {
  ACCOUNT_AGE_OPTIONS,
  DROPS_TRACKER_BUCKETS,
  PANEL_ACCESS_ROLE_MAX,
  WYR_CATEGORY_OPTIONS,
  WYR_CLEANUP_OPTIONS,
  WYR_FORMAT_OPTIONS,
  WYR_MAX_PENDING_OPTIONS,
  WYR_SOURCE_OPTIONS,
} from "./options";
import { NO_SERVER_TAGS, hasValue, type FieldErrors } from "./requirements";
import {
  ColorDefaultField,
  ColorFreeField,
  ColorSetsEditor,
  ColorSetsUnavailable,
  ColorSetupNotice,
  type ColorSetsController,
} from "./ColorSetsEditor";

/*
 * The settings form's fields, one renderer per entry of the settings layout.
 *
 * Round G1b (2026-12-23, owner rulings: the panel and the dashboard list the same
 * settings in the same order with the panel's names, declared once in
 * storage/settings/layout.py). The order, the groups (each a titled block) and every name
 * come from the layout the settings answer carries; the engine's `LayoutForm` draws them
 * and calls the renderer below for each entry, by its key: an item's key, or the stored
 * path of a switch and of a value a group stores itself. A renderer draws the field with
 * the layout's label (`t.label`, a part's `label`), never a name of its own; what is
 * written here is how each field works: its channel types, length limits, options, help
 * text, notes and the switch readiness. Master switches read "Enabled" (owner ruling
 * 2026-12-23). `test_settings_layout.py` fails on an entry with no renderer and on a
 * renderer with no entry.
 *
 * Round E1 (2026-12-22, owner rulings): every switch the permission manifest knows is a
 * `SettingSwitch`, greyed out BEFORE anyone presses it when the bot could not honour it
 * (the engine's `ReadySwitch`, with the missing permissions and Grant permissions beside
 * it; a switch that is on never is). A feature's settings are unchangeable while the
 * feature is off (the save refuses the same change, the manifest's `SettingsLock`):
 * `LayoutForm` wraps them in the engine's `LockedSettings`, from the lock the layout names
 * for each value. `notes` are what a switched-on feature still waits for (`sectionNotes`),
 * never holding Save off.
 *
 * Round E3 (2026-12-22, "no dead ends"): a lock never refuses a reduction, so each field
 * that is on or set offers its way out (`waysOut`: switch a sub-switch off, clear a
 * channel or role), handed to the lock it sits under; a switch that is on in the SAVED
 * settings (`stored`) is never greyed out, so one unticked by mistake can be ticked back.
 *
 * Round F2 (2026-12-23, owner rulings "until settings are enabled, hide their settings" and
 * "a saved setting should never prevent enabling of a feature"): the page passes `hides`,
 * so while a feature is off its locked settings draw nothing and a block holding nothing
 * but locked settings goes with them, title and all. Nothing saved can keep a switch from
 * going on, so the way-out buttons are never drawn while hidden; what a saved setting
 * lacks comes back with the save as its warnings.
 */

/** What a form needs to judge its switches before a press (`useSwitchReadiness`). */
export interface SwitchReadinessProps {
  readiness: SwitchReadinessResponse | null;
  guildId: string;
  reload: () => Promise<SwitchReadinessResponse>;
  onReadiness: (value: SwitchReadinessResponse) => void;
  channelNames?: ChannelNames;
  /** A switch's value as SAVED, by its manifest path (undefined when unknown). */
  stored?: (path: string) => boolean | undefined;
}

/** What the renderers read from the page. */
export interface RenderContext {
  guildId: string;
  draft: GuildSettings;
  /** Replaces one section of the draft (nothing is saved until the entry is). */
  update: <K extends SettingsSection>(key: K, value: GuildSettings[K]) => void;
  channels: Channel[];
  roles: Role[];
  ready?: SwitchReadinessProps;
  /** What a switched-on feature still waits for (`sectionNotes`), per section. */
  notes: (section: SettingsSection) => FieldErrors;
  /** What a switched-on feature cannot run without (`sectionErrors`), per section. */
  errors: (section: SettingsSection) => FieldErrors;
  /** GUILD_TAGS from Discord; null/undefined when unknown. */
  tagAvailable?: boolean | null;
  /** Whether the saved Tag Tracker setting is on. */
  tagWasOn?: boolean;
  /** The admin pages' address builder (`useAdminHref`). */
  adminHref: (path: string) => string;
  /** Embed Settings' tiers in order, `[key, label]`, read from the layout's Role Tier
   *  Mapping entries (so the tiers and their names are declared once). */
  embedTiers: [string, string][];
  /** Color Sets' draft and their own Save (round G3b, `useColorSets`). */
  colorSets: ColorSetsController;
}

/** A way out of a locked section, one per setting that is on or set (round E3): a
 *  "switch_off" entry while its value is true, a "clear" entry while it holds a value
 *  (`hasValue`, the engine's `has_value`). Each applies to the draft; the admin saves. */
function waysOut(
  ...ways: Array<[string, "switch_off" | "clear", unknown, () => void]>
): LockedReduction[] {
  return ways
    .filter(([, action, present]) => (action === "switch_off" ? present === true : hasValue(present)))
    .map(([label, action, , onReduce]) => ({ label, action, onReduce }));
}

/** A manifest switch: the engine's `ReadySwitch` when the page gave its readiness. */
function SettingSwitch({
  ready,
  path,
  label,
  value,
  onChange,
  description,
  disabled,
}: {
  ready?: SwitchReadinessProps;
  path: string;
  label: string;
  value: boolean;
  onChange: (v: boolean) => void;
  description?: string;
  disabled?: boolean;
}) {
  if (!ready) {
    return (
      <ToggleField
        label={label}
        value={value}
        onChange={onChange}
        description={description}
        disabled={disabled}
      />
    );
  }
  return (
    <ReadySwitch
      path={path}
      label={label}
      value={value}
      storedValue={ready.stored?.(path)}
      onChange={onChange}
      description={description}
      disabled={disabled}
      readiness={ready.readiness}
      guildId={ready.guildId}
      reload={ready.reload}
      onReadiness={ready.onReadiness}
      channelNames={ready.channelNames}
    />
  );
}

/** A plain note of what a switched-on feature still waits for. */
function PendingNote({ text }: { text?: string }) {
  if (!text) return null;
  return (
    <p className="muted" role="note" style={{ margin: 0 }}>
      {text}
    </p>
  );
}

/** Text (0) or announcement (5). Every channel picker here takes both, because
 *  only the bot posts in those channels (or, for Announcements, the channel is
 *  the announcement channel itself). The one exception is the Guide Channel,
 *  where members type, which stays text only. Matches the panel's pickers. */
const POSTING_CHANNEL_TYPES = [0, 5];

/** The label of a two-part item's `i`th part (the layout's own name for that value). */
function partLabel(t: LayoutTarget, i: number): string {
  return t.parts[i]?.label || t.label;
}

const field = (node: ReactNode): LayoutPiece => ({ field: node });
const full = (node: ReactNode): LayoutPiece => ({ full: node });
const block = (node: ReactNode): LayoutPiece => ({ block: node });
const unit = (pieces: LayoutPiece[], reductions?: LockedReduction[]): LayoutUnit => ({ pieces, reductions });

/** The master switch's label on every feature and group (owner ruling 2026-12-23). */
const ENABLED = "Enabled";

/**
 * Help texts per settings entry, for the rail search beside the layout's own labels (the
 * descriptions below; a stale one costs findability, not data).
 */
export const SEARCH_TEXT: Record<string, readonly string[]> = {
  admin_roles: ["Full admin access (acts like Manage Server).", "Who can manage"],
  new_members: [
    "Master toggle for new-member processing.",
    "Kicks accounts younger than the Account Age Requirement.",
    "Setting a channel turns greetings on. Clear it to stop them.",
    "Setting a role turns the whitelist on: whitelisted accounts get past Auto-Kick and get this role until they meet the age requirement. Clear it to stop the whitelist.",
    "Only used when no Whitelist Role is picked above: the bot gives an existing role with exactly this name. It never creates one.",
    "Greeting",
  ],
  guide_settings: ["Optional - restrict /guide invocation to this channel.", "Builder"],
  board_settings: ["Info board", "Builder"],
  announcements: [
    "Delete the discussion thread when the announcement is deleted.",
    "Placeholders",
  ],
  updates_drops: ["Role allowed to manage drops via /drop.", "Updates", "Free", "Prime"],
  suggestions: ["Staff get a copy of each new suggestion here. Leave it empty to send no copy."],
  holiday_art: [
    "Seasonal pictures for Halloween, Christmas and New Year. Switch it off to keep the standard pictures all year.",
    "Halloween",
    "Christmas",
    "New Year",
  ],
  trackers: [
    "Filled in by TheCodex from members wearing your tag. Members are matched by your server, so another server's tag with the same letters never counts.",
    "Role granted to members wearing the tag.",
  ],
  wyr_settings: [
    "Would You Rather",
    "Pinged on each post, and self-assignable by members. Leave blank for no ping.",
    "Offer the ping role to members who vote or check results without it.",
    "Shared questions are the pool every server draws from. Questions you add yourself stay private to this server.",
    "A question of a type you have not ticked stays in the bank and is never posted. At least one type has to stay ticked.",
    "Suggestions go to a review channel first. Nothing reaches the daily post until someone approves it.",
    "Where member suggestions land to be approved or rejected.",
    "Members with this role can approve or reject suggestions.",
    "Once a member has this many suggestions awaiting review, they wait for one to be handled before sending another.",
    "NSFW questions are only posted in age-restricted channels. If the WYR channel is not age-restricted, SFW questions are posted instead.",
    "Days before old message-question mappings are pruned.",
  ],
  embed_settings: [
    "/embed create",
    "Embed builder",
    "Components messages",
    "Tiers do not include each other, so add a role to every tier it should unlock.",
    "Character limit",
    "Used only when no tier limit applies to the member.",
    "Only members in the chosen tiers can use this.",
    "Color sets",
    "Palette",
    "Embed colors",
    "Server default color",
    "Create a set",
    "Save Color Sets",
  ],
  delete_server_data: ["Reset", "Delete", "Wipe"],
};

/** The panel's note on every tier's role picker (`_TIER_ROLES_NOTE`). */
const TIER_ROLES_NOTE = "Tiers do not include each other, so add a role to every tier it should unlock.";

/** The most roles one tier holds: the panel's tier picker (`embed_rules.TIER_ROLE_MAX`). */
const TIER_ROLE_MAX = 25;

/** The digits a description limit box holds: the panel's limit forms (`modal_max_length`,
 *  1 to 4000). */
const LIMIT_DIGITS = 4;

/** A typed limit: a number once it is one, else the text as typed (the save refuses it
 *  in the panel's words, "Please enter a valid number (1-4000)."). */
function typedLimit(text: string): number | string {
  const trimmed = text.trim();
  return /^\d+$/.test(trimmed) ? Number(trimmed) : text;
}

/**
 * Every renderer the settings layout asks for, keyed as `LayoutForm` asks: an item's key,
 * or the stored path of a switch or of a value a group stores itself.
 */
export function settingsRenderers(ctx: RenderContext): LayoutRenderers {
  const { guildId, draft, update, channels, roles, ready, adminHref } = ctx;
  const wyr = draft.wyr;
  const nm = draft.new_members;
  const ann = draft.announcement;
  const drops = draft.drops;
  const tracker = drops.tracker_channels ?? {};
  const tag = draft.tag_tracker;
  const boost = draft.boost;
  const guide = draft.guide;
  const setWyr = (v: Partial<typeof wyr>) => update("wyr", { ...wyr, ...v });
  const setNm = (v: Partial<typeof nm>) => update("new_members", { ...nm, ...v });
  const setAnn = (v: Partial<typeof ann>) => update("announcement", { ...ann, ...v });
  const setDrops = (v: Partial<typeof drops>) => update("drops", { ...drops, ...v });
  const setTag = (v: Partial<typeof tag>) => update("tag_tracker", { ...tag, ...v });
  const setBoost = (v: Partial<typeof boost>) => update("boost", { ...boost, ...v });
  const setGuide = (v: Partial<typeof guide>) => update("guide", { ...guide, ...v });
  const wyrNotes = ctx.notes("wyr");
  const dropsNotes = ctx.notes("drops");
  const tagNotes = ctx.notes("tag_tracker");
  const boostNotes = ctx.notes("boost");
  const tagErrors = ctx.errors("tag_tracker");
  const annErrors = ctx.errors("announcement");
  const tagAvailable = ctx.tagAvailable;
  const tagWasOn = ctx.tagWasOn;

  // -- Embed Settings (round G3a, 2026-12-23) -------------------------------------------
  // The role-to-tier map is one stored map keyed by role id (a role can be in several
  // tiers); each tier's picker edits that role list for its tier, as the panel's tier
  // picker does (`set_roles_for_tier`). The save writes only the leaves that changed.
  const embed = draft.embed;
  const setEmbed = (v: Partial<EmbedSection>) => update("embed", { ...embed, ...v });
  const roleTier = embed.role_tier ?? {};
  const limits = embed.description_limits ?? {};
  const tierLimits = limits.tier_limits ?? {};
  const access = embed.feature_access ?? {};
  const tierName = (tier: string) => ctx.embedTiers.find(([key]) => key === tier)?.[1] ?? tier;
  const rolesOfTier = (tier: string) =>
    Object.entries(roleTier).filter(([, tiers]) => (tiers ?? []).includes(tier)).map(([rid]) => rid);
  const setTierRoles = (tier: string, ids: string[]) => {
    const next: Record<string, string[]> = {};
    for (const [rid, tiers] of Object.entries(roleTier)) {
      // A role that keeps the tier keeps it where it was, so re-picking changes nothing.
      const kept = (tiers ?? []).filter((x) => x !== tier || ids.includes(rid));
      if (ids.includes(rid) && !kept.includes(tier)) kept.push(tier);
      if (kept.length) next[rid] = kept;
    }
    for (const rid of ids) if (!(rid in next)) next[rid] = [tier];
    setEmbed({ role_tier: next });
  };
  /** A tier entry: Role Tier Mapping's picker (no stored value of its own: the map is the
   *  group's), or Description Limits' limit (its own stored leaf). Both groups name their
   *  tiers by the tier key, and the renderers are keyed by item key. */
  const tierEntry = (t: LayoutTarget): LayoutPiece => {
    const tier = t.key;
    if (t.parts.length === 0) {
      return field(
        <MultiRoleField
          label={t.label}
          value={rolesOfTier(tier)}
          roles={roles}
          max={TIER_ROLE_MAX}
          allowCreate={false}
          onChange={(ids) => setTierRoles(tier, ids)}
        />,
      );
    }
    const stored = tierLimits[tier];
    const hasRoles = rolesOfTier(tier).length > 0;
    const setLimit = (text: string) => {
      const next = { ...tierLimits };
      if (text.trim() === "") delete next[tier];
      else next[tier] = typedLimit(text);
      setEmbed({ description_limits: { ...limits, tier_limits: next } });
    };
    return field(
      <TextField
        label={t.label}
        value={stored === undefined || stored === null ? "" : String(stored)}
        maxLength={LIMIT_DIGITS}
        placeholder="e.g., 1000  (1-4000)"
        onChange={setLimit}
        // The panel's "Tier Not Configured" gate: a limit for a tier no role is in would
        // be dead configuration. A limit already saved there can still be cleared.
        disabled={!hasRoles && (stored === undefined || stored === null || stored === "")}
        description={
          hasRoles
            ? `Set the character limit for ${tierName(tier)} embed descriptions (1-4000). Leave it empty to use the default.`
            : `${tierName(tier)} has no roles assigned yet, so a limit here would have no effect. Give it a role first. A limit already saved here can be cleared.`
        }
      />,
    );
  };
  /** A builder part in Feature Access: the tiers that may use it, none ticked = everyone. */
  const featureEntry = (t: LayoutTarget): LayoutPiece =>
    field(
      <MultiOptionField<string>
        label={t.label}
        value={access[t.key] ?? []}
        options={ctx.embedTiers}
        onChange={(tiers) => {
          const next = { ...access };
          if (tiers.length) next[t.key] = tiers;
          else delete next[t.key];
          setEmbed({ feature_access: next });
        }}
        // A tier can be chosen only while it holds a role: the save refuses one with
        // none ("Tier Not Configured", owner ruling 2026-12-23).
        description="Only members in the chosen tiers can use this. Tick no tier to leave it open to everyone who can use /embed."
      />,
    );

  return {
    // -- Panel Access Roles ----------------------------------------------------------------
    "roles.admin_role_ids": (t) =>
      full(
        <MultiRoleField
          label={t.label}
          description="Full admin access (acts like Manage Server)."
          value={draft.roles.admin_role_ids ?? []}
          roles={roles}
          max={PANEL_ACCESS_ROLE_MAX}
          onChange={(v) => update("roles", { ...draft.roles, admin_role_ids: v })}
        />,
      ),

    // -- Holiday Artwork -------------------------------------------------------------------
    // The feature's own value (round G2, 2026-12-23: it was panel only). On when never set,
    // the same meaning as the panel's On / Off (admin/actions/artwork_actions.py); no
    // permission need and no lock. Its save sends only this value, never the Admin Channel
    // that shares the `server` section.
    "server.holiday_art_enabled": (t) =>
      field(
        <ToggleField
          label={t.label}
          value={draft.server.holiday_art_enabled !== false}
          onChange={(v) => update("server", { ...draft.server, holiday_art_enabled: v })}
          description="Seasonal pictures for Halloween, Christmas and New Year. Switch it off to keep the standard pictures all year."
        />,
      ),

    // -- New Members -----------------------------------------------------------------------
    // Every setting below the switch is locked while it is off (round E1): a sub-switch
    // locked there shows no permission problem until New Members is on.
    "new_members.enabled": () =>
      field(
        <SettingSwitch
          ready={ready}
          path="new_members.enabled"
          label={ENABLED}
          value={nm.enabled}
          onChange={(v) => setNm({ enabled: v })}
          description="Master toggle for new-member processing."
        />,
      ),
    // Round E2 (2026-12-22, owner ruling): Greeting Messages and the Whitelist have no
    // switch. Setting the channel or role is what turns each on, clearing it stops it
    // (the bot's greeting_is_on / whitelist_is_on, requirements.ts greetingOn /
    // whitelistOn). Both stay locked while New Members is off.
    nm_greeting_channel: (t) =>
      unit(
        [field(
          <ChannelField
            label={t.label}
            value={nm.greeting_channel_id}
            channels={channels}
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => setNm({ greeting_channel_id: v })}
            description="Setting a channel turns greetings on. Clear it to stop them."
          />,
        )],
        waysOut([t.label, "clear", nm.greeting_channel_id, () => setNm({ greeting_channel_id: null })]),
      ),
    nm_greeting_builder: (t) =>
      block(
        <p className="muted" style={{ margin: 0 }}>
          What the greeting actually says is put together in the{" "}
          <Link to={adminHref(`/settings/guilds/${guildId}/builder?mode=greeting`)}>{t.label}</Link>.
        </p>,
      ),
    nm_account_age: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={nm.account_age_requirement_days}
          options={ACCOUNT_AGE_OPTIONS}
          onChange={(v) => setNm({ account_age_requirement_days: v })}
        />,
      ),
    nm_auto_kick: (t) =>
      unit(
        [field(
          <SettingSwitch
            ready={ready}
            path="new_members.auto_kick"
            label={t.label}
            value={nm.auto_kick}
            onChange={(v) => setNm({ auto_kick: v })}
            description="Kicks accounts younger than the Account Age Requirement."
            disabled={!nm.enabled}
          />,
        )],
        waysOut([t.label, "switch_off", nm.auto_kick, () => setNm({ auto_kick: false })]),
      ),
    nm_whitelist_role: (t) =>
      unit(
        [field(
          <RoleField
            label={t.label}
            value={nm.whitelist_role_id}
            roles={roles}
            onChange={(v) => setNm({ whitelist_role_id: v })}
            description="Setting a role turns the whitelist on: whitelisted accounts get past Auto-Kick and get this role until they meet the age requirement. Clear it to stop the whitelist."
          />,
        )],
        waysOut([t.label, "clear", nm.whitelist_role_id, () => setNm({ whitelist_role_id: null })]),
      ),
    nm_whitelist_role_name: (t) =>
      unit(
        [field(
          <TextField
            label={t.label}
            value={nm.whitelist_role_name}
            maxLength={100}
            onChange={(v) => setNm({ whitelist_role_name: v })}
            description="Only used when no Whitelist Role is picked above: the bot gives an existing role with exactly this name. It never creates one. A name also turns the whitelist on. Clearing the Whitelist Role also clears this name, so a blank name finds no role."
          />,
        )],
        waysOut([t.label, "clear", nm.whitelist_role_name, () => setNm({ whitelist_role_name: "" })]),
      ),

    // -- Guide -----------------------------------------------------------------------------
    "guide.enabled": () =>
      field(
        <SettingSwitch
          ready={ready}
          path="guide.enabled"
          label={ENABLED}
          value={guide.enabled}
          onChange={(v) => setGuide({ enabled: v })}
        />,
      ),
    guide_channel: (t) =>
      unit(
        [field(
          <ChannelField
            label={t.label}
            value={guide.channel_id}
            channels={channels}
            filterType={0}
            onChange={(v) => setGuide({ channel_id: v })}
            description="Optional - restrict /guide invocation to this channel."
          />,
        )],
        waysOut([t.label, "clear", guide.channel_id, () => setGuide({ channel_id: null })]),
      ),
    guide_upload: (t) =>
      block(
        <p className="muted" style={{ margin: 0 }}>
          Guide content (pages, components) is managed in the{" "}
          <Link to={adminHref(`/settings/guilds/${guildId}/builder`)}>{t.label}</Link>.
        </p>,
      ),

    // -- Info Board ------------------------------------------------------------------------
    board_builder: (t) =>
      block(
        <p className="muted" style={{ margin: 0 }}>
          The info board, the posted message with buttons that open private answers, is
          built in the{" "}
          <Link to={adminHref(`/settings/guilds/${guildId}/builder?mode=board`)}>{t.label}</Link>.
        </p>,
      ),

    // -- Announcements ---------------------------------------------------------------------
    ann_channel: (t) =>
      field(
        <ChannelField
          label={t.label}
          value={ann.channel_id}
          channels={channels}
          // Text or Announcement channels, the same two the Discord panel offers.
          channelTypes={POSTING_CHANNEL_TYPES}
          onChange={(v) => setAnn({ channel_id: v })}
          error={annErrors.channel_id}
        />,
      ),
    ann_thread_auto_create: (t) =>
      field(
        <SettingSwitch
          ready={ready}
          path="announcement.thread_auto_create"
          label={t.label}
          value={ann.thread_auto_create}
          onChange={(v) => setAnn({ thread_auto_create: v })}
        />,
      ),
    ann_thread_name_format: (t) =>
      full(
        <TextField
          label={t.label}
          value={ann.thread_name_format}
          maxLength={100}
          onChange={(v) => setAnn({ thread_name_format: v })}
          description="Placeholders: {message_content} {author_name} {channel_name}"
        />,
      ),
    ann_thread_archive: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={ann.thread_auto_archive_duration}
          options={ARCHIVE_OPTIONS}
          onChange={(v) => setAnn({ thread_auto_archive_duration: v })}
        />,
      ),
    ann_thread_welcome: (t) =>
      full(
        <TextareaField
          label={t.label}
          value={ann.thread_welcome_message}
          maxLength={500}
          onChange={(v) => setAnn({ thread_welcome_message: v })}
        />,
      ),
    ann_auto_delete: (t) =>
      field(
        <SettingSwitch
          ready={ready}
          path="announcement.auto_delete_threads"
          label={t.label}
          value={ann.auto_delete_threads}
          onChange={(v) => setAnn({ auto_delete_threads: v })}
          description="Delete the discussion thread when the announcement is deleted."
        />,
      ),

    // -- Updates & Drops -------------------------------------------------------------------
    "drops.enabled": () => [
      field(
        <SettingSwitch
          ready={ready}
          path="drops.enabled"
          label={ENABLED}
          value={drops.enabled}
          onChange={(v) => setDrops({ enabled: v })}
        />,
      ),
      block(<PendingNote text={dropsNotes.channel_id} />),
    ],
    drops_channel: (t) =>
      unit(
        [field(
          <ChannelField
            label={t.label}
            value={drops.channel_id}
            channels={channels}
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => setDrops({ channel_id: v })}
          />,
        )],
        waysOut([t.label, "clear", drops.channel_id, () => setDrops({ channel_id: null })]),
      ),
    drops_hour: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={drops.post_hour}
          options={HOUR_OPTIONS}
          onChange={(v) => setDrops({ post_hour: v })}
        />,
      ),
    drops_minute: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={drops.post_minute}
          options={MINUTE_OPTIONS}
          onChange={(v) => setDrops({ post_minute: v })}
        />,
      ),
    drops_timezone: (t) =>
      field(
        <TimezoneField
          label={t.label}
          value={drops.timezone}
          onChange={(v) => setDrops({ timezone: v })}
        />,
      ),
    // One block: the setting's name over its explanation and one picker per kind of drop.
    // The name labels the block as a group for screen readers (2026-12-23); the ids are
    // fixed because the settings page draws this entry once.
    drops_tracker: (t) =>
      unit(
        [block(
          <div
            className="eos-field"
            role="group"
            aria-labelledby="codex-drops-tracker-label"
            aria-describedby="codex-drops-tracker-desc"
          >
            <label id="codex-drops-tracker-label">{t.label}</label>
            <p id="codex-drops-tracker-desc" className="muted" style={{ margin: "0 0 10px" }}>
              Each of these keeps its own running list in the channel you pick, so
              members can scroll back through one kind of drop without the others in
              the way. Leave one blank to skip it.
            </p>
            <FRow>
              {DROPS_TRACKER_BUCKETS.map((bucket) => (
                <ChannelField
                  key={bucket}
                  label={bucket}
                  value={tracker[bucket] ?? null}
                  channels={channels}
                  channelTypes={POSTING_CHANNEL_TYPES}
                  onChange={(v) =>
                    setDrops({ tracker_channels: { ...tracker, [bucket]: v } })
                  }
                />
              ))}
            </FRow>
          </div>,
        )],
        waysOut(
          ...DROPS_TRACKER_BUCKETS.map((bucket): [string, "clear", unknown, () => void] => [
            bucket, "clear", tracker[bucket] ?? null,
            () => setDrops({ tracker_channels: { ...tracker, [bucket]: null } }),
          ]),
        ),
      ),
    drops_manager_role: (t) =>
      unit(
        [field(
          <RoleField
            label={t.label}
            value={drops.manager_role_id}
            roles={roles}
            onChange={(v) => setDrops({ manager_role_id: v })}
            description="Role allowed to manage drops via /drop."
          />,
        )],
        waysOut([t.label, "clear", drops.manager_role_id, () => setDrops({ manager_role_id: null })]),
      ),

    // -- Suggestions (plus the server-wide admin channel, the staff copy) -----------------
    sug_channel: (t) =>
      field(
        <ChannelField
          label={t.label}
          value={draft.suggestions.channel_id}
          channels={channels}
          channelTypes={POSTING_CHANNEL_TYPES}
          onChange={(v) => update("suggestions", { ...draft.suggestions, channel_id: v })}
        />,
      ),
    sug_admin_channel: (t) =>
      field(
        <ChannelField
          label={t.label}
          value={draft.server.admin_channel_id}
          channels={channels}
          channelTypes={POSTING_CHANNEL_TYPES}
          onChange={(v) => update("server", { ...draft.server, admin_channel_id: v })}
          description="Staff get a copy of each new suggestion here. Leave it empty to send no copy."
        />,
      ),

    // -- Trackers --------------------------------------------------------------------------
    tag_tracker: () => [
      block(
        <p className="muted" style={{ margin: 0 }}>
          Gives a role to every member who is wearing your server tag, and takes
          it back when they stop.
        </p>,
      ),
      block(
        tagAvailable === false ? (
          <p className="eos-field__error" style={{ margin: 0 }}>
            {NO_SERVER_TAGS}
          </p>
        ) : null,
      ),
    ],
    "tag_tracker.enabled": () => [
      field(
        <SettingSwitch
          ready={ready}
          path="tag_tracker.enabled"
          label={ENABLED}
          value={tag.enabled}
          // Switching ON needs server tags; switching OFF always works, and so
          // does keeping a tracker that was already on.
          disabled={tagAvailable === false && !tagWasOn && !tag.enabled}
          onChange={(v) => setTag({ enabled: v })}
        />,
      ),
      block(
        tagErrors.enabled && tagAvailable !== false ? (
          <p className="eos-field__error" style={{ margin: 0 }}>{tagErrors.enabled}</p>
        ) : null,
      ),
      block(<PendingNote text={tagNotes.role_id} />),
    ],
    "tag_tracker.role_id": (t) =>
      unit(
        [field(
          <RoleField
            label={t.label}
            value={tag.role_id}
            roles={roles}
            onChange={(v) => setTag({ role_id: v })}
            description="Role granted to members wearing the tag."
          />,
        )],
        waysOut([t.label, "clear", tag.role_id, () => setTag({ role_id: null })]),
      ),
    "tag_tracker.server_tag": (t) =>
      field(
        <div
          className="eos-field"
          role="group"
          aria-labelledby="codex-server-tag-label"
          aria-describedby="codex-server-tag-desc"
        >
          <label id="codex-server-tag-label">{t.label}</label>
          <p id="codex-server-tag-desc" className="eos-muted" style={{ marginTop: 0, marginBottom: 6 }}>
            Filled in by TheCodex from members wearing your tag. Members are matched
            by your server, so another server's tag with the same letters never counts.
          </p>
          <p style={{ margin: 0 }}>
            {tagAvailable === false
              ? "Not available"
              : tag.server_tag
                ? <code>{tag.server_tag}</code>
                : "Nobody is wearing your tag yet"}
          </p>
        </div>,
      ),
    boost_tracker: () =>
      block(
        <p className="muted" style={{ margin: 0 }}>
          Posts a note in the channel you pick whenever someone boosts the server.
        </p>,
      ),
    "boost.enabled": () => [
      field(
        <SettingSwitch
          ready={ready}
          path="boost.enabled"
          label={ENABLED}
          value={boost.enabled}
          onChange={(v) => setBoost({ enabled: v })}
        />,
      ),
      block(<PendingNote text={boostNotes.channel_id} />),
    ],
    "boost.channel_id": (t) =>
      unit(
        [field(
          <ChannelField
            label={t.label}
            value={boost.channel_id}
            channels={channels}
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => setBoost({ channel_id: v })}
          />,
        )],
        waysOut([t.label, "clear", boost.channel_id, () => setBoost({ channel_id: null })]),
      ),

    // -- WYR Settings ----------------------------------------------------------------------
    "wyr.enabled": () => [
      field(
        <SettingSwitch
          ready={ready}
          path="wyr.enabled"
          label={ENABLED}
          value={wyr.enabled}
          onChange={(v) => setWyr({ enabled: v })}
        />,
      ),
      block(<PendingNote text={wyrNotes.channel_id} />),
    ],
    wyr_channel: (t) =>
      unit(
        [field(
          <ChannelField
            label={t.label}
            value={wyr.channel_id}
            channels={channels}
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => setWyr({ channel_id: v })}
          />,
        )],
        waysOut([t.label, "clear", wyr.channel_id, () => setWyr({ channel_id: null })]),
      ),
    wyr_question_formats: (t) =>
      field(
        <MultiOptionField<string>
          label={t.label}
          value={wyr.question_formats ?? []}
          options={WYR_FORMAT_OPTIONS}
          onChange={(v) => setWyr({ question_formats: v })}
          requireOne
          description="A question of a type you have not ticked stays in the bank and is never posted. At least one type has to stay ticked."
        />,
      ),
    wyr_question_source: (t) =>
      field(
        <OptionSelect<string>
          label={t.label}
          value={wyr.question_source}
          options={WYR_SOURCE_OPTIONS}
          onChange={(v) => setWyr({ question_source: v })}
          description="Shared questions are the pool every server draws from. Questions you add yourself stay private to this server."
        />,
      ),
    // Member Suggestions sit inside the Question Bank (owner ruling 2026-12-23, as on the
    // panel), so they are hidden while WYR is off, and their settings while they are off.
    "wyr.submissions_enabled": () => [
      field(
        <SettingSwitch
          ready={ready}
          path="wyr.submissions_enabled"
          label={ENABLED}
          value={wyr.submissions_enabled}
          onChange={(v) => setWyr({ submissions_enabled: v })}
          description="Suggestions go to a review channel first. Nothing reaches the daily post until someone approves it."
        />,
      ),
      block(<PendingNote text={wyrNotes.submission_review_channel_id} />),
    ],
    wyr_review_channel: (t) =>
      unit(
        [field(
          <ChannelField
            label={t.label}
            value={wyr.submission_review_channel_id}
            channels={channels}
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => setWyr({ submission_review_channel_id: v })}
            description="Where member suggestions land to be approved or rejected."
          />,
        )],
        waysOut([t.label, "clear", wyr.submission_review_channel_id,
          () => setWyr({ submission_review_channel_id: null })]),
      ),
    wyr_reviewer_role: (t) =>
      unit(
        [field(
          <RoleField
            label={t.label}
            value={wyr.submission_moderator_role_id}
            roles={roles}
            onChange={(v) => setWyr({ submission_moderator_role_id: v })}
            description="Members with this role can approve or reject suggestions."
          />,
        )],
        waysOut([t.label, "clear", wyr.submission_moderator_role_id,
          () => setWyr({ submission_moderator_role_id: null })]),
      ),
    wyr_max_pending: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={wyr.submission_max_pending}
          options={WYR_MAX_PENDING_OPTIONS}
          onChange={(v) => setWyr({ submission_max_pending: v })}
          description="Once a member has this many suggestions awaiting review, they wait for one to be handled before sending another."
        />,
      ),
    wyr_ping_role: (t) =>
      unit(
        [field(
          <RoleField
            label={t.label}
            value={wyr.ping_role_id}
            roles={roles}
            onChange={(v) => setWyr({ ping_role_id: v })}
            description="Pinged on each post, and self-assignable by members. Leave blank for no ping."
          />,
        )],
        waysOut([t.label, "clear", wyr.ping_role_id, () => setWyr({ ping_role_id: null })]),
      ),
    wyr_subscribe_prompt: (t) =>
      unit(
        [field(
          <ToggleField
            label={t.label}
            value={wyr.subscribe_prompt_enabled}
            onChange={(v) => setWyr({ subscribe_prompt_enabled: v })}
            description="Offer the ping role to members who vote or check results without it."
          />,
        )],
        waysOut([t.label, "switch_off", wyr.subscribe_prompt_enabled,
          () => setWyr({ subscribe_prompt_enabled: false })]),
      ),
    wyr_hour: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={wyr.post_hour}
          options={HOUR_OPTIONS}
          onChange={(v) => setWyr({ post_hour: v })}
        />,
      ),
    wyr_minute: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={wyr.post_minute}
          options={MINUTE_OPTIONS}
          onChange={(v) => setWyr({ post_minute: v })}
        />,
      ),
    wyr_timezone: (t) =>
      field(
        <TimezoneField
          label={t.label}
          value={wyr.timezone}
          onChange={(v) => setWyr({ timezone: v })}
        />,
      ),
    wyr_category: (t) =>
      field(
        <OptionSelect<string>
          label={t.label}
          value={wyr.default_category}
          options={WYR_CATEGORY_OPTIONS}
          onChange={(v) => setWyr({ default_category: v })}
          description="NSFW questions are only posted in age-restricted channels. If the WYR channel is not age-restricted, SFW questions are posted instead."
        />,
      ),
    wyr_thread: () =>
      block(
        <p className="muted" style={{ margin: 0 }}>
          Each question type gets its own thread wording, because a Would You Rather
          template lists its options and would leave empty numbering behind on a
          question that has different options or none.
        </p>,
      ),
    wyr_thread_format: (t) => [
      full(
        <TextField
          label={partLabel(t, 0)}
          value={wyr.thread_name_format}
          maxLength={100}
          onChange={(v) => setWyr({ thread_name_format: v })}
          description="Placeholders: {date} {question_num} {category} {option_1} {option_2} {option_3} {question}"
        />,
      ),
      full(
        <TextareaField
          label={partLabel(t, 1)}
          value={wyr.thread_starter_message}
          maxLength={500}
          onChange={(v) => setWyr({ thread_starter_message: v })}
        />,
      ),
    ],
    wyr_thread_format_poll: (t) => [
      full(
        <TextField
          label={partLabel(t, 0)}
          value={wyr.thread_name_format_poll}
          maxLength={100}
          onChange={(v) => setWyr({ thread_name_format_poll: v })}
          description="Placeholders: {date} {question_num} {category} {option_1} to {option_5} {question}"
        />,
      ),
      full(
        <TextareaField
          label={partLabel(t, 1)}
          value={wyr.thread_starter_message_poll}
          maxLength={500}
          onChange={(v) => setWyr({ thread_starter_message_poll: v })}
        />,
      ),
    ],
    wyr_thread_format_open: (t) => [
      full(
        <TextField
          label={partLabel(t, 0)}
          value={wyr.thread_name_format_open}
          maxLength={100}
          onChange={(v) => setWyr({ thread_name_format_open: v })}
          description="Placeholders: {date} {question_num} {category} {question} - an open-ended question has no options."
        />,
      ),
      full(
        <TextareaField
          label={partLabel(t, 1)}
          value={wyr.thread_starter_message_open}
          maxLength={500}
          onChange={(v) => setWyr({ thread_starter_message_open: v })}
        />,
      ),
    ],
    wyr_thread_archive: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={wyr.thread_auto_archive}
          options={ARCHIVE_OPTIONS}
          onChange={(v) => setWyr({ thread_auto_archive: v })}
        />,
      ),
    wyr_cleanup: (t) =>
      field(
        <OptionSelect<number>
          label={t.label}
          value={wyr.mapping_cleanup_days}
          options={WYR_CLEANUP_OPTIONS}
          onChange={(v) => setWyr({ mapping_cleanup_days: v })}
          description="Days before old message-question mappings are pruned."
        />,
      ),

    // -- Embed Settings (round G3a, 2026-12-23) --------------------------------------------
    // No lock, as on the panel: every section shows and saves while Embed creation is off
    // (the switch covers /embed create only). Color Sets are here too since round G3b,
    // with a draft and a Save of their own (below).
    "embed.enabled": () => [
      field(
        <SettingSwitch
          ready={ready}
          path="embed.enabled"
          label={ENABLED}
          value={embed.enabled}
          onChange={(v) => setEmbed({ enabled: v })}
          description="Covers /embed create only: /embed edit, /embed colors, /embed features and Clone Embed keep working while it is off, and no setting is deleted."
        />,
      ),
    ],
    "embed.role_tier": () =>
      block(
        <p className="muted" style={{ margin: 0 }}>
          {TIER_ROLES_NOTE} A member's tiers are all the tiers their roles are in. Only
          admins and members holding a role from a tier can use the embed commands.
        </p>,
      ),
    tier_1: tierEntry,
    tier_2: tierEntry,
    tier_3: tierEntry,
    tier_4: tierEntry,
    tier_5: tierEntry,
    default_limit: (t) =>
      field(
        <TextField
          label={t.label}
          value={limits.default_limit === undefined ? "" : String(limits.default_limit)}
          maxLength={LIMIT_DIGITS}
          placeholder="e.g., 500  (1-4000)"
          onChange={(v) => setEmbed({ description_limits: { ...limits, default_limit: typedLimit(v) } })}
          description="Used only when no tier limit applies to the member."
        />,
      ),
    // -- Color Sets (round G3b, 2026-12-23, owner ruling: a draft and a Save of their own)
    // Drawn in the panel's order: the default color, Free colors, then the sets, Create a
    // set and Save Color Sets as the trailing pieces of the Free colors renderer (the group
    // has no intro). While no default color is stored, the panel's setup text and the
    // default color box are all there is, with the Save. These values are never part of
    // the Embed Settings save (`COLOR_SET_PATHS`, left out by `entrySaves`).
    "embed.default_color": (t) => {
      const cs = ctx.colorSets;
      if (!cs.state || !cs.draft) return cs.unreadable ? block(<ColorSetsUnavailable />) : null;
      return [
        ...(cs.state.default_color === null ? [block(<ColorSetupNotice state={cs.state} />)] : []),
        field(<ColorDefaultField c={cs} label={t.label} />),
      ];
    },
    "embed.free_color_access": (t) => {
      const cs = ctx.colorSets;
      if (!cs.state || !cs.draft) return null;
      return [
        ...(cs.state.default_color === null ? [] : [field(<ColorFreeField c={cs} label={t.label} />)]),
        block(<ColorSetsEditor c={cs} tiers={ctx.embedTiers} roles={roles} />),
      ];
    },
    basic_embed: featureEntry,
    title_link: featureEntry,
    author_line: featureEntry,
    image_field: featureEntry,
    footer_field: featureEntry,
    embed_fields: featureEntry,
    timestamp: featureEntry,
    component_message: featureEntry,
    component_containers: featureEntry,
    component_dividers: featureEntry,
    component_images: featureEntry,

    // -- Delete Server Data (Danger Zone) --------------------------------------------------
    // A pointer to the panel (owner ruling 2026-12-23): the delete also clears what the
    // bot holds in memory, which only the bot can do, so nothing here deletes anything.
    delete_server_data: (t) => [
      block(
        <p style={{ margin: 0 }}>
          This deletes everything TheCodex stores for this server: every setting, Would
          You Rather questions, votes and leaderboards, suggestions and their votes, the
          guide, the info board, color sets, booster and drop records, saved embed drafts,
          and the server's stored member, channel and usage records.
        </p>,
      ),
      block(
        <p className="muted" style={{ margin: 0 }}>
          Every setting goes back to its default, so features switch off until they are set
          up again, and Panel Access Roles are cleared. Kept: the change history, each
          member's own privacy choices, and messages already posted in Discord. It cannot
          be undone.
        </p>,
      ),
      block(
        <p style={{ margin: 0 }}>
          It is run from the admin panel in Discord, not from this dashboard: use{" "}
          <code>/admin panel</code> and pick <strong>{t.label}</strong>. It needs Manage
          Server, and asks you to confirm and then type this server's ID.
        </p>,
      ),
    ],
  };
}
