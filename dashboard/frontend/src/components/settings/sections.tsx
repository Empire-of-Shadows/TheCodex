import { Link } from "react-router-dom";
import { useAdminHref } from "../AdminNav";
import type {
  AnnouncementSection,
  BoostSection,
  Channel,
  DropsSection,
  GuideSection,
  NewMembersSection,
  Role,
  RolesSection,
  ServerSection,
  SuggestionsSection,
  TagTrackerSection,
  WyrSection,
} from "../../api/types";
import {
  ChannelField,
  Fieldset,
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
import { LockedSettings, ReadySwitch } from "../../_engine/components/permissions/SwitchReadiness";
import type { LockedReduction } from "../../_engine/components/permissions/SwitchReadiness";
import type { ChannelNames } from "../../_engine/components/permissions/PermissionProblem";
import type { SwitchReadinessResponse } from "../../_engine/api/permissions";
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

/*
 * The settings form, one component per rail section.
 *
 * Each component ships with a SEARCH_* array holding the labels and help text
 * of the fields it renders. That is what the rail search box matches against.
 * Keep the array next to the component and update both in the same edit - the
 * arrays are only used for search, so a stale one costs findability, not data.
 *
 * Round E1 (2026-12-22, owner rulings): every switch the permission manifest knows is a
 * `SettingSwitch`, greyed out BEFORE anyone presses it when the bot could not honour it
 * (the engine's `ReadySwitch`, with the missing permissions and Grant permissions beside
 * it; a switch that is on never is), and a feature's settings sit in the engine's
 * `LockedSettings`, unchangeable while the feature is off (the save refuses the same
 * change, the manifest's `SettingsLock`). `notes` are what a switched-on feature still
 * waits for (`sectionNotes`), never holding Save off.
 *
 * Round E3 (2026-12-22, "no dead ends"): a lock never refuses a reduction, so each locked
 * section offers a way out for what is on or set inside it (`waysOut`: switch a sub-switch
 * off, clear a channel or role), and a switch that is on in the SAVED settings (`stored`)
 * is never greyed out, so one unticked by mistake can be ticked back.
 *
 * Round F2 (2026-12-23, owner rulings "until settings are enabled, hide their settings" and
 * "a saved setting should never prevent enabling of a feature"): every locked section
 * passes `hides`, so while its feature is off it draws nothing and the section shows only
 * the feature's switch; a fieldset holding nothing but a locked section sits inside it, so
 * its title goes too. Switching the feature on draws everything as before. Nothing saved
 * can keep a switch from going on, so the way-out buttons (`waysOut`) are never drawn
 * while hidden; what a saved setting lacks comes back with the save as its warnings.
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

// ---------------------------------------------------------------------------
// Would You Rather
// ---------------------------------------------------------------------------

export const SEARCH_WYR = [
  "WYR Channel",
  "Ping Role",
  "Pinged on each post, and self-assignable by members. Leave blank for no ping.",
  "Enabled",
  "Notification Offer",
  "Offer the ping role to members who vote or check results without it.",
  "Where questions come from",
  "Shared questions are the pool every server draws from. Questions you add yourself stay private to this server.",
  "Question types this server posts",
  "A question of a type you have not ticked stays in the bank and is never posted. At least one type has to stay ticked.",
  "Let members suggest questions",
  "Suggestions go to a review channel first. Nothing reaches the daily post until someone approves it.",
  "Suggestion review channel",
  "Where member suggestions land to be approved or rejected.",
  "Who reviews suggestions",
  "Members with this role can approve or reject suggestions.",
  "Suggestions a member can have waiting",
  "Once a member has this many suggestions awaiting review, they wait for one to be handled before sending another.",
  "Post Hour",
  "Post Minute",
  "Timezone",
  "Default Category",
  "NSFW questions are only posted in age-restricted channels. If the WYR channel is not age-restricted, SFW questions are posted instead.",
  "Thread Name Format",
  "Starter Message",
  "Thread Name Format (question with answers)",
  "Starter Message (question with answers)",
  "Thread Name Format (open-ended)",
  "Starter Message (open-ended)",
  "Auto-Archive",
  "Mapping Cleanup",
  "Days before old message-question mappings are pruned.",
];

export function WyrSectionForm({
  value,
  channels,
  roles,
  onChange,
  notes,
  ready,
}: {
  value: WyrSection;
  channels: Channel[];
  roles: Role[];
  onChange: (v: WyrSection) => void;
  notes?: FieldErrors;
  ready?: SwitchReadinessProps;
}) {
  const wyrLocked = !value.enabled;
  const suggestionsLocked = !value.submissions_enabled;
  return (
    <>
      <Fieldset title="Posting">
        <FRow>
          <SettingSwitch
            ready={ready}
            path="wyr.enabled"
            label="Enabled"
            value={value.enabled}
            onChange={(v) => onChange({ ...value, enabled: v })}
          />
        </FRow>
        <PendingNote text={notes?.channel_id} />
        <LockedSettings
          locked={wyrLocked}
          label="Would You Rather"
          hides
          reductions={waysOut(
            ["Notification Offer", "switch_off", value.subscribe_prompt_enabled,
              () => onChange({ ...value, subscribe_prompt_enabled: false })],
            ["WYR Channel", "clear", value.channel_id, () => onChange({ ...value, channel_id: null })],
            ["Ping Role", "clear", value.ping_role_id, () => onChange({ ...value, ping_role_id: null })],
          )}
        >
          <FRow>
            <ToggleField
              label="Notification Offer"
              value={value.subscribe_prompt_enabled}
              onChange={(v) => onChange({ ...value, subscribe_prompt_enabled: v })}
              description="Offer the ping role to members who vote or check results without it."
            />
          </FRow>
          <FRow>
            <ChannelField
              label="WYR Channel"
              value={value.channel_id}
              channels={channels}
              channelTypes={POSTING_CHANNEL_TYPES}
              onChange={(v) => onChange({ ...value, channel_id: v })}
            />
            <RoleField
              label="Ping Role"
              value={value.ping_role_id}
              roles={roles}
              onChange={(v) => onChange({ ...value, ping_role_id: v })}
              description="Pinged on each post, and self-assignable by members. Leave blank for no ping."
            />
          </FRow>
        </LockedSettings>
      </Fieldset>

      <LockedSettings locked={wyrLocked} label="Would You Rather" hides>
      <Fieldset title="Schedule">
        <FRow>
          <OptionSelect<number>
            label="Post Hour"
            value={value.post_hour}
            options={HOUR_OPTIONS}
            onChange={(v) => onChange({ ...value, post_hour: v })}
          />
          <OptionSelect<number>
            label="Post Minute"
            value={value.post_minute}
            options={MINUTE_OPTIONS}
            onChange={(v) => onChange({ ...value, post_minute: v })}
          />
        </FRow>
        <FRow>
          <TimezoneField
            label="Timezone"
            value={value.timezone}
            onChange={(v) => onChange({ ...value, timezone: v })}
          />
          <OptionSelect<string>
            label="Default Category"
            value={value.default_category}
            options={WYR_CATEGORY_OPTIONS}
            onChange={(v) => onChange({ ...value, default_category: v })}
            description="NSFW questions are only posted in age-restricted channels. If the WYR channel is not age-restricted, SFW questions are posted instead."
          />
        </FRow>
      </Fieldset>
      </LockedSettings>

      <LockedSettings locked={wyrLocked} label="Would You Rather" hides>
      <Fieldset title="Questions">
        <FRow>
          <OptionSelect<string>
            label="Where questions come from"
            value={value.question_source}
            options={WYR_SOURCE_OPTIONS}
            onChange={(v) => onChange({ ...value, question_source: v })}
            description="Shared questions are the pool every server draws from. Questions you add yourself stay private to this server."
          />
          <MultiOptionField<string>
            label="Question types this server posts"
            value={value.question_formats ?? []}
            options={WYR_FORMAT_OPTIONS}
            onChange={(v) => onChange({ ...value, question_formats: v })}
            requireOne
            description="A question of a type you have not ticked stays in the bank and is never posted. At least one type has to stay ticked."
          />
        </FRow>
      </Fieldset>
      </LockedSettings>

      <Fieldset title="Member suggestions">
        <FRow>
          <SettingSwitch
            ready={ready}
            path="wyr.submissions_enabled"
            label="Let members suggest questions"
            value={value.submissions_enabled}
            onChange={(v) => onChange({ ...value, submissions_enabled: v })}
            description="Suggestions go to a review channel first. Nothing reaches the daily post until someone approves it."
          />
        </FRow>
        <PendingNote text={notes?.submission_review_channel_id} />
        <LockedSettings
          locked={suggestionsLocked}
          label="Member Suggestions"
          hides
          reductions={waysOut(
            ["Suggestion review channel", "clear", value.submission_review_channel_id,
              () => onChange({ ...value, submission_review_channel_id: null })],
            ["Who reviews suggestions", "clear", value.submission_moderator_role_id,
              () => onChange({ ...value, submission_moderator_role_id: null })],
          )}
        >
        <FRow>
          <OptionSelect<number>
            label="Suggestions a member can have waiting"
            value={value.submission_max_pending}
            options={WYR_MAX_PENDING_OPTIONS}
            onChange={(v) => onChange({ ...value, submission_max_pending: v })}
            description="Once a member has this many suggestions awaiting review, they wait for one to be handled before sending another."
          />
        </FRow>
        <FRow>
          <ChannelField
            label="Suggestion review channel"
            value={value.submission_review_channel_id}
            channels={channels}
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => onChange({ ...value, submission_review_channel_id: v })}
            description="Where member suggestions land to be approved or rejected."
          />
          <RoleField
            label="Who reviews suggestions"
            value={value.submission_moderator_role_id}
            roles={roles}
            onChange={(v) => onChange({ ...value, submission_moderator_role_id: v })}
            description="Members with this role can approve or reject suggestions."
          />
        </FRow>
        </LockedSettings>
      </Fieldset>

      <LockedSettings locked={wyrLocked} label="Would You Rather" hides>
      <Fieldset title="Discussion threads">
        <p className="muted" style={{ margin: 0 }}>
          Each question type gets its own thread wording, because a Would You Rather
          template lists its options and would leave empty numbering behind on a
          question that has different options or none.
        </p>
        <FRow full>
          <TextField
            label="Thread Name Format"
            value={value.thread_name_format}
            maxLength={100}
            onChange={(v) => onChange({ ...value, thread_name_format: v })}
            description="Placeholders: {date} {question_num} {category} {option_1} {option_2} {option_3} {question}"
          />
        </FRow>
        <FRow full>
          <TextareaField
            label="Starter Message"
            value={value.thread_starter_message}
            maxLength={500}
            onChange={(v) => onChange({ ...value, thread_starter_message: v })}
          />
        </FRow>
        <FRow full>
          <TextField
            label="Thread Name Format (question with answers)"
            value={value.thread_name_format_poll}
            maxLength={100}
            onChange={(v) => onChange({ ...value, thread_name_format_poll: v })}
            description="Placeholders: {date} {question_num} {category} {option_1} to {option_5} {question}"
          />
        </FRow>
        <FRow full>
          <TextareaField
            label="Starter Message (question with answers)"
            value={value.thread_starter_message_poll}
            maxLength={500}
            onChange={(v) => onChange({ ...value, thread_starter_message_poll: v })}
          />
        </FRow>
        <FRow full>
          <TextField
            label="Thread Name Format (open-ended)"
            value={value.thread_name_format_open}
            maxLength={100}
            onChange={(v) => onChange({ ...value, thread_name_format_open: v })}
            description="Placeholders: {date} {question_num} {category} {question} - an open-ended question has no options."
          />
        </FRow>
        <FRow full>
          <TextareaField
            label="Starter Message (open-ended)"
            value={value.thread_starter_message_open}
            maxLength={500}
            onChange={(v) => onChange({ ...value, thread_starter_message_open: v })}
          />
        </FRow>
        <FRow>
          <OptionSelect<number>
            label="Auto-Archive"
            value={value.thread_auto_archive}
            options={ARCHIVE_OPTIONS}
            onChange={(v) => onChange({ ...value, thread_auto_archive: v })}
          />
          <OptionSelect<number>
            label="Mapping Cleanup"
            value={value.mapping_cleanup_days}
            options={WYR_CLEANUP_OPTIONS}
            onChange={(v) => onChange({ ...value, mapping_cleanup_days: v })}
            description="Days before old message-question mappings are pruned."
          />
        </FRow>
      </Fieldset>
      </LockedSettings>
    </>
  );
}

// ---------------------------------------------------------------------------
// New members
// ---------------------------------------------------------------------------

export const SEARCH_NEW_MEMBERS = [
  "Greeting Channel",
  "Whitelist Role",
  "Account Age Requirement",
  "New Members Processing",
  "Master toggle for new-member processing.",
  "Auto-Kick New Accounts",
  "Kicks accounts younger than the Account Age Requirement.",
  "Greeting Channel",
  "Setting a channel turns greetings on. Clear it to stop them.",
  "Whitelist Role",
  "Setting a role turns the whitelist on: whitelisted accounts get past Auto-Kick and get this role until they meet the age requirement. Clear it to stop the whitelist.",
  "Whitelist Role Name",
  "Only used when no Whitelist Role is picked above: the bot gives an existing role with exactly this name. It never creates one.",
];

export function NewMembersSectionForm({
  guildId,
  value,
  channels,
  roles,
  onChange,
  ready,
}: {
  guildId: string;
  value: NewMembersSection;
  channels: Channel[];
  roles: Role[];
  onChange: (v: NewMembersSection) => void;
  ready?: SwitchReadinessProps;
}) {
  const adminHref = useAdminHref();
  // Every setting below New Members Processing is locked while it is off (round E1): a
  // sub-switch locked there shows no permission problem until Processing is on.
  const locked = !value.enabled;
  return (
    <>
      <Fieldset title="Screening">
        <FRow>
          <SettingSwitch
            ready={ready}
            path="new_members.enabled"
            label="New Members Processing"
            value={value.enabled}
            onChange={(v) => onChange({ ...value, enabled: v })}
            description="Master toggle for new-member processing."
          />
        </FRow>
        <LockedSettings
          locked={locked}
          label="New Members Processing"
          hides
          reductions={waysOut(
            ["Auto-Kick New Accounts", "switch_off", value.auto_kick,
              () => onChange({ ...value, auto_kick: false })],
          )}
        >
          <FRow>
            <SettingSwitch
              ready={ready}
              path="new_members.auto_kick"
              label="Auto-Kick New Accounts"
              value={value.auto_kick}
              onChange={(v) => onChange({ ...value, auto_kick: v })}
              description="Kicks accounts younger than the Account Age Requirement."
              disabled={locked}
            />
            <OptionSelect<number>
              label="Account Age Requirement"
              value={value.account_age_requirement_days}
              options={ACCOUNT_AGE_OPTIONS}
              onChange={(v) => onChange({ ...value, account_age_requirement_days: v })}
            />
          </FRow>
        </LockedSettings>
      </Fieldset>

      {/* Round E2 (2026-12-22, owner ruling): Greeting Messages and the Whitelist have no
          switch. Setting the channel or role is what turns each on, clearing it stops it
          (the bot's greeting_is_on / whitelist_is_on, requirements.ts greetingOn /
          whitelistOn). Both stay locked while New Members Processing is off. */}
      <LockedSettings
        locked={locked}
        label="New Members Processing"
        hides
        reductions={waysOut(
          ["Greeting Channel", "clear", value.greeting_channel_id,
            () => onChange({ ...value, greeting_channel_id: null })],
        )}
      >
      <Fieldset title="Greeting">
          <FRow>
            <ChannelField
              label="Greeting Channel"
              value={value.greeting_channel_id}
              channels={channels}
              channelTypes={POSTING_CHANNEL_TYPES}
              onChange={(v) => onChange({ ...value, greeting_channel_id: v })}
              description="Setting a channel turns greetings on. Clear it to stop them."
            />
          </FRow>
        <p className="muted" style={{ margin: 0 }}>
          What the greeting actually says is put together in the{" "}
          <Link to={adminHref(`/settings/guilds/${guildId}/builder?mode=greeting`)}>builder</Link>.
        </p>
      </Fieldset>
      </LockedSettings>

      <LockedSettings
        locked={locked}
        label="New Members Processing"
        hides
        reductions={waysOut(
          ["Whitelist Role", "clear", value.whitelist_role_id,
            () => onChange({ ...value, whitelist_role_id: null })],
          ["Whitelist Role Name", "clear", value.whitelist_role_name,
            () => onChange({ ...value, whitelist_role_name: "" })],
        )}
      >
      <Fieldset title="Starter role">
        <FRow>
          <RoleField
            label="Whitelist Role"
            value={value.whitelist_role_id}
            roles={roles}
            onChange={(v) => onChange({ ...value, whitelist_role_id: v })}
            description="Setting a role turns the whitelist on: whitelisted accounts get past Auto-Kick and get this role until they meet the age requirement. Clear it to stop the whitelist."
          />
        </FRow>
        <FRow>
          <TextField
            label="Whitelist Role Name"
            value={value.whitelist_role_name}
            maxLength={100}
            onChange={(v) => onChange({ ...value, whitelist_role_name: v })}
            description="Only used when no Whitelist Role is picked above: the bot gives an existing role with exactly this name. It never creates one. A name also turns the whitelist on. Clearing the Whitelist Role also clears this name, so a blank name finds no role."
          />
        </FRow>
      </Fieldset>
      </LockedSettings>
    </>
  );
}

