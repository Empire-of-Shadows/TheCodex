import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { PermissionIncidents } from "../_engine/components/permissions/PermissionIncidents";
import { PermissionSaveNotices, usePermissionSave } from "../_engine/components/permissions/PermissionSave";
import { useSwitchReadiness } from "../_engine/hooks/useSwitchReadiness";
import type {
  Channel,
  ContentOverview,
  GuildOverview,
  GuildSettings,
  Role,
  SaveNotice,
  SettingsPatch,
  SettingsResponse,
  SettingsSection,
  User,
} from "../api/types";
import AdminNav, { useAdminHref } from "../components/AdminNav";
import AppHeader from "../components/AppHeader";
import ConfirmDialog from "../components/ConfirmDialog";
import { DashHero } from "../_engine/components/DashHero";
import { useGuilds, useUnsavedGuard } from "../_engine/components/overview/GuildContext";
import { formatError } from "../_engine/api/formatError";
import { PickerStatusProvider } from "../_engine/components/settings/fields";
import {
  EntityCreatorProvider,
  type CreateAbilities,
  type EntityCreator,
} from "../_engine/components/settings/create";
import {
  asSettingsLayout,
  layoutFeatures,
  savedPaths,
  type LayoutFeature,
  type LayoutNode,
  type SettingsLayout,
} from "../_engine/api/layout";
import { LayoutForm } from "../_engine/components/settings/LayoutForm";
import { LayoutRail, type RailBadge } from "../_engine/components/settings/LayoutRail";
import { LayoutText, joinLayoutText } from "../_engine/components/settings/LayoutText";
import { sectionErrors, sectionNotes, sectionProblems } from "../components/settings/requirements";
import ContextColumn from "../components/settings/ContextColumn";
import { DISABLED, ENABLED, NEEDS_SETUP, SET_UP } from "../components/settings/stateWords";
import { SEARCH_WORDS, settingsRenderers } from "../components/settings/sections";
import { embedPatch, takeAnswer } from "../components/settings/pingRules";
import { refusedDraft, refusedShapeOf } from "../components/settings/refusedDraft";
import { SAVE_COLOR_SETS, useColorSets } from "../components/settings/ColorSetsEditor";
import { COLOR_SET_PATHS } from "../components/settings/colorSetsDraft";
import { useServerOverview } from "../components/settings/useServerOverview";

/*
 * Admin settings.
 *
 * The nine-tab strip this replaced sat over one full-bleed card, so a section
 * holding a single dropdown put a 220px select alone in a box as wide as the
 * monitor. The layout is now a rail (grouped navigation plus a search box), a
 * reading-width form column, and a context column showing what the selected
 * feature is actually doing.
 *
 * Round G1b (2026-12-23, owner rulings: the Discord panel and this page list the same
 * settings in the same order with the panel's names, declared once): the rail, each
 * entry's groups and fields, their order and their names come from the settings layout
 * the settings answer carries (storage/settings/layout.py through the dashboard engine's
 * `layout_payload`), drawn by the engine's `LayoutRail` and `LayoutForm`. What stays here
 * is each entry's permission features (`SECTION_FEATURES`), its rail badge and the save.
 * Each entry's description is the layout's too since round J1 (2026-12-24, owner ruling
 * 2026-12-23: the same descriptions on the panel and here), drawn under its name; the
 * rail's search reads every description in the layout (`searchDescriptions`).
 *
 * The save model is unchanged and deliberately uniform: nothing autosaves,
 * every config section an entry edits has its own Save button, and saving one leaves
 * unsaved edits elsewhere alone. A save sends only the values its entry draws (the
 * layout's paths in that section), so it never carries a value another entry owns.
 */

// ---------------------------------------------------------------------------
// Entries
// ---------------------------------------------------------------------------

/** A settings layout feature key (the panel's front-screen key). */
type Slug = string;

/**
 * The permission manifest's features each entry edits (storage/settings/permissions.py):
 * the entry shows their open runtime incidents and the warnings of those switched on.
 */
