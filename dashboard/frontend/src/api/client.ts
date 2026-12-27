import type {
  User,
  Guild,
  GuideData,
  GreetingData,
  BoardData,
  BoardPosted,
  UserActivity,
  UserEntitlements,
  GuildOverview,
  Channel,
  Role,
  AuditLogResponse,
  AuditLogSummary,
  SettingsResponse,
  SettingsPatch,
  GuildSettings,
  SaveNotice,
  ColorSetsSave,
  ColorSetsSaveResult,
  ColorSetsState,
  StaffMe,
  StaffServerList,
  StaffSummary,
  StaffUsage,
  UsageWindowDays,
} from "./types";
import { apiFetch, apiUrl } from "../_engine/api/http";
import { asHistoryCounts, asHistoryFeatures, asHistoryName } from "../_engine/api/history";
import { fetchGuildsPreferring, refreshSessionGuilds } from "../_engine/api/freshnessRoutes";
import type { CreateAbilities } from "../_engine/components/settings/create";
import type { CreatableKind } from "../_engine/components/settings/names";

// Re-export the shared transport surface for pages/components.
export {
  UnauthorizedError,
  ApiError,
  TimeoutError,
  discordLoginUrl,
  logout,
} from "../_engine/api/http";

/**
 * The member's data collection opt-outs.
 *
 * `true` means "stop collecting", so the whole map defaults to false. `all` is
 * the master switch and wins over the four feature flags, which keep whatever
 * they were set to underneath it.
 */
export interface PrivacyFeatures {
  all: boolean;
  wyr: boolean;
  suggestions: boolean;
  boosts: boolean;
  member_snapshot: boolean;
}

/** A server the member set its own switches for with /privacy in Discord.
 *  `name` is null when the session does not list the server (left it). */
export interface PrivacyServer {
  id: string;
  name: string | null;
  features: PrivacyFeatures;
}

/** GET /api/user/privacy, and what a save answers with. */
export interface PrivacyChoices {
  features: PrivacyFeatures;
  servers: PrivacyServer[];
}

/** A save: only the switches that changed, account-wide and per server id. */
export interface PrivacyChanges {
  features?: Partial<PrivacyFeatures>;
  servers?: Record<string, Partial<PrivacyFeatures>>;
}