// ---------------------------------------------------------------------------
// Suggestions (plus the server-wide admin channel, which is the staff copy)
// ---------------------------------------------------------------------------

export const SEARCH_SUGGESTIONS = [
  "Suggestion Channel",
  "Admin Channel",
  "Channel used for admin notifications and alerts.",
];

export function SuggestionsSectionForm({
  value,
  server,
  channels,
  onChange,
  onServerChange,
}: {
  value: SuggestionsSection;
  server: ServerSection;
  channels: Channel[];
  onChange: (v: SuggestionsSection) => void;
  onServerChange: (v: ServerSection) => void;
}) {
  return (
    <Fieldset title="Where suggestions go">
      <FRow>
        <ChannelField
          label="Suggestion Channel"
          value={value.channel_id}
          channels={channels}
          channelTypes={POSTING_CHANNEL_TYPES}
          onChange={(v) => onChange({ ...value, channel_id: v })}
        />
        <ChannelField
          label="Admin Channel"
          value={server.admin_channel_id}
          channels={channels}
          channelTypes={POSTING_CHANNEL_TYPES}
          onChange={(v) => onServerChange({ ...server, admin_channel_id: v })}
          description="Channel used for admin notifications and alerts."
        />
      </FRow>
    </Fieldset>
  );
}