const SECTION_FEATURES: Record<Slug, readonly string[]> = {
  admin_roles: ["panel_access"],
  holiday_art: [],
  new_members: [
    "new_members_auto_kick",
    "new_members_greeting",
    "new_members_whitelist",
  ],
  guide_settings: ["guide"],
  board_settings: ["board"],
  announcements: ["announcements", "announcement_auto_delete"],
  updates_drops: ["drops"],
  suggestions: ["suggestions"],
  trackers: ["tag_tracker", "boost_tracker"],
  wyr_settings: ["wyr", "wyr_submissions"],
  embed_settings: ["embed"],
  delete_server_data: [],
};

/** What a settings save answers. */
type SaveResult = Awaited<ReturnType<typeof api.saveSettings>>;

/** The entry that draws Color Sets (round G3b). */
const COLOR_SETS_ENTRY: Slug = "embed_settings";

/** One Save button: the values of one config section an entry draws. */
interface EntrySave {
  section: SettingsSection;
  keys: string[];
  /** Named after the entry, or (when it saves several sections) the part it saves. */
  name: string;
  label: string;
}

/** Terms that reach the audit-log link in the rail search. */
const AUDIT_LOG_SEARCH = [
  "Change history",
  "Audit log",
  "History of changes",
  "Who changed a setting and when",
];

/** The node directly under `feature` (or the feature) whose drawing holds `path`. */
function holderLabel(feature: LayoutFeature, path: string): string {
  if (feature.parts.some((p) => p.path === path) || feature.switch?.path === path) return feature.label;
  const holds = (node: LayoutNode): boolean =>
    node.switch?.path === path || node.parts.some((p) => p.path === path) || node.items.some(holds);
  return feature.items.find(holds)?.label ?? feature.label;
}

/**
 * An entry's Save buttons: the layout's paths it draws, grouped by config section in the
 * order they come, each section's keys as far as the settings answer has them (a builder's
 * value, such as the greeting, is not one). Color Sets' two values are never one of them:
 * they have their own draft and Save Color Sets (round G3b, `useColorSets`).
 */
function entrySaves(feature: LayoutFeature, config: GuildSettings): EntrySave[] {
  const bySection = new Map<SettingsSection, { keys: string[]; first: string }>();
  for (const path of savedPaths(feature)) {
    if (COLOR_SET_PATHS.includes(path)) continue;
    const [section, key] = path.split(".") as [SettingsSection, string];
    const stored = (config as unknown as Record<string, Record<string, unknown> | undefined>)[section];
    if (!stored || !key || !(key in stored)) continue;
    const entry = bySection.get(section) ?? { keys: [], first: path };
    if (!entry.keys.includes(key)) entry.keys.push(key);
    bySection.set(section, entry);
  }
  const several = bySection.size > 1;
  return Array.from(bySection, ([section, { keys, first }]) => {
    const name = several ? holderLabel(feature, first) : feature.label;
    return { section, keys, name, label: several ? `Save ${name}` : "Save" };
  });
}

function pick(section: Record<string, unknown> | undefined, keys: string[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const k of keys) if (section && k in section) out[k] = section[k];
  return out;
}

function sectionOf(config: GuildSettings, section: SettingsSection): Record<string, unknown> {
  return (config as unknown as Record<string, Record<string, unknown>>)[section];
}

type Sections = Record<string, Record<string, unknown>>;

// ---------------------------------------------------------------------------
// Rail badges
// ---------------------------------------------------------------------------

/** The panel's own title (`PANEL_TITLE` in admin/settings/panel_branding.py; owner ruling
 *  2026-12-25, pinned equal by test_settings_layout.py). */
const PAGE_TITLE = "Server Configuration";

/** The standing reminder under Embed Settings in the list of settings, the same line as on
 *  the panel's front screen (`EMBED_CHANNELS_FIRST` in storage/settings/layout.py; owner
 *  ruling 2026-12-29, pinned equal by test_embed_channels_settings.py). */
const EMBED_CHANNELS_FIRST = "Set Embed Channels before you give members an embed tier.";

