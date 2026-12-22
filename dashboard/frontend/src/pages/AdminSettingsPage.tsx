import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { asPermissionDetail, permissionDetail } from "../_engine/api/permissions";
import type { PermissionDetail } from "../_engine/api/permissions";
import { PermissionProblem } from "../_engine/components/permissions/PermissionProblem";
import { PermissionIncidents, usePermissionIncidents } from "../components/PermissionIncidents";
import type {
  Channel,
  GuildOverview,
  GuildSettings,
  Role,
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
import { sectionErrors, sectionProblems } from "../components/settings/requirements";
import ContextColumn from "../components/settings/ContextColumn";
import {
  AnnouncementSectionForm,
  DropsSectionForm,
  GuideSectionForm,
  NewMembersSectionForm,
  PanelAccessSectionForm,
  SEARCH_ANNOUNCEMENT,
  SEARCH_DROPS,
  SEARCH_GUIDE,
  SEARCH_NEW_MEMBERS,
  SEARCH_PANEL_ACCESS,
  SEARCH_SUGGESTIONS,
  SEARCH_TRACKERS,
  SEARCH_WYR,
  SuggestionsSectionForm,
  TrackersSectionForm,
  WyrSectionForm,
} from "../components/settings/sections";

/*
 * Admin settings.
 *
 * The nine-tab strip this replaced sat over one full-bleed card, so a section
 * holding a single dropdown put a 220px select alone in a box as wide as the
 * monitor. The layout is now a rail (grouped navigation plus a search box), a
 * reading-width form column, and a context column showing what the selected
 * feature is actually doing.
 *
 * The save model is unchanged and deliberately uniform: nothing autosaves,
 * every config section has its own Save button, and saving one section leaves
 * unsaved edits in the others alone.
 */

// ---------------------------------------------------------------------------
// Rail definition
// ---------------------------------------------------------------------------

type Slug =
  | "wyr"
  | "new_members"
  | "suggestions"
  | "drops"
  | "announcement"
  | "guide"
  | "trackers"
  | "panel_access";

interface RailItem {
  slug: Slug;
  /** Rail label. */
  label: string;
  /** Heading over the form column. */
  title: string;
  /** Plain-language description of what the feature does for members. */
  blurb: string;
  /** Config sections this rail entry saves, each with its own button. */
  saves: { section: SettingsSection; label: string }[];
  /** Field labels and help text, for the rail search box. */
  search: string[];
}

const RAIL_GROUPS: { name: string; items: RailItem[] }[] = [
  {
    name: "Server",
    items: [
      {
        slug: "wyr",
        label: "Would You Rather",
        title: "Would You Rather",
        blurb:
          "Posts a question in your chosen channel on a schedule and opens a thread underneath it. Members vote with buttons, argue about it in the thread, and can opt in to a ping whenever a new one goes up.",
        saves: [{ section: "wyr", label: "Save" }],
        search: SEARCH_WYR,
      },
      {
        slug: "new_members",
        label: "New members",
        title: "New members",
        blurb:
          "Checks how old an account is before it can settle in, welcomes people who join, and can hand out a starter role automatically.",
        saves: [{ section: "new_members", label: "Save" }],
        search: SEARCH_NEW_MEMBERS,
      },
      {
        slug: "suggestions",
        label: "Suggestions",
        title: "Suggestions",
        blurb:
          "Members send an idea with a command, it gets posted where everyone can vote on it, and a thread opens underneath for discussion. Staff can get their own copy in a private channel.",
        saves: [
          { section: "suggestions", label: "Save suggestions" },
          { section: "server", label: "Save admin channel" },
        ],
        search: SEARCH_SUGGESTIONS,
      },
      {
        slug: "drops",
        label: "Updates and drops",
        title: "Updates and drops",
        blurb:
          "Posts the day's free games and loot drops in your chosen channel, and can keep a separate running list for each kind so members can scroll back through one without the others in the way.",
        saves: [{ section: "drops", label: "Save" }],
        search: SEARCH_DROPS,
      },
      {
        slug: "announcement",
        label: "Announcements",
        title: "Announcements",
        blurb:
          "Watches your announcement channel and opens a discussion thread under each post, so replies stay together instead of burying the announcement itself.",
        saves: [{ section: "announcement", label: "Save" }],
        search: SEARCH_ANNOUNCEMENT,
      },
      {
        slug: "guide",
        label: "Guide and board",
        title: "Guide and board",
        blurb:
          "The guide is a set of pages members browse with a command. The info board is a message you post once, with buttons that show each member a private answer.",
        saves: [{ section: "guide", label: "Save" }],
        search: SEARCH_GUIDE,
      },
      {
        slug: "trackers",
        label: "Trackers",
        title: "Trackers",
        blurb:
          "Two small watchers. One gives a role to members who wear your server tag and takes it back when they stop. The other posts a note whenever someone boosts the server.",
        saves: [
          { section: "tag_tracker", label: "Save Tag Tracker" },
          { section: "boost", label: "Save Boost Tracker" },
        ],
        search: SEARCH_TRACKERS,
      },
    ],
  },
  {
    name: "Access",
    items: [
      {
        slug: "panel_access",
        label: "Who can manage",
        title: "Who can manage",
        blurb:
          "Members holding any of these roles get the same access to the admin panel and this dashboard as someone with Manage Server. Everyone else sees nothing here.",
        saves: [{ section: "roles", label: "Save" }],
        search: SEARCH_PANEL_ACCESS,
      },
    ],
  },
];

const RAIL_ITEMS: RailItem[] = RAIL_GROUPS.flatMap((g) => g.items);

/**
 * The permission manifest's features each rail entry edits (storage/settings/permissions.py):
 * the section shows their open runtime incidents and the warnings of those switched on.
 * Embed Settings has no section here; the overview shows its incidents.
 */
const SECTION_FEATURES: Record<Slug, readonly string[]> = {
  wyr: ["wyr", "wyr_submissions"],
  new_members: [
    "new_members_auto_kick",
    "new_members_greeting",
    "new_members_whitelist",
  ],
  suggestions: ["suggestions"],
  drops: ["drops"],
  announcement: ["announcements", "announcement_auto_delete"],
  guide: ["guide", "board"],
  trackers: ["tag_tracker", "boost_tracker"],
  panel_access: ["panel_access"],
};

const DEFAULT_SLUG: Slug = "wyr";

function parseSlug(raw: string | null): Slug {
  const hit = RAIL_ITEMS.find((i) => i.slug === raw);
  return hit ? hit.slug : DEFAULT_SLUG;
}

/** Terms that reach the audit-log link in the rail search. */
const AUDIT_LOG_SEARCH = [
  "Change history",
  "Audit log",
  "History of changes",
  "Who changed a setting and when",
];

// ---------------------------------------------------------------------------
// Rail badges
// ---------------------------------------------------------------------------

type BadgeTone = "ok" | "warn" | "";

interface Badge {
  text: string;
  tone: BadgeTone;
}

/**
 * What the rail badge says about a feature.
 *
 * "Set up" is the load-bearing one: switched on but missing something it
 * cannot run without, which is the state that looks fine and silently does
 * nothing.
 */
function railBadge(slug: Slug, d: GuildSettings): Badge {
  switch (slug) {
    case "wyr":
      if (!d.wyr.enabled) return { text: "Off", tone: "" };
      return d.wyr.channel_id
        ? { text: "On", tone: "ok" }
        : { text: "Set up", tone: "warn" };
    case "new_members": {
      if (!d.new_members.enabled) return { text: "Off", tone: "" };
      const greetingGap =
        d.new_members.greeting_enabled && !d.new_members.greeting_channel_id;
      const roleGap =
        d.new_members.whitelist_enabled &&
        !d.new_members.whitelist_role_id &&
        !d.new_members.whitelist_role_name;
      return greetingGap || roleGap
        ? { text: "Set up", tone: "warn" }
        : { text: "On", tone: "ok" };
    }
    case "suggestions":
      return d.suggestions.channel_id
        ? { text: "On", tone: "ok" }
        : { text: "Off", tone: "" };
    case "drops":
      if (!d.drops.enabled) return { text: "Off", tone: "" };
      return d.drops.channel_id
        ? { text: "On", tone: "ok" }
        : { text: "Set up", tone: "warn" };
    case "announcement":
      if (!d.announcement.thread_auto_create) return { text: "Off", tone: "" };
      return d.announcement.channel_id
        ? { text: "On", tone: "ok" }
        : { text: "Set up", tone: "warn" };
    case "guide":
      return d.guide.enabled ? { text: "On", tone: "ok" } : { text: "Off", tone: "" };
    case "trackers": {
      const tagOn = d.tag_tracker.enabled;
      const boostOn = d.boost.enabled;
      if (!tagOn && !boostOn) return { text: "Off", tone: "" };
      // Only the role is needed: the tag text is filled in by the bot (2026-11-20).
      const tagGap = tagOn && !d.tag_tracker.role_id;
      const boostGap = boostOn && !d.boost.channel_id;
      return tagGap || boostGap
        ? { text: "Set up", tone: "warn" }
        : { text: "On", tone: "ok" };
    }
    case "panel_access": {
      const count = (d.roles.admin_role_ids ?? []).length;
      return { text: String(count), tone: count > 0 ? "ok" : "" };
    }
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
  const [channels, setChannels] = useState<Channel[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [channelsFailed, setChannelsFailed] = useState(false);
  const [rolesFailed, setRolesFailed] = useState(false);
  const [overview, setOverview] = useState<GuildOverview | null>(null);
  // What the bot may create (Create role / Create channel buttons). Null while
  // loading; on failure every Create button is greyed out with the reason.
  const [abilities, setAbilities] = useState<CreateAbilities | null>(null);
  const [abilitiesFailed, setAbilitiesFailed] = useState(false);
  const [savingSection, setSavingSection] = useState<SettingsSection | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [pendingSlug, setPendingSlug] = useState<Slug | null>(null);
  const [message, setMessage] = useState<
    { kind: "success" | "warning" | "danger"; text: string } | null
  >(null);

  /**
   * A save refused because the bot lacks a permission (the engine's detail): shown under
   * that section through PermissionProblem, with the exact patch that was refused, so its
   * Grant permissions button can send that save again once the grant lands.
   */
  const [problem, setProblem] = useState<{
    slug: Slug;
    section: SettingsSection;
    detail: PermissionDetail;
    patch: SettingsPatch;
  } | null>(null);
  /** The newest draft, read by a grant watch that outlives the render it started in. */
  const draftRef = useRef<GuildSettings | null>(null);
  draftRef.current = draft;
  const [incidents, setIncidents] = usePermissionIncidents(guildId);
  /**
   * What a section's switched-on features could use but lack (a WYR ping role Discord
   * will not ping): the panel's warnings block. Read when the section opens, replaced by
   * what a save of it answers, and shown under it with Grant permissions.
   */
  const [warnings, setWarnings] = useState<{ slug: Slug; detail: PermissionDetail } | null>(null);

  const slug = parseSlug(searchParams.get("s"));

  useEffect(() => {
    api.me().then(setUser).catch(() => {});
  }, []);

  useEffect(() => {
    setWarnings(null);
    const features = SECTION_FEATURES[slug];
    if (features.length === 0) return;
    let live = true;
    api
      .permissionWarnings(guildId, features)
      .then((r) => {
        const detail = asPermissionDetail(r.warnings);
        if (live) setWarnings(detail ? { slug, detail } : null);
      })
      // Only a note: a failed read leaves the section as it is.
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [guildId, slug]);

  /** Channel names for the `<#id>` mentions in permission texts. */
  const channelNames = useMemo(
    () => Object.fromEntries(channels.map((c) => [c.id, c.name])) as Record<string, string>,
    [channels],
  );

  useEffect(() => {
    setMessage(null);
    setProblem(null);
    setLoadError(null);

    api
      .settings(guildId)
      .then((s) => {
        setResp(s);
        setDraft(s.config);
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

    // Optional. The context column drops the rows it cannot fill.
    api
      .getGuildOverview(guildId)
      .then((o) => setOverview(o))
      .catch(() => setOverview(null));

    setAbilities(null);
    setAbilitiesFailed(false);
    api
      .getCreateAbilities(guildId)
      .then((a) => setAbilities(a))
      .catch(() => setAbilitiesFailed(true));
  }, [guildId]);

  // Any rail entry with unsaved edits, by the same comparison as isDirty below
  // (here because a hook cannot follow the early returns). A server switch from
  // the picker drops the draft, so it asks first.
  useUnsavedGuard(
    resp !== null &&
      draft !== null &&
      RAIL_ITEMS.some((item) =>
        item.saves.some(
          (s) => JSON.stringify(draft[s.section]) !== JSON.stringify(resp.config[s.section]),
        ),
      ),
  );

  // The loading and failure branches carry the same shell as the loaded page:
  // header, .page, and the tab bar. The tab bar is the only way off this page
  // now that the header's back button is gone, and a settings load that fails
  // is exactly when somebody needs to leave for the change history or the
  // builder - both of which read different endpoints and may well be fine.
  if (loadError) {
    return (
      <div className="app-layout admin-settings-page">
        <AppHeader user={user} />
        <div className="page">
          <DashHero
            eyebrow={guildName ?? "Server"}
            title="Server Settings"
            sub="Configure screening, knowledge base, and permissions for this server."
          />
          <AdminNav guildId={guildId} />
          <div className="alert danger" role="alert" style={{ marginTop: 16 }}>
            {loadError}
          </div>
        </div>
      </div>
    );
  }
  if (!resp || !draft) {
    return (
      <div className="app-layout admin-settings-page">
        <AppHeader user={user} />
        <div className="page">
          <DashHero
            eyebrow={guildName ?? "Server"}
            title="Server Settings"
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

  const isDirty = (section: SettingsSection): boolean => {
    return JSON.stringify(draft[section]) !== JSON.stringify(resp.config[section]);
  };

  /** Take a successful save of `section` (rail entry `target`) into the page. */
  const applySaved = (
    target: Slug,
    section: SettingsSection,
    result: Awaited<ReturnType<typeof api.saveSettings>>,
  ) => {
    // resp is the canonical server state (full config returned by PUT).
    // draft preserves unsaved edits on other sections - only the just-saved
    // section is replaced with the server's canonical version.
    setResp((prev) => (prev ? { ...prev, config: result.config } : prev));
    setDraft((prev) =>
      prev ? { ...prev, [section]: result.config[section] } : result.config,
    );
    setMessage({ kind: "success", text: `Saved ${section.replace("_", " ")}.` });
    // A save can go through and still have something to say (a ping role Discord will
    // not ping yet): shown under the section with the confirmation, never instead of
    // it. With none, ask again, since the save may have switched a feature on or off.
    const found = asPermissionDetail(result.permission_warnings);
    if (found) {
      setWarnings({ slug: target, detail: found });
    } else {
      setWarnings(null);
      const features = SECTION_FEATURES[target];
      if (features.length > 0) {
        api
          .permissionWarnings(guildId, features)
          .then((r) => {
            const detail = asPermissionDetail(r.warnings);
            if (detail) setWarnings({ slug: target, detail });
          })
          .catch(() => undefined);
      }
    }
  };

  const saveSection = async (section: SettingsSection) => {
    setSavingSection(section);
    setMessage(null);
    setProblem(null);
    const target = slug;
    const patch: SettingsPatch = {
      [section]: draft[section],
    } as SettingsPatch;
    try {
      const result = await api.saveSettings(guildId, patch);
      applySaved(target, section, result);
    } catch (e) {
      // A refusal over the bot's permissions is the engine's detail: shown with its
      // texts and the Grant permissions button instead of one line of error text.
      const detail = permissionDetail(e);
      if (detail) {
        setProblem({ slug: target, section, detail, patch });
      } else {
        setMessage({ kind: "danger", text: formatError(e, "Save failed.") });
      }
    } finally {
      setSavingSection(null);
    }
  };

  /**
   * What the Grant permissions button checks after a refused save: the same save, sent
   * again, and only while the section still holds exactly what was refused (an edit
   * made since stops it, so a later draft is never saved behind the admin's back).
   */
  const retryRefusedSave = (refused: NonNullable<typeof problem>) => async () => {
    const current = draftRef.current;
    const unchanged = current !== null &&
      JSON.stringify(current[refused.section]) === JSON.stringify(refused.patch[refused.section]);
    if (!unchanged) throw new Error("The section changed since the refused save.");
    return api.saveSettings(guildId, refused.patch);
  };

  const active = RAIL_ITEMS.find((i) => i.slug === slug) ?? RAIL_ITEMS[0];
  const activeDirty = active.saves.some((s) => isDirty(s.section));
  // A switched-on feature missing what it needs: red on the field, Save held off.
  // What the rules need beyond the draft: can this server have a tag at all,
  // and was the Tag Tracker already on when the page loaded.
  const ruleCtx = {
    tagTrackerAvailable: resp.tag_tracker_available ?? null,
    tagTrackerWasOn: resp.config.tag_tracker.enabled,
  };
  const activeProblems = active.saves.flatMap((s) => sectionProblems(s.section, draft, ruleCtx));

  // Creating a role or channel adds it to the picker lists straight away (the
  // field then selects it); the abilities are re-read because counts and
  // categories may have changed. Nothing is saved until the section is.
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
    if (activeDirty) {
      setPendingSlug(next);
      return;
    }
    goTo(next);
  };

  const q = query.trim().toLowerCase();
  const itemMatches = (item: RailItem): boolean => {
    if (!q) return true;
    if (item.label.toLowerCase().includes(q)) return true;
    if (item.title.toLowerCase().includes(q)) return true;
    return item.search.some((s) => s.toLowerCase().includes(q));
  };
  const auditMatches = !q || AUDIT_LOG_SEARCH.some((s) => s.toLowerCase().includes(q));
  const anyMatch = RAIL_ITEMS.some(itemMatches) || auditMatches;

  return (
    <div className="app-layout admin-settings-page">
      {/* No back button in the header: AdminNav underneath already leads back
          to the server list, and two competing "go back" controls a few pixels
          apart landed in different places. */}
      <AppHeader user={user} />

      <div className="page">
        <DashHero
          eyebrow={guildName ?? "Server"}
          title="Server Settings"
          sub="Configure screening, knowledge base, and permissions for this server."
        />
        <AdminNav guildId={guildId} />

        {message && (
          <div className={`alert ${message.kind}`} style={{ marginTop: 16 }}>
            {message.text}
          </div>
        )}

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

            <nav className="set-rail" aria-label="Settings sections">
              {RAIL_GROUPS.map((group) => {
                const items = group.items.filter(itemMatches);
                const showAudit = group.name === "Access" && auditMatches;
                if (items.length === 0 && !showAudit) return null;
                return (
                  <Fragment key={group.name}>
                    <div className="set-rail__grp">{group.name}</div>
                    {items.map((item) => {
                      const dirty = item.saves.some((s) => isDirty(s.section));
                      const badge = dirty
                        ? { text: "Unsaved", tone: "warn" as BadgeTone }
                        : railBadge(item.slug, draft);
                      return (
                        <button
                          key={item.slug}
                          type="button"
                          className={
                            "set-rail__item" + (item.slug === slug ? " is-active" : "")
                          }
                          aria-current={item.slug === slug ? "page" : undefined}
                          onClick={() => requestSlug(item.slug)}
                        >
                          <span>{item.label}</span>
                          <span
                            className={
                              "set-rail__badge" +
                              (badge.tone ? ` set-rail__badge--${badge.tone}` : "")
                            }
                          >
                            {badge.text}
                          </span>
                        </button>
                      );
                    })}
                    {showAudit && (
                      <Link
                        className="set-rail__item"
                        to={adminHref(`/settings/guilds/${guildId}/audit-log`)}
                      >
                        <span>Change history</span>
                      </Link>
                    )}
                  </Fragment>
                );
              })}
              {!anyMatch && (
                <p className="set-rail__empty">
                  Nothing here matches "{query.trim()}".
                </p>
              )}
            </nav>
          </div>

          <PickerStatusProvider value={{ channelsFailed, rolesFailed }}>
           <EntityCreatorProvider value={creator}>
            <div className="set-main">
              <div className="set-head">
                <h1>{active.title}</h1>
                <p>{active.blurb}</p>
              </div>

              {/* What the bot was refused while running, for this section's features. */}
              <PermissionIncidents
                guildId={guildId}
                incidents={incidents}
                onIncidents={setIncidents}
                features={SECTION_FEATURES[slug]}
                channelNames={channelNames}
              />

              {slug === "wyr" && (
                <WyrSectionForm
                  value={draft.wyr}
                  channels={channels}
                  roles={roles}
                  onChange={(v) => updateSection("wyr", v)}
                  errors={sectionErrors("wyr", draft)}
                />
              )}
              {slug === "new_members" && (
                <NewMembersSectionForm
                  guildId={guildId}
                  value={draft.new_members}
                  channels={channels}
                  roles={roles}
                  onChange={(v) => updateSection("new_members", v)}
                  errors={sectionErrors("new_members", draft)}
                />
              )}
              {slug === "suggestions" && (
                <SuggestionsSectionForm
                  value={draft.suggestions}
                  server={draft.server}
                  channels={channels}
                  onChange={(v) => updateSection("suggestions", v)}
                  onServerChange={(v) => updateSection("server", v)}
                />
              )}
              {slug === "drops" && (
                <DropsSectionForm
                  value={draft.drops}
                  channels={channels}
                  roles={roles}
                  onChange={(v) => updateSection("drops", v)}
                  errors={sectionErrors("drops", draft)}
                />
              )}
              {slug === "announcement" && (
                <AnnouncementSectionForm
                  value={draft.announcement}
                  channels={channels}
                  onChange={(v) => updateSection("announcement", v)}
                />
              )}
              {slug === "guide" && (
                <GuideSectionForm
                  guildId={guildId}
                  value={draft.guide}
                  channels={channels}
                  onChange={(v) => updateSection("guide", v)}
                />
              )}
              {slug === "trackers" && (
                <TrackersSectionForm
                  tag={draft.tag_tracker}
                  boost={draft.boost}
                  channels={channels}
                  roles={roles}
                  onTagChange={(v) => updateSection("tag_tracker", v)}
                  onBoostChange={(v) => updateSection("boost", v)}
                  tagErrors={sectionErrors("tag_tracker", draft, ruleCtx)}
                  tagAvailable={resp.tag_tracker_available ?? null}
                  tagWasOn={resp.config.tag_tracker.enabled}
                  boostErrors={sectionErrors("boost", draft)}
                />
              )}
              {slug === "panel_access" && (
                <PanelAccessSectionForm
                  value={draft.roles}
                  roles={roles}
                  onChange={(v) => updateSection("roles", v)}
                />
              )}

              {problem && problem.slug === slug && (
                <PermissionProblem<Awaited<ReturnType<typeof api.saveSettings>>>
                  key={JSON.stringify(problem.patch)}
                  detail={problem.detail}
                  guildId={guildId}
                  load={retryRefusedSave(problem)}
                  done={() => true}
                  onValue={(result) => {
                    const refused = problem;
                    setProblem(null);
                    applySaved(refused.slug, refused.section, result);
                  }}
                  channelNames={channelNames}
                />
              )}
              {warnings && warnings.slug === slug && !(problem && problem.slug === slug) && (
                <PermissionProblem<Awaited<ReturnType<typeof api.permissionWarnings>>>
                  detail={warnings.detail}
                  guildId={guildId}
                  load={() => api.permissionWarnings(guildId, SECTION_FEATURES[warnings.slug])}
                  done={(r) => asPermissionDetail(r.warnings) === null}
                  onValue={(r) => {
                    const detail = asPermissionDetail(r.warnings);
                    const shown = warnings.slug;
                    setWarnings(detail ? { slug: shown, detail } : null);
                  }}
                  channelNames={channelNames}
                />
              )}

              <div className="savebar">
                {active.saves.map((s) => {
                  const dirty = isDirty(s.section);
                  const saving = savingSection === s.section;
                  const blocked = sectionProblems(s.section, draft, ruleCtx).length > 0;
                  return (
                    <button
                      key={s.section}
                      type="button"
                      className="btn btn-primary"
                      disabled={!dirty || saving || blocked}
                      title={blocked ? "Fix the fields marked in red first." : undefined}
                      onClick={() => saveSection(s.section)}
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
                  {activeDirty ? "Unsaved changes" : "Everything here is saved"}
                </span>
                )}
              </div>
            </div>
           </EntityCreatorProvider>
          </PickerStatusProvider>

          <aside className="set-ctx" aria-label="Current state">
            <ContextColumn
              slug={slug}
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
        message={`"${active.title}" has changes you have not saved yet. They are kept while you move around this page, but they are lost if you reload or close it.`}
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