// ---------------------------------------------------------------------------
// Updates and drops
// ---------------------------------------------------------------------------

export const SEARCH_DROPS = [
  "Drops Channel",
  "Manager Role",
  "Role allowed to manage drops via /drop.",
  "Enabled",
  "Updates",
  "Free",
  "Prime",
  "Post Hour",
  "Post Minute",
  "Timezone",
  "Tracker Channels",
];

export function DropsSectionForm({
  value,
  channels,
  roles,
  onChange,
  notes,
  ready,
}: {
  value: DropsSection;
  channels: Channel[];
  roles: Role[];
  onChange: (v: DropsSection) => void;
  notes?: FieldErrors;
  ready?: SwitchReadinessProps;
}) {
  const tracker = value.tracker_channels ?? {};
  const locked = !value.enabled;
  return (
    <>
      <Fieldset title="Posting">
        <FRow>
          <SettingSwitch
            ready={ready}
            path="drops.enabled"
            label="Enabled"
            value={value.enabled}
            onChange={(v) => onChange({ ...value, enabled: v })}
          />
        </FRow>
        <PendingNote text={notes?.channel_id} />
        <LockedSettings
          locked={locked}
          label="Updates & Drops"
          hides
          reductions={waysOut(
            ["Drops Channel", "clear", value.channel_id, () => onChange({ ...value, channel_id: null })],
            ["Manager Role", "clear", value.manager_role_id,
              () => onChange({ ...value, manager_role_id: null })],
          )}
        >
          <FRow>
            <ChannelField
              label="Drops Channel"
              value={value.channel_id}
              channels={channels}
              channelTypes={POSTING_CHANNEL_TYPES}
              onChange={(v) => onChange({ ...value, channel_id: v })}
            />
            <RoleField
              label="Manager Role"
              value={value.manager_role_id}
              roles={roles}
              onChange={(v) => onChange({ ...value, manager_role_id: v })}
              description="Role allowed to manage drops via /drop."
            />
          </FRow>
        </LockedSettings>
      </Fieldset>

      <LockedSettings
        locked={locked}
        label="Updates & Drops"
        hides
        reductions={waysOut(
          ...DROPS_TRACKER_BUCKETS.map((bucket): [string, "clear", unknown, () => void] => [
            bucket, "clear", tracker[bucket] ?? null,
            () => onChange({ ...value, tracker_channels: { ...tracker, [bucket]: null } }),
          ]),
        )}
      >
      <Fieldset title="Tracker Channels">
        <p className="muted" style={{ margin: 0 }}>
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
                onChange({
                  ...value,
                  tracker_channels: { ...tracker, [bucket]: v },
                })
              }
            />
          ))}
        </FRow>
      </Fieldset>
      </LockedSettings>

      <LockedSettings locked={locked} label="Updates & Drops" hides>
      <Fieldset title="Schedule">
        <FRow>
          <OptionSelect<number>
            label="Post Hour"
            value={value.post_hour}
            options={HOUR_OPTIONS}
            onChange={(v) => onChange({ ...value, post_hour: v })}
          />
          <OptionSelect<number>
            label="Post Minute"
            value={value.post_minute}
            options={MINUTE_OPTIONS}
            onChange={(v) => onChange({ ...value, post_minute: v })}
          />
        </FRow>
        <FRow>
          <TimezoneField
            label="Timezone"
            value={value.timezone}
            onChange={(v) => onChange({ ...value, timezone: v })}
          />
        </FRow>
      </Fieldset>
      </LockedSettings>
    </>
  );
}

