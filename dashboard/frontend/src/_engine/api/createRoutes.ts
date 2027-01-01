/* VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
   Edit the master at EmpireSystems/dashboard_engine/ and run:
     python EmpireSystems/tools/sync_dashboard_engine.py
   Drift is enforced by:
     python EmpireSystems/tools/sync_dashboard_engine.py --check */
import { apiFetch } from "./http";
import type { Channel, Role } from "./types";
import type { CreateAbilities } from "../components/settings/create";
import type { CreatableKind } from "../components/settings/names";

/** The calls behind the Create buttons (2027-01-01): the three routes of the engine's
 *  `make_create_router` (`backend/create_routes.py`). `hooks/usePageCreator.ts` uses them. */

const base = (guildId: string) => `/api/guilds/${encodeURIComponent(guildId)}`;

export function fetchCreateAbilities(guildId: string): Promise<CreateAbilities> {
  return apiFetch<CreateAbilities>(`${base(guildId)}/create-abilities`);
}

/** `mentionable` counts only where the bot's router was made with `mentionable_roles=True`. */
export function createRole<R extends Role>(guildId: string, name: string, mentionable = false): Promise<R> {
  return apiFetch<R>(`${base(guildId)}/roles`, {
    method: "POST",
    body: JSON.stringify(mentionable ? { name, mentionable } : { name }),
  });
}

export function createChannel<C extends Channel>(
  guildId: string,
  name: string,
  kind: CreatableKind,
  parentId: string | null,
): Promise<C> {
  return apiFetch<C>(`${base(guildId)}/channels`, {
    method: "POST",
    body: JSON.stringify({ name, kind, parent_id: parentId }),
  });
}
