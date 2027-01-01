/* VENDORED from dashboard_engine/ - DO NOT EDIT HERE.
   Edit the master at EmpireSystems/dashboard_engine/ and run:
     python EmpireSystems/tools/sync_dashboard_engine.py
   Drift is enforced by:
     python EmpireSystems/tools/sync_dashboard_engine.py --check */
import { useCallback, useEffect, useRef, useState, type Dispatch, type SetStateAction } from "react";
import { createChannel, createRole, fetchCreateAbilities } from "../api/createRoutes";
import type { Channel, Role } from "../api/types";
import type { CreateAbilities, EntityCreator } from "../components/settings/create";

/** Shown in the form when the page moved to another server before Discord answered. */
export const SERVER_CHANGED =
  "It was created in the server you had open before. Nothing was picked here.";

export interface PageCreator extends EntityCreator {
  /** The same creator, but the bot can ping a role it makes. For a picker whose role is
   *  pinged, in an <EntityCreatorProvider> of its own. */
  mentionable: EntityCreator;
}

/**
 * What a settings page hands to <EntityCreatorProvider> (2027-01-01, opt-in; promoted from
 * Stygian-Relay's page): what the bot may create in this server, and the calls. A created role
 * or channel joins the page's list at once and the field selects it; nothing is saved until the
 * page is. The page's own draft update must be functional, as create.tsx says.
 */
export function usePageCreator<C extends Channel, R extends Role>(
  botName: string,
  guildId: string | undefined,
  setChannels: Dispatch<SetStateAction<C[]>>,
  setRoles: Dispatch<SetStateAction<R[]>>,
): PageCreator {
  const [abilities, setAbilities] = useState<CreateAbilities | null>(null);
  const [abilitiesFailed, setAbilitiesFailed] = useState(false);
  const shown = useRef(guildId);
  shown.current = guildId;

  useEffect(() => {
    setAbilities(null);
    setAbilitiesFailed(false);
    if (!guildId) return;
    let gone = false;
    fetchCreateAbilities(guildId)
      .then((a) => { if (!gone) setAbilities(a); })
      .catch(() => { if (!gone) setAbilitiesFailed(true); });
    return () => { gone = true; };
  }, [guildId]);

  // After a create: the server's own limits and its categories moved with it. The answer
  // before stays when this one fails.
  const made = useCallback(() => {
    if (!guildId) return;
    fetchCreateAbilities(guildId)
      .then((a) => { if (shown.current === guildId) setAbilities(a); })
      .catch(() => {});
  }, [guildId]);

  const creator = (mentionable: boolean): EntityCreator => ({
    botName,
    abilities,
    abilitiesFailed,
    createRole: async (name) => {
      const role = await createRole<R>(guildId!, name, mentionable);
      if (shown.current !== guildId) throw new Error(SERVER_CHANGED);
      setRoles((prev) => (prev.some((r) => r.id === role.id) ? prev : [...prev, role]));
      made();
      return role;
    },
    createChannel: async (name, kind, parentId) => {
      const channel = await createChannel<C>(guildId!, name, kind, parentId);
      if (shown.current !== guildId) throw new Error(SERVER_CHANGED);
      setChannels((prev) => (prev.some((c) => c.id === channel.id) ? prev : [...prev, channel]));
      made();
      return channel;
    },
  });
  return { ...creator(false), mentionable: creator(true) };
}