// ---------------------------------------------------------------------------
// Announcements
// ---------------------------------------------------------------------------

export const SEARCH_ANNOUNCEMENT = [
  "Announcement Channel",
  "Auto-Archive",
  "Auto-Create Threads",
  "Auto-Delete Threads",
  "Delete the discussion thread when the announcement is deleted.",
  "Thread Name Format",
  "Thread Welcome Message",
];

export function AnnouncementSectionForm({
  value,
  channels,
  onChange,
  errors,
  ready,
}: {
  value: AnnouncementSection;
  channels: Channel[];
  onChange: (v: AnnouncementSection) => void;
  errors?: FieldErrors;
  ready?: SwitchReadinessProps;
}) {
  return (
    <>
      <Fieldset title="Threads on announcements">
        <FRow>
          <SettingSwitch
            ready={ready}
            path="announcement.thread_auto_create"
            label="Auto-Create Threads"
            value={value.thread_auto_create}
            onChange={(v) => onChange({ ...value, thread_auto_create: v })}
          />
          <SettingSwitch
            ready={ready}
            path="announcement.auto_delete_threads"
            label="Auto-Delete Threads"
            value={value.auto_delete_threads}
            onChange={(v) => onChange({ ...value, auto_delete_threads: v })}
            description="Delete the discussion thread when the announcement is deleted."
          />
        </FRow>
        <FRow>
          <ChannelField
            label="Announcement Channel"
            value={value.channel_id}
            channels={channels}
            // Text or Announcement channels, the same two the Discord panel offers.
            channelTypes={POSTING_CHANNEL_TYPES}
            onChange={(v) => onChange({ ...value, channel_id: v })}
            error={errors?.channel_id}
          />
          <OptionSelect<number>
            label="Auto-Archive"
            value={value.thread_auto_archive_duration}
            options={ARCHIVE_OPTIONS}
            onChange={(v) => onChange({ ...value, thread_auto_archive_duration: v })}
          />
        </FRow>
      </Fieldset>

      <Fieldset title="Thread wording">
        <FRow full>
          <TextField
            label="Thread Name Format"
            value={value.thread_name_format}
            maxLength={100}
            onChange={(v) => onChange({ ...value, thread_name_format: v })}
            description="Placeholders: {message_content} {author_name} {channel_name}"
          />
        </FRow>
        <FRow full>
          <TextareaField
            label="Thread Welcome Message"
            value={value.thread_welcome_message}
            maxLength={500}
            onChange={(v) => onChange({ ...value, thread_welcome_message: v })}
          />
        </FRow>
      </Fieldset>
    </>
  );
}

