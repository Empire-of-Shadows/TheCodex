import { useCallback, useEffect, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import { incidentsDetail } from "../_engine/api/permissions";
import type { PermissionIncidentsResponse } from "../_engine/api/permissions";
import { fetchPermissionIncidents } from "../_engine/api/permissionRoutes";
import { PermissionProblem } from "../_engine/components/permissions/PermissionProblem";
import type { ChannelNames } from "../_engine/components/permissions/PermissionProblem";
import { useRefetchOnReturn } from "../_engine/hooks/useRefetchOnReturn";

/*
 * What the bot was refused while running (2026-12-21): its open permission incidents,
 * recorded by the bot (Settings.PermissionIncidents) and read through the engine's
 * GET /api/guilds/{id}/permission-incidents, admin only. The texts are the panel's own,
 * shown through the engine's PermissionProblem, so nothing here is set as HTML.
 *
 * The list loads once per server, again when the admin comes back to the tab, and
 * after a Grant permissions press until the shown incidents are gone. A failed read
 * shows nothing: this notice is additive and must never cost a page.
 */

/** A server's open incidents, or null while unknown (not loaded, failed, or `enabled` false). */
export function usePermissionIncidents(
  guildId: string,
  enabled = true,
): [PermissionIncidentsResponse | null, Dispatch<SetStateAction<PermissionIncidentsResponse | null>>] {
  const [incidents, setIncidents] = useState<PermissionIncidentsResponse | null>(null);
  useEffect(() => {
    if (!enabled || !guildId) {
      setIncidents(null);
      return;
    }
    let alive = true;
    fetchPermissionIncidents(guildId)
      .then((r) => { if (alive) setIncidents(r); })
      .catch(() => { if (alive) setIncidents(null); });
    return () => { alive = false; };
  }, [guildId, enabled]);
  const reload = useCallback(
    (): Promise<PermissionIncidentsResponse | null> =>
      enabled && guildId ? fetchPermissionIncidents(guildId) : Promise.resolve(null),
    [guildId, enabled],
  );
  useRefetchOnReturn(reload, setIncidents);
  return [incidents, setIncidents];
}

/** Only the incidents of `features` (all of them when omitted). The grant link is kept
 *  only while one of those can be fixed by a grant. */
function only(
  response: PermissionIncidentsResponse | null,
  features?: readonly string[],
): PermissionIncidentsResponse | null {
  if (!response || !Array.isArray(response.incidents)) return null;
  if (!features) return response;
  const incidents = response.incidents.filter((i) => features.includes(i.feature));
  return {
    incidents,
    grant_url: incidents.some((i) => i.fixable_by_grant) ? response.grant_url : null,
  };
}

/**
 * The open incidents of a server (or of some of its features), each with its text, and
 * a Grant permissions button when one of them is missing a server-wide permission.
 * Draws nothing when there is none.
 */
export function PermissionIncidents({
  guildId,
  incidents,
  onIncidents,
  features,
  channelNames,
}: {
  guildId: string;
  incidents: PermissionIncidentsResponse | null;
  onIncidents: (next: PermissionIncidentsResponse | null) => void;
  /** Manifest feature keys this notice is about; omitted means every feature. */
  features?: readonly string[];
  channelNames?: ChannelNames;
}) {
  const detail = incidentsDetail(only(incidents, features));
  if (!detail) return null;
  return (
    <PermissionProblem<PermissionIncidentsResponse>
      className="codex-permission-incidents"
      detail={detail}
      guildId={guildId}
      load={() => fetchPermissionIncidents(guildId)}
      done={(next) => incidentsDetail(only(next, features)) === null}
      onValue={onIncidents}
      channelNames={channelNames}
    />
  );
}