export const api = {
  me: () => apiFetch<User>("/api/me", { suppressAuthHandler: true }),
  guilds: () => apiFetch<Guild[]>("/api/guilds"),
  // The same list while an invite watcher waits on one server, and the member's own
  // server list read again: the engine's calls (_engine/api/freshnessRoutes.ts).
  guildsPreferring: (gid: string) => fetchGuildsPreferring<Guild>(gid),
  refreshSessionGuilds,
  botInviteUrl: () => apiFetch<{ url: string }>("/api/bot-invite-url"),
  getUserActivity: (guildId?: string) =>
    apiFetch<UserActivity>(guildId ? `/api/user-activity?guild_id=${guildId}` : "/api/user-activity"),

  /** What the member can use in one guild. Guild-scoped; any member of it may ask. */
  getUserEntitlements: (guildId: string) =>
    apiFetch<UserEntitlements>(`/api/user-entitlements?guild_id=${guildId}`),

  /**
   * Everything the admin home shows for one guild, in one request.
   * Panel-access gated; 403 for a member with no admin tier in that guild.
   */
  getGuildOverview: (guildId: string) =>
    apiFetch<GuildOverview>(`/api/guilds/${guildId}/overview`),

  // `locked`: the lock line while the Guide (or, for the greeting, New Members
  // Processing) is off, when the builder cannot save; null when unlocked (round E2).
  // `starter`: the server has no guide of its own, so this is the starter guide the bot
  // serves its members, not stored until someone saves it.
  getGuide: (guildId: string) =>
    apiFetch<{ guide_data: GuideData | null; starter?: boolean; locked?: string | null }>(`/api/guilds/${guildId}/guide`),
  putGuide: (guildId: string, guide_data: GuideData) =>
    apiFetch<{ ok: boolean; guide_data: GuideData }>(`/api/guilds/${guildId}/guide`, {
      method: "PUT",
      body: JSON.stringify({ guide_data }),
    }),

  getGreeting: (guildId: string) =>
    apiFetch<{ greeting_data: GreetingData | null; locked?: string | null }>(
      `/api/guilds/${guildId}/greeting`,
    ),
  putGreeting: (guildId: string, greeting_data: GreetingData) =>
    apiFetch<{ ok: boolean }>(`/api/guilds/${guildId}/greeting`, {
      method: "PUT",
      body: JSON.stringify({ greeting_data }),
    }),

  getBoard: (guildId: string) =>
    apiFetch<{ board_data: BoardData | null; posted: BoardPosted | null }>(
      `/api/guilds/${guildId}/board`,
    ),
  putBoard: (guildId: string, board_data: BoardData) =>
    apiFetch<{ ok: boolean }>(`/api/guilds/${guildId}/board`, {
      method: "PUT",
      body: JSON.stringify({ board_data }),
    }),

  validateGuide: (data: GuideData) =>
    apiFetch<{ valid: boolean; error: string | null }>("/api/validate/guide", {
      method: "POST",
      body: JSON.stringify({ data }),
    }),
  validateGreeting: (data: GreetingData) =>
    apiFetch<{ valid: boolean; error: string | null }>("/api/validate/greeting", {
      method: "POST",
      body: JSON.stringify({ data }),
    }),
  validateBoard: (data: BoardData) =>
    apiFetch<{ valid: boolean; error: string | null }>("/api/validate/board", {
      method: "POST",
      body: JSON.stringify({ data }),
    }),

  getChannels: (guildId: string) =>
    apiFetch<Channel[]>(`/api/guilds/${guildId}/channels`),
  getRoles: (guildId: string) =>
    apiFetch<Role[]>(`/api/guilds/${guildId}/roles`),

  // Create a role or channel from a settings picker (2026-11-20). Saves no setting.
  getCreateAbilities: (guildId: string) =>
    apiFetch<CreateAbilities>(`/api/guilds/${guildId}/create-abilities`),
  createRole: (guildId: string, name: string) =>
    apiFetch<Role>(`/api/guilds/${guildId}/roles`, {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  createChannel: (
    guildId: string,
    name: string,
    kind: CreatableKind,
    parentId: string | null,
  ) =>
    apiFetch<Channel>(`/api/guilds/${guildId}/channels`, {
      method: "POST",
      body: JSON.stringify({ name, kind, parent_id: parentId }),
    }),

  getDocs: (builder: "guide" | "greeting" | "board", topic: string) =>
    apiFetch<{ title: string; content: string }>(`/api/docs/${builder}/${topic}`),

  settings: (guildId: string) =>
    apiFetch<SettingsResponse>(`/api/guilds/${guildId}/settings`),
  // `permission_warnings`: what the save found without refusing (a WYR ping role Discord
  // will not ping), the engine's detail, or null. A refusal over the bot's permissions is
  // the engine's detail too, read from the error with `permissionDetail`. The warnings of
  // a section are read by the engine's usePermissionSave (`fetchPermissionWarnings`, the
  // settings router's GET /guilds/{id}/permission-warnings). `notices`: lines the save
  // answers for the page, as the panel's followups (Embed Settings, round G3a).
  saveSettings: (guildId: string, patch: SettingsPatch) =>
    apiFetch<{ config: GuildSettings; permission_warnings?: unknown; notices?: SaveNotice[] }>(
      `/api/guilds/${guildId}/settings`,
      {
        method: "PUT",
        body: JSON.stringify(patch),
      },
    ),
  // Color Sets' own Save (round G3b, 2026-12-23). 400: a refusal in the panel's words
  // (`ColorSetRefusal`); 409: `{confirmations}` to ask once, then send again with
  // `confirmed: true`; 503: `ColorSetsFailure`. Each is read from the error's `body.detail`.
  saveColorSets: (guildId: string, body: ColorSetsSave) =>
    apiFetch<ColorSetsSaveResult>(`/api/guilds/${guildId}/settings/color-sets`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  // The starter palettes, once, for a server with a default color and none handed out yet.
  seedColorSets: (guildId: string) =>
    apiFetch<{ color_sets: ColorSetsState }>(`/api/guilds/${guildId}/settings/color-sets/seed`, {
      method: "POST",
    }),

  auditLog: (
    guildId: string,
    before?: string | null,
    feature?: string | null,
    limit = 50,
  ) => {
    const params = new URLSearchParams({ limit: String(limit) });
    if (before) params.set("before", before);
    if (feature) params.set("feature", feature);
    return apiFetch<AuditLogResponse>(
      `/api/guilds/${guildId}/audit-log?${params.toString()}`,
    ).then((r) => ({
      ...r,
      entries: r.entries.map((e) => ({ ...e, ...asHistoryName(e) })),
      features: asHistoryFeatures(r.features),
    }));
  },

  /** Totals over the whole log, for the summary tile. Same admin gate as auditLog. */
  auditLogSummary: (guildId: string) =>
    apiFetch<AuditLogSummary>(`/api/guilds/${guildId}/audit-log/summary`)
      .then((s) => ({ ...s, by_feature: asHistoryCounts(s.by_feature) })),

  /** Data collection opt-outs: account-wide, plus any set for one server with /privacy. */
  getUserPrivacy: () => apiFetch<PrivacyChoices>("/api/user/privacy"),
  /** Sends only the switches that changed; answers with everything as stored after. */
  saveUserPrivacy: (changes: PrivacyChanges) =>
    apiFetch<PrivacyChoices>("/api/user/privacy", {
      method: "PUT",
      body: JSON.stringify(changes),
    }),

  userDataGuilds: () =>
    apiFetch<{ id: string; name: string | null; icon: string | null }[]>(
      "/api/user/data/guilds",
    ),
  exportUserDataUrl: (guildId?: string | null) =>
    guildId
      ? apiUrl(`/api/user/data/export?guild_id=${encodeURIComponent(guildId)}`)
      : apiUrl("/api/user/data/export"),
  deleteUserData: (guildId?: string | null) =>
    apiFetch<{ user_id: string; guild_id: string | null; deleted: Record<string, number> }>(
      "/api/user/data",
      { method: "DELETE", body: JSON.stringify({ confirm: true, guild_id: guildId ?? null }) },
    ),

  /* The staff dashboard. The summary answers any Codex staff member; the
   * server list and usage answer only `codex.stats`. All three are 404 for
   * everyone else. */
  staffSummary: () => apiFetch<StaffSummary>("/api/staff/summary"),
  staffServers: () => apiFetch<StaffServerList>("/api/staff/servers"),
  /** Omit the server and feature to count across every server and feature. */
  staffUsage: (days: UsageWindowDays, guildId?: string | null, feature?: string | null) => {
    const params = new URLSearchParams();
    params.set("days", String(days));
    if (guildId) params.set("guild_id", guildId);
    if (feature) params.set("feature", feature);
    return apiFetch<StaffUsage>(`/api/staff/usage?${params.toString()}`);
  },
};

/** The staff permission that opens server-level figures: the server list and usage. */
export const STAFF_STATS_PERMISSION = "codex.stats";

/** True when any of `permissions` is one of TheCodex's (the Staff page opens). */
export function isCodexStaff(permissions: string[]): boolean {
  return permissions.some((p) => p.startsWith("codex."));
}

let staffPermissionsRequest: Promise<string[]> | null = null;

/**
 * The signed-in user's staff permissions, asked for once per page load and
 * shared by every caller (the header asks on every page). Anyone who is not
 * staff, and any failure, reads as no permissions: the link stays hidden, and
 * the server refuses the staff routes regardless of what this says.
 *
 * suppressAuthHandler: a 401 here means "not signed in", which the page itself
 * handles; it must not bounce the visitor to /login.
 */
export function staffPermissions(): Promise<string[]> {
  if (!staffPermissionsRequest) {
    staffPermissionsRequest = apiFetch<StaffMe>("/api/staff/me", { suppressAuthHandler: true })
      .then((r) => (Array.isArray(r.permissions) ? r.permissions : []))
      .catch(() => {
        // Not cached on failure, so a later page can ask again.
        staffPermissionsRequest = null;
        return [];
      });
  }
  return staffPermissionsRequest;
}

export interface PublicStats {
  servers: number;
  suggestions: number;
  wyr_votes: number;
}

export async function fetchPublicStats(): Promise<PublicStats | null> {
  try {
    const resp = await fetch(apiUrl("/api/stats/public"), { credentials: "omit" });
    if (!resp.ok) return null;
    return (await resp.json()) as PublicStats;
  } catch {
    return null;
  }
}