// ---------------------------------------------------------------------------
// Guide and board
// ---------------------------------------------------------------------------

export const SEARCH_GUIDE = [
  "Guide Channel",
  "Optional - restrict /guide invocation to this channel.",
  "Enabled",
  "Info board",
];

export function GuideSectionForm({
  guildId,
  value,
  channels,
  onChange,
  ready,
}: {
  guildId: string;
  value: GuideSection;
  channels: Channel[];
  onChange: (v: GuideSection) => void;
  ready?: SwitchReadinessProps;
}) {
  const adminHref = useAdminHref();
  return (
    <Fieldset title="Guide">
      <FRow>
        <SettingSwitch
          ready={ready}
          path="guide.enabled"
          label="Enabled"
          value={value.enabled}
          onChange={(v) => onChange({ ...value, enabled: v })}
        />
      </FRow>
      <LockedSettings
        locked={!value.enabled}
        label="Guide"
        hides
        reductions={waysOut(
          ["Guide Channel", "clear", value.channel_id, () => onChange({ ...value, channel_id: null })],
        )}
      >
        <FRow>
          <ChannelField
            label="Guide Channel"
            value={value.channel_id}
            channels={channels}
            filterType={0}
            onChange={(v) => onChange({ ...value, channel_id: v })}
            description="Optional - restrict /guide invocation to this channel."
          />
        </FRow>
      </LockedSettings>
      <p className="muted" style={{ margin: 0 }}>
        Guide content (pages, components) is managed in the{" "}
        <Link to={adminHref(`/settings/guilds/${guildId}/builder`)}>builder</Link>. The info
        board, the posted message with buttons that open private answers, is built{" "}
        <Link to={adminHref(`/settings/guilds/${guildId}/builder?mode=board`)}>there too</Link>.
      </p>
    </Fieldset>
  );
}

