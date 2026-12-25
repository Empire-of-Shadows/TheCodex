import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Guild, User } from "../api/types";
import AppHeader from "../components/AppHeader";
import { BUILDER_NAMES } from "../components/builder/builderNames";
import { GuildWebScene } from "../_engine/components/GuildWebScene";
import { WatchedLink } from "../_engine/components/overview/WatchedLink";
import { useRefetchOnReturn } from "../_engine/hooks/useRefetchOnReturn";

/** Real Discord icon for a guild, or null so the scene draws its generated orb.
 *  Typed on the two fields it reads rather than on codex's Guild, so it also
 *  satisfies the scene's callback, which hands over the wider engine Guild. */
function guildIconUrl(g: { id: string; icon: string | null }): string | null {
  return g.icon ? `https://cdn.discordapp.com/icons/${g.id}/${g.icon}.png?size=64` : null;
}

export default function SettingsPage() {
  const [user, setUser] = useState<User | null>(null);
  const [guilds, setGuilds] = useState<Guild[] | null>(null);
  const [inviteUrl, setInviteUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const navigate = useNavigate();
  // The scene draws its tether to this element, so the panel has to be a real
  // node in the layout even while it is closed.
  const blobRef = useRef<HTMLElement>(null);

  useEffect(() => {
    api.me().then(setUser).catch(() => {});
    api.guilds().then(setGuilds).catch((e) => setError(String(e)));
    api.botInviteUrl().then((r) => setInviteUrl(r.url)).catch(() => {});
  }, []);

  // Back on the tab after inviting the bot, the server's node turns from Invite to
  // its management buttons without a reload. Only the list changes: the open node
  // stays open, and a failed refetch shows no error.
  useRefetchOnReturn<Guild[] | null>(api.guilds, setGuilds);

  // Client guard: only admins reach Settings; everyone else has no Settings nav
  // link. Server-side routes re-check access on their own.
  useEffect(() => {
    if (user && !user.can_access_settings_any) navigate("/me", { replace: true });
  }, [user, navigate]);

  const webGuilds = useMemo(
    () => (guilds ?? []).filter((g) => g.panel_role !== "none"),
    [guilds],
  );
  const counts = useMemo(() => ({
    total: webGuilds.length,
    admin: webGuilds.filter((g) => g.panel_role === "admin").length,
  }), [webGuilds]);
  const selected = webGuilds.find((g) => g.id === selectedId) ?? null;

  const message = error ? (
    <div className="alert danger">{error}</div>
  ) : !guilds ? (
    <p className="eos-muted">Loading servers...</p>
  ) : webGuilds.length === 0 ? (
    <div className="card">
      <h3>No manageable servers</h3>
      <p className="eos-muted">
        You need MANAGE_SERVER permission (or a configured panel role) in a Discord
        server to manage TheCodex.
        {inviteUrl && (
          <>
            {" "}
            {/* Watched: a server the bot joins shows within about 5 s. */}
            <WatchedLink<Guild[]>
              href={inviteUrl}
              load={api.guilds}
              done={(list) => list.some((g) => g.panel_role !== "none" && g.bot_in_guild)}
              onValue={setGuilds}
              forget={api.refreshSessionGuilds}
            >
              Invite TheCodex to a server
            </WatchedLink>.
          </>
        )}
      </p>
    </div>
  ) : null;

  return (
    <div className="app-layout">
      <AppHeader user={user} />

      <div className="settings-scene">
        {message ? (
          <div className="settings-scene__message">{message}</div>
        ) : (
          <>
            <GuildWebScene
              guilds={webGuilds}
              selectedId={selectedId}
              onSelect={setSelectedId}
              tetherTo={blobRef}
              iconUrl={guildIconUrl}
              hubIcon="/brand/logo-mark.png"
            >
              <span className="gw-eyebrow">Configuration</span>
              <h1 className="gw-title" data-gw-collide>The Web of Servers</h1>
              <p className="gw-sub" data-gw-collide>
                Every server you steward, woven together. Pluck a node to manage it.
              </p>
              <p className="gw-counts">
                {counts.total} servers - {counts.admin} admin
              </p>
            </GuildWebScene>

            <aside
              ref={blobRef}
              className={"gw-blob" + (selected ? " is-show" : "")}
              aria-live="polite"
            >
              {selected && (
                <>
                  <button
                    type="button"
                    className="gw-blob-close"
                    aria-label="Close"
                    onClick={() => setSelectedId(null)}
                  >
                    x
                  </button>
                  <SettingsActionPanel
                    guild={selected}
                    inviteUrl={inviteUrl}
                    onNavigate={(path) => navigate(path)}
                    onGuilds={setGuilds}
                  />
                </>
              )}
            </aside>
          </>
        )}
      </div>
    </div>
  );
}

function SettingsActionPanel({
  guild,
  inviteUrl,
  onNavigate,
  onGuilds,
}: {
  guild: Guild;
  inviteUrl: string | null;
  onNavigate: (path: string) => void;
  /** Takes the server list the invite watch reads, so the node changes once the bot is in. */
  onGuilds: (list: Guild[]) => void;
}) {
  const iconUrl = guildIconUrl(guild);

  return (
    <>
      <div className="settings-blob__head">
        <div className="guild-icon" style={{ width: 44, height: 44 }}>
          {iconUrl ? <img src={iconUrl} alt="" /> : (guild.name ?? "?")[0]}
        </div>
        <div style={{ minWidth: 0 }}>
          <div className="guild-name" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {guild.name}
          </div>
          <span className="status-badge status-badge--approved">Admin</span>
        </div>
      </div>

      <div className="settings-blob__actions">
        {!guild.bot_in_guild ? (
          inviteUrl && (
            <WatchedLink<Guild[]>
              className="btn btn-primary"
              href={`${inviteUrl}&guild_id=${guild.id}`}
              load={() => api.guildsPreferring(guild.id)}
              done={(list) => list.some((g) => g.id === guild.id && g.bot_in_guild)}
              onValue={onGuilds}
              watchingChildren="Waiting for TheCodex to join..."
            >
              Invite TheCodex
            </WatchedLink>
          )
        ) : (
          <>
            <button
              className="btn btn-primary"
              onClick={() => onNavigate(`/settings/guilds/${guild.id}/builder`)}
            >
              {BUILDER_NAMES.guide}
            </button>
            <button
              className="btn btn-secondary"
              onClick={() => onNavigate(`/settings/guilds/${guild.id}/builder?mode=greeting`)}
            >
              {BUILDER_NAMES.greeting}
            </button>
            <button
              className="btn btn-secondary"
              onClick={() => onNavigate(`/settings/guilds/${guild.id}/settings`)}
            >
              Settings
            </button>
            <button
              className="btn btn-secondary"
              onClick={() => onNavigate(`/settings/guilds/${guild.id}/audit-log`)}
            >
              Change history
            </button>
          </>
        )}
      </div>

      {!guild.bot_in_guild && (
        <p className="guild-invite-hint" style={{ marginTop: 0 }}>
          Bot not in this server yet. Use the link above to add it, then return here.
        </p>
      )}
    </>
  );
}