const ON_BADGE: RailBadge = { text: ENABLED, tone: "ok" };
const OFF_BADGE: RailBadge = { text: DISABLED, tone: "" };
const NEEDS_BADGE: RailBadge = { text: NEEDS_SETUP, tone: "warn" };

/** The badge of a feature with no switch of its own. */
function setUpBadge(ready: boolean): RailBadge {
  return ready ? { text: SET_UP, tone: "ok" } : NEEDS_BADGE;
}

/**
 * What the rail badge says about a feature (null: none).
 *
 * "Needs setup" is the load-bearing one: switched on but missing something it
 * cannot run without, which is the state that looks fine and silently does
 * nothing. A feature with no switch of its own reads "Set up" or "Needs setup", by the
 * overview strip's rule (`build_features` in services/overview.py). `content` is the guide
 * and the board as the overview answers them; null while that is not known, and then no badge. `wyr`
 * is the overview's daily question section: a bank with nothing to post needs setup, as on
 * the strip, unless a question went out today; null while not known, and then nothing is
 * claimed about the bank.
 */
function railBadge(
  slug: Slug,
  d: GuildSettings,
  content: ContentOverview | null,
  wyr: GuildOverview["wyr"],
): RailBadge | null {
  switch (slug) {
    case "wyr_settings":
      if (!d.wyr.enabled) return OFF_BADGE;
      if (!d.wyr.channel_id) return NEEDS_BADGE;
      return wyr && !wyr.today && wyr.bank.nothing_to_post
        ? NEEDS_BADGE
        : ON_BADGE;
    case "new_members":
      // No "Needs setup" (round E2, owner ruling 2026-12-22): the greeting and the whitelist
      // have no switch, so an unset channel or role is simply off, never a gap.
      return d.new_members.enabled ? ON_BADGE : OFF_BADGE;
    case "suggestions":
      return setUpBadge(!!d.suggestions.channel_id);
    case "updates_drops":
      if (!d.drops.enabled) return OFF_BADGE;
      return d.drops.channel_id
        ? ON_BADGE
        : NEEDS_BADGE;
    case "announcements":
      // Thread Auto-Create is one of its settings, not its switch.
      return setUpBadge(!!d.announcement.channel_id);
    case "board_settings":
      return content ? setUpBadge(content.board.exists && !!content.board.posted_channel_id) : null;
    case "guide_settings":
      // No switch since publishing (2026-12-30): members get a guide while one is published.
      return content ? setUpBadge(content.guide.exists) : null;
    case "trackers": {
      const tagOn = d.tag_tracker.enabled;
      const boostOn = d.boost.enabled;
      if (!tagOn && !boostOn) return OFF_BADGE;
      // Only the role is needed: the tag text is filled in by the bot (2026-11-20).
      const tagGap = tagOn && !d.tag_tracker.role_id;
      const boostGap = boostOn && !d.boost.channel_id;
      return tagGap || boostGap
        ? NEEDS_BADGE
        : ON_BADGE;
    }
    case "admin_roles":
      return setUpBadge((d.roles.admin_role_ids ?? []).length > 0);
    case "holiday_art":
      // On when never set, as the bot reads it (utils/holiday_art.py).
      return d.server.holiday_art_enabled !== false
        ? ON_BADGE
        : OFF_BADGE;
    case "embed_settings":
      // No "Needs setup": with no tier holding a role, /embed create still works for admins.
      return d.embed.enabled ? ON_BADGE : OFF_BADGE;
    default:
      // Delete Server Data holds no settings of its own.
      return null;
  }
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function AdminSettingsPage() {
  const { guildId = "" } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const adminHref = useAdminHref();
  const { guilds } = useGuilds();
  const guildName = guilds.find((g) => g.id === guildId)?.name;
  const [user, setUser] = useState<User | null>(null);
  const [resp, setResp] = useState<SettingsResponse | null>(null);
  const [draft, setDraft] = useState<GuildSettings | null>(null);
  // What the draft was started from: the settings as opened, moved on by each save's answer
  // only where nothing is being edited (`takeAnswer`).
  const [started, setStarted] = useState<GuildSettings | null>(null);
  // Both as last drawn: a save answers later, and an edit made meanwhile must count.
  const live = useRef({ draft, started });
  live.current = { draft, started };
  const [channels, setChannels] = useState<Channel[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [channelsFailed, setChannelsFailed] = useState(false);
  const [rolesFailed, setRolesFailed] = useState(false);
  // Optional. The context column drops the rows it cannot fill.
  const { overview, rereadWyr } = useServerOverview(guildId);
  // What the bot may create (Create role / Create channel buttons). Null while
  // loading; on failure every Create button is greyed out with the reason.
  const [abilities, setAbilities] = useState<CreateAbilities | null>(null);
  const [abilitiesFailed, setAbilitiesFailed] = useState(false);
  const [savingSection, setSavingSection] = useState<SettingsSection | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [pendingSlug, setPendingSlug] = useState<Slug | null>(null);
  const [message, setMessage] = useState<
    { kind: "success" | "warning" | "danger"; text: string; notices?: SaveNotice[] } | null
  >(null);

  // The settings layout the answer carries (null until it is read, or when it is not one).
  const layout: SettingsLayout | null = useMemo(
    () => (resp ? asSettingsLayout(resp.layout) : null),
    [resp],
  );
  const features = useMemo(() => (layout ? layoutFeatures(layout) : []), [layout]);
  const requested = searchParams.get("s");
  // An unknown or missing `?s=` opens the layout's first entry, Panel Access Roles
  // (round G2, 2026-12-23; it was WYR Settings in round G1b).
  const slug: Slug = features.find((f) => f.key === requested)?.key ?? features[0]?.key ?? "";

  /** Which values of which sections the last refused save carried (`{section: keys}`). */
  const [refusedShape, setRefusedShape] = useState<Record<string, string[]>>({});

  /**
   * The draft keyed like the refused save's patch (`refusedDraft`): the engine sends a
   * refused save again (Grant permissions) only while every section of its patch still
   * holds what was sent, so it must see each section exactly as that patch carries it.
   * Keyed by the refused patch rather than by entry because two entries may save values
   * of one section (round G2: Holiday Artwork and the Suggestions Admin Channel both live
   * in `server`), each sending only its own (`test_settings_layout.py`).
   */
  const saveDraft = useMemo(
    () => (draft ? refusedDraft(draft, refusedShape) : null),
    [draft, refusedShape],
  );

  /**
   * The engine's permission state of this page (2026-12-22): a save refused because the
   * bot lacks a permission, shown under that entry with the exact patch that was refused
   * (its Grant permissions button sends that save again once the grant lands, while the
   * entry is unchanged); what an entry's switched-on features could use but lack (a WYR
   * ping role Discord will not ping), the panel's warnings block, read when the entry
   * opens and replaced by what a save of it answers; and the open runtime incidents.
   */
  const save = usePermissionSave<Slug, SettingsPatch, SaveResult, { section: SettingsSection }>({
    guildId,
    slug,
    features: SECTION_FEATURES,
    draft: saveDraft,
    send: (patch) => api.saveSettings(guildId, patch),
  });
  const { incidents, setIncidents } = save;
  // Whether the bot could honour each switch NOW (round E1, 2026-12-22, the engine's
  // readiness route): a switch it could not is greyed out before anyone presses it, with
  // the missing permissions and Grant permissions beside it. Read again after every save
  // that went through, since a save changes what a switch would need.
  const switchReadiness = useSwitchReadiness(guildId);
  // Color Sets' draft and their own Save (round G3b, 2026-12-23, owner ruling): drawn in
  // Embed Settings, judged by `PUT .../settings/color-sets`, never by the settings save.
  const colorSets = useColorSets(guildId, resp ? resp.color_sets ?? null : undefined);

  useEffect(() => {
    api.me().then(setUser).catch(() => {});
  }, []);

  /** Channel names for the `<#id>` mentions in permission texts. */
  const channelNames = useMemo(
    () => Object.fromEntries(channels.map((c) => [c.id, c.name])) as Record<string, string>,
    [channels],
  );

  useEffect(() => {
    // A refused save of another server is cleared by usePermissionSave.
    setMessage(null);
    setLoadError(null);

    api
      .settings(guildId)
      .then((s) => {
        setResp(s);
        setDraft(s.config);
        setStarted(s.config);
      })
      .catch((e) => {
        if ((e as Error).message === "Unauthorized") return;
        setLoadError(formatError(e, "Failed to load settings."));
      });

    // The channel and role lists are loaded separately from the settings so a
    // permission problem on one of them cannot blank the whole page. When one
    // fails the pickers say so rather than showing an empty dropdown.
    api
      .getChannels(guildId)
      .then((c) => {
        setChannels(c);
        setChannelsFailed(false);
      })
      .catch(() => {
        setChannels([]);
        setChannelsFailed(true);
      });

    api
      .getRoles(guildId)
      .then((r) => {
        setRoles(r);
        setRolesFailed(false);
      })
      .catch(() => {
        setRoles([]);
        setRolesFailed(true);
      });

    setAbilities(null);
    setAbilitiesFailed(false);
    api
      .getCreateAbilities(guildId)
      .then((a) => setAbilities(a))
      .catch(() => setAbilitiesFailed(true));
  }, [guildId]);

  /** Whether one Save button's values differ from what is saved. */
  const saveDirty = (s: EntrySave): boolean =>
    resp !== null &&
    draft !== null &&
    JSON.stringify(pick(sectionOf(draft, s.section), s.keys)) !==
      JSON.stringify(pick(sectionOf(resp.config, s.section), s.keys));

  /** Whether an entry holds unsaved edits: its Save buttons' values, and for Embed
   *  Settings also Color Sets' draft. */
  const entryDirty = (feature: LayoutFeature): boolean =>
    resp !== null &&
    (entrySaves(feature, resp.config).some(saveDirty) ||
      (feature.key === COLOR_SETS_ENTRY && colorSets.dirty));

  // Any entry with unsaved edits, by the same comparison as the Save buttons (here
  // because a hook cannot follow the early returns). A server switch from the picker
  // drops the draft, so it asks first.
  useUnsavedGuard(
    resp !== null &&
      draft !== null &&
      features.some(entryDirty),
  );

  // The loading and failure branches carry the same shell as the loaded page:
  // header, .page, and the tab bar. The tab bar is the only way off this page
  // now that the header's back button is gone, and a settings load that fails
  // is exactly when somebody needs to leave for the change history or the
  // builder - both of which read different endpoints and may well be fine.
  const shownError =
    loadError ?? (resp && !layout ? "The settings could not be shown. Reload the page to try again." : null);
  if (shownError) {
    return (
      <div className="app-layout admin-settings-page">
        <AppHeader user={user} />
        <div className="page">
          <DashHero
            eyebrow={guildName ?? "Server"}
            title={PAGE_TITLE}
            sub="Configure screening, knowledge base, and permissions for this server."
          />
          <AdminNav guildId={guildId} />
          <div className="alert danger" role="alert" style={{ marginTop: 16 }}>
            {shownError}
          </div>
        </div>
      </div>
    );
  }
  if (!resp || !draft || !layout || features.length === 0) {
    return (
      <div className="app-layout admin-settings-page">
        <AppHeader user={user} />
        <div className="page">
          <DashHero
            eyebrow={guildName ?? "Server"}
            title={PAGE_TITLE}
            sub="Configure screening, knowledge base, and permissions for this server."
          />
          <AdminNav guildId={guildId} />
          <p className="muted" style={{ marginTop: 16 }}>
            Loading settings...
          </p>
        </div>
      </div>
    );
  }

  const updateSection = <K extends SettingsSection>(
    key: K,
    value: GuildSettings[K],
  ) => {
    // Functional: a Create that finishes after other edits must not put back
    // the draft from the render it started in.
    setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));
  };

  const active = features.find((f) => f.key === slug) ?? features[0];
  const activeSaves = entrySaves(active, resp.config);
  const activeDirty = activeSaves.some(saveDirty);
  // Color Sets keeps its own draft and Save button further up the Embed Settings
  // entry, so this bar says so instead of "Everything here is saved" while that
  // draft holds changes (owner ruling 2026-12-23).
  const colorSetsUnsaved = active.key === COLOR_SETS_ENTRY && colorSets.dirty;
  const colorSetsHint = `Your color sets have unsaved changes: use ${SAVE_COLOR_SETS} above.`;

  /** Take a successful save of `sent` in `section` (entry `target`) into the page. */
  const applySaved = (
    target: Slug,
    section: SettingsSection,
    sent: Record<string, unknown>,
    result: SaveResult,
  ) => {
    // resp is the canonical server state (full config returned by PUT). draft keeps
    // unsaved edits everywhere else - the values just saved, and those nobody is editing here,
    // are replaced with the server's canonical version.
    setResp((prev) => (prev ? { ...prev, config: result.config } : prev));
    const next = takeAnswer(
      (live.current.draft ?? result.config) as unknown as Sections,
      (live.current.started ?? result.config) as unknown as Sections,
      result.config as unknown as Sections,
      section,
      sent,
    );
    setDraft(next.draft as unknown as GuildSettings);
    setStarted(next.started as unknown as GuildSettings);
    const feature = features.find((f) => f.key === target);
    const name = feature
      ? entrySaves(feature, result.config).find((s) => s.section === section)?.name ?? feature.label
      : section;
    // What the save has to add, as the panel's followups (Embed Settings: Embed creation
    // switched on by a first tier save; a tier chosen that holds no role is refused).
    setMessage({ kind: "success", text: `Saved ${name}.`, notices: result.notices });
    // A save can go through and still have something to say (a ping role Discord will
    // not ping yet): shown under the entry with the confirmation, never instead of
    // it; and it can close runtime incidents. The engine's afterSave takes both (only
    // for the entry the save was made in, while it is still the one shown, B10; the
    // incidents read again, B8).
    save.afterSave(target, result);
    switchReadiness.reload().catch(() => undefined);
    // The daily question's settings decide whether there is anything to post, so its
    // overview is read again; until it is, nothing is claimed about the bank.
    if (section === "wyr") rereadWyr(guildId);
  };

  const saveSection = async (s: EntrySave) => {
    setSavingSection(s.section);
    setMessage(null);
    save.clearProblem();
    const target = slug;
    // Only the values this entry draws (round G1b): a path-scoped patch.
    const sent = pick(sectionOf(draft, s.section), s.keys);
    const patch: SettingsPatch = { [s.section]: sent } as SettingsPatch;
    if (patch.embed) patch.embed = embedPatch(patch.embed, sectionOf(started ?? resp.config, "embed"));
    try {
      const result = await api.saveSettings(guildId, patch);
      applySaved(target, s.section, sent, result);
    } catch (e) {
      // A refusal over the bot's permissions is the engine's detail: shown with its
      // texts and the Grant permissions button instead of one line of error text.
      if (save.refuse(e, { slug: target, section: s.section, patch })) {
        setRefusedShape(refusedShapeOf(patch));
      } else {
        setMessage({ kind: "danger", text: formatError(e, "Save failed.") });
      }
    } finally {
      setSavingSection(null);
    }
  };

  // A switched-on feature missing what it needs: red on the field, Save held off.
  // What the rules need beyond the draft: can this server have a tag at all,
  // and was the Tag Tracker already on when the page loaded.
  const ruleCtx = {
    tagTrackerAvailable: resp.tag_tracker_available ?? null,
    tagTrackerWasOn: resp.config.tag_tracker.enabled,
  };
  const activeProblems = activeSaves.flatMap((s) => sectionProblems(s.section, draft, ruleCtx));
  const ready = {
    readiness: switchReadiness.readiness,
    guildId,
    reload: switchReadiness.reload,
    onReadiness: switchReadiness.set,
    channelNames,
    // A switch on as SAVED is never greyed out (round E3): one unticked by mistake in
    // the draft can be ticked back.
    stored: (path: string): boolean | undefined => {
      const [section, key] = path.split(".");
      const saved = (resp.config as unknown as Record<string, Record<string, unknown> | undefined>)[section];
      const value = saved?.[key];
      return typeof value === "boolean" ? value : undefined;
    },
  };

  /** A master switch's value in the draft (what the locks read). */
  const switchOn = (path: string): boolean => {
    const [section, key] = path.split(".");
    const value = (draft as unknown as Record<string, Record<string, unknown> | undefined>)[section]?.[key];
    return value === true;
  };

  // Creating a role or channel adds it to the picker lists straight away (the
  // field then selects it); the abilities are re-read because counts and
  // categories may have changed. Nothing is saved until the entry is.
  const refreshAbilities = () => {
    api
      .getCreateAbilities(guildId)
      .then((a) => {
        setAbilities(a);
        setAbilitiesFailed(false);
      })
      .catch(() => {});
  };
  const creator: EntityCreator = {
    botName: "TheCodex",
    abilities,
    abilitiesFailed,
    createRole: async (name) => {
      const role = await api.createRole(guildId, name);
      setRoles((prev) => (prev.some((r) => r.id === role.id) ? prev : [...prev, role]));
      refreshAbilities();
      return role;
    },
    createChannel: async (name, kind, parentId) => {
      const channel = await api.createChannel(guildId, name, kind, parentId);
      setChannels((prev) =>
        prev.some((c) => c.id === channel.id) ? prev : [...prev, channel],
      );
      refreshAbilities();
      return channel;
    },
  };

  // Embed Settings' tiers and their names, from the layout's Role Tier Mapping entries.
  const embedTiers: [string, string][] = (
    features.find((f) => f.key === "embed_settings")?.items.find((i) => i.key === "role_tiers")?.items ?? []
  ).map((i): [string, string] => [i.key, i.label]);

  const renderers = settingsRenderers({
    guildId,
    draft,
    update: updateSection,
    channels,
    roles,
    ready,
    notes: (section) => sectionNotes(section, draft),
    errors: (section) => sectionErrors(section, draft, ruleCtx),
    tagAvailable: resp.tag_tracker_available ?? null,
    tagWasOn: resp.config.tag_tracker.enabled,
    adminHref,
    embedTiers,
    embedChannelChoices: resp.embed_channel_choices,
    pingRoleChoices: resp.ping_role_choices,
    colorSets,
  });

  const goTo = (next: Slug) => {
    setSearchParams(
      (prev) => {
        const params = new URLSearchParams(prev);
        params.set("s", next);
        return params;
      },
      { replace: true },
    );
  };

  const requestSlug = (next: Slug) => {
    if (next === slug) return;
    // Color Sets' draft counts too: their own Save, the same warning (round G3b).
    if (entryDirty(active)) {
      setPendingSlug(next);
      return;
    }
    goTo(next);
  };

  const q = query.trim().toLowerCase();
  const auditMatches = !q || AUDIT_LOG_SEARCH.some((s) => s.toLowerCase().includes(q));

  return (
    <div className="app-layout admin-settings-page">
      {/* No back button in the header: AdminNav underneath already leads back
          to the server list, and two competing "go back" controls a few pixels
          apart landed in different places. */}
      <AppHeader user={user} />

      <div className="page">
        <DashHero
          eyebrow={guildName ?? "Server"}
          title={PAGE_TITLE}
          sub="Configure screening, knowledge base, and permissions for this server."
        />
        <AdminNav guildId={guildId} />

        {message && (
          <div className={`alert ${message.kind}`} style={{ marginTop: 16 }}>
            {message.text}
          </div>
        )}
        {message?.notices?.map((notice, i) => (
          <div key={i} className={`alert ${notice.tone}`} role="status" style={{ marginTop: 8 }}>
            {notice.text}
          </div>
        ))}

        <div className="set-layout">
          <div>
            <div className="set-search">
              <span className="set-search__i" aria-hidden="true">
                &#8981;
              </span>
              <input
                type="search"
                value={query}
                placeholder="Search settings"
                aria-label="Search settings"
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>

            <LayoutRail
              layout={layout}
              active={slug}
              onSelect={requestSlug}
              query={query}
              searchText={SEARCH_WORDS}
              searchDescriptions
              badge={(key) => {
                const feature = features.find((f) => f.key === key);
                const dirty = feature ? entryDirty(feature) : false;
                return dirty ? { text: "Unsaved", tone: "warn" } : railBadge(key, draft, overview?.content ?? null, overview?.wyr ?? null);
              }}
              after={{
                main: auditMatches ? (
                  <Link
                    className="set-rail__item"
                    to={adminHref(`/settings/guilds/${guildId}/audit-log`)}
                  >
                    <span>Change history</span>
                  </Link>
                ) : null,
                // Embed Settings is the last entry of its group.
                feature: q ? null : (
                  <p className="muted" role="note" style={{ margin: "4px 12px", fontSize: 13 }}>
                    {EMBED_CHANNELS_FIRST}
                  </p>
                ),
              }}
            />
          </div>

          <PickerStatusProvider value={{ channelsFailed, rolesFailed }}>
           <EntityCreatorProvider value={creator}>
            <div className="set-main">
              <div className="set-head">
                <h1>{active.label}</h1>
                <p>
                  <LayoutText text={joinLayoutText(active.description, active.extra)} />
                </p>
              </div>

              {/* What the bot was refused while running, for this entry's features. */}
              <PermissionIncidents
                guildId={guildId}
                incidents={incidents}
                onIncidents={setIncidents}
                features={SECTION_FEATURES[slug] ?? []}
                channelNames={channelNames}
                className="codex-permission-incidents"
              />

              <LayoutForm
                feature={active}
                locks={layout.locks}
                renderers={renderers}
                switchOn={switchOn}
                hides
              />

              {/* A refused save of this entry and its warnings, each with Grant
                  permissions (the engine's notices, 2026-12-22). */}
              <PermissionSaveNotices
                save={save}
                onSaved={(refused, result) =>
                  applySaved(
                    refused.slug,
                    refused.section,
                    (refused.patch as Record<string, Record<string, unknown> | undefined>)[refused.section] ?? {},
                    result,
                  )
                }
                channelNames={channelNames}
              />

              {activeSaves.length > 0 && (
              <div className="savebar">
                {activeSaves.map((s) => {
                  const dirty = saveDirty(s);
                  const saving = savingSection === s.section;
                  const blocked = sectionProblems(s.section, draft, ruleCtx).length > 0;
                  return (
                    <button
                      key={s.section}
                      type="button"
                      className="btn btn-primary"
                      disabled={!dirty || saving || blocked}
                      title={blocked ? "Fix the fields marked in red first." : undefined}
                      onClick={() => saveSection(s)}
                    >
                      {saving ? "Saving..." : s.label}
                    </button>
                  );
                })}
                {activeProblems.length > 0 ? (
                  <span className="savebar__problems" role="status">
                    Cannot save yet: {activeProblems.join(" ")}
                  </span>
                ) : (
                <span className="muted" style={{ fontSize: 13 }}>
                  {colorSetsUnsaved
                    ? activeDirty
                      ? `Unsaved changes. ${colorSetsHint}`
                      : colorSetsHint
                    : activeDirty
                      ? "Unsaved changes"
                      : "Everything here is saved"}
                </span>
                )}
              </div>
              )}
            </div>
           </EntityCreatorProvider>
          </PickerStatusProvider>

          <aside className="set-ctx" aria-label="Current state">
            <ContextColumn
              slug={slug}
              layout={layout}
              feature={active}
              draft={draft}
              channels={channels}
              roles={roles}
              overview={overview}
            />
          </aside>
        </div>
      </div>

      <ConfirmDialog
        open={pendingSlug !== null}
        title="You have unsaved changes"
        message={`"${active.label}" has changes you have not saved yet. They are kept while you move around this page, but they are lost if you reload or close it.`}
        confirmLabel="Switch anyway"
        cancelLabel="Stay here"
        onConfirm={() => {
          const next = pendingSlug;
          setPendingSlug(null);
          if (next) goTo(next);
        }}
        onCancel={() => setPendingSlug(null)}
      />
    </div>
  );
}