// ---------------------------------------------------------------------------
// Trackers
// ---------------------------------------------------------------------------

export const SEARCH_TRACKERS = [
  "Server Tag",
  "Filled in by TheCodex from members wearing your tag. Members are matched by your server, so another server's tag with the same letters never counts.",
  "Tag Role",
  "Role granted to members wearing the tag.",
  "Enabled",
  "Boost Log Channel",
  "Tag Tracker",
  "Boost Tracker",
];

export function TrackersSectionForm({
  tag,
  boost,
  channels,
  roles,
  onTagChange,
  onBoostChange,
  tagErrors,
  tagNotes,
  boostNotes,
  tagAvailable,
  tagWasOn,
  ready,
}: {
  tag: TagTrackerSection;
  boost: BoostSection;
  channels: Channel[];
  roles: Role[];
  onTagChange: (v: TagTrackerSection) => void;
  onBoostChange: (v: BoostSection) => void;
  tagErrors?: FieldErrors;
  tagNotes?: FieldErrors;
  boostNotes?: FieldErrors;
  /** GUILD_TAGS from Discord; null/undefined when unknown. */
  tagAvailable?: boolean | null;
  /** Whether the saved setting is on. */
  tagWasOn?: boolean;
  ready?: SwitchReadinessProps;
}) {
  return (
    <>
      <Fieldset title="Tag Tracker">
        <p className="muted" style={{ margin: 0 }}>
          Gives a role to every member who is wearing your server tag, and takes
          it back when they stop.
        </p>
        {tagAvailable === false && (
          <p className="eos-field__error" style={{ margin: 0 }}>
            {NO_SERVER_TAGS}
          </p>
        )}
        <FRow>
          <SettingSwitch
            ready={ready}
            path="tag_tracker.enabled"
            label="Enabled"
            value={tag.enabled}
            // Switching ON needs server tags; switching OFF always works, and so
            // does keeping a tracker that was already on.
            disabled={tagAvailable === false && !tagWasOn && !tag.enabled}
            onChange={(v) => onTagChange({ ...tag, enabled: v })}
          />
          <div className="eos-field">
            <label>Server Tag</label>
            <p className="eos-muted" style={{ marginTop: 0, marginBottom: 6 }}>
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
          </div>
        </FRow>
        {tagErrors?.enabled && tagAvailable !== false && (
          <p className="eos-field__error" style={{ margin: 0 }}>{tagErrors.enabled}</p>
        )}
        <PendingNote text={tagNotes?.role_id} />
        <LockedSettings
          locked={!tag.enabled}
          label="Tag Tracker"
          hides
          reductions={waysOut(
            ["Tag Role", "clear", tag.role_id, () => onTagChange({ ...tag, role_id: null })],
          )}
        >
          <FRow>
            <RoleField
              label="Tag Role"
              value={tag.role_id}
              roles={roles}
              onChange={(v) => onTagChange({ ...tag, role_id: v })}
              description="Role granted to members wearing the tag."
            />
          </FRow>
        </LockedSettings>
      </Fieldset>

      <Fieldset title="Boost Tracker">
        <p className="muted" style={{ margin: 0 }}>
          Posts a note in the channel you pick whenever someone boosts the server.
        </p>
        <FRow>
          <SettingSwitch
            ready={ready}
            path="boost.enabled"
            label="Enabled"
            value={boost.enabled}
            onChange={(v) => onBoostChange({ ...boost, enabled: v })}
          />
        </FRow>
        <PendingNote text={boostNotes?.channel_id} />
        <LockedSettings
          locked={!boost.enabled}
          label="Boost Tracker"
          hides
          reductions={waysOut(
            ["Boost Log Channel", "clear", boost.channel_id,
              () => onBoostChange({ ...boost, channel_id: null })],
          )}
        >
          <FRow>
            <ChannelField
              label="Boost Log Channel"
              value={boost.channel_id}
              channels={channels}
              channelTypes={POSTING_CHANNEL_TYPES}
              onChange={(v) => onBoostChange({ ...boost, channel_id: v })}
            />
          </FRow>
        </LockedSettings>
      </Fieldset>
    </>
  );
}

// ---------------------------------------------------------------------------
// Who can manage
// ---------------------------------------------------------------------------

export const SEARCH_PANEL_ACCESS = [
  "Panel Access Roles",
  "Full admin access (acts like Manage Server).",
  "Who can manage",
];

export function PanelAccessSectionForm({
  value,
  roles,
  onChange,
}: {
  value: RolesSection;
  roles: Role[];
  onChange: (v: RolesSection) => void;
}) {
  return (
    <Fieldset title="Panel access roles">
      <FRow full>
        <MultiRoleField
          label="Panel Access Roles"
          description="Full admin access (acts like Manage Server)."
          value={value.admin_role_ids ?? []}
          roles={roles}
          max={PANEL_ACCESS_ROLE_MAX}
          onChange={(v) => onChange({ ...value, admin_role_ids: v })}
        />
      </FRow>
    </Fieldset>
  );
}
