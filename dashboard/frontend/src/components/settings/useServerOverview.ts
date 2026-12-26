import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { GuildOverview } from "../../api/types";

export interface ServerOverviewState {
  /** The last answer, or null while it is not known. */
  overview: GuildOverview | null;
  /**
   * Read the overview again after `guildId`'s daily question was saved: a save can change
   * whether there is anything to post, so until the new answer nothing is claimed about it.
   */
  rereadWyr: (guildId: string) => void;
}

/**
 * The server overview the settings page draws its context column and rail badges from. It is
 * optional: a failed read claims nothing. The latest read wins (round J6c, 2026-12-25), as in
 * the engine's `useSwitchReadiness`: every read is numbered and an answer is kept only when
 * no read was started after it, so two quick saves, or a save during the first load, never
 * let an older answer overwrite a newer one.
 */
export function useServerOverview(
  guildId: string,
  fetch: (guildId: string) => Promise<GuildOverview> = api.getGuildOverview,
): ServerOverviewState {
  const [overview, setOverview] = useState<GuildOverview | null>(null);
  const fetchRef = useRef(fetch);
  fetchRef.current = fetch;
  const current = useRef(guildId);
  current.current = guildId;
  const latest = useRef(0);

  const read = useCallback((id: string) => {
    const ticket = ++latest.current;
    fetchRef
      .current(id)
      .then((answer) => {
        if (latest.current === ticket) setOverview(answer);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    setOverview(null);
    read(guildId);
  }, [guildId, read]);

  const rereadWyr = useCallback(
    (id: string) => {
      // A save that lands after the page moved to another server says nothing about this one.
      if (id !== current.current) return;
      setOverview((prev) => (prev ? { ...prev, wyr: null } : prev));
      read(id);
    },
    [read],
  );

  return { overview, rereadWyr };
}
