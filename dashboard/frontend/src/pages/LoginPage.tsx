import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { WIKI_URL } from "../links";
import { discordLoginUrl, fetchPublicStats, type PublicStats } from "../api/client";
import { formatCount } from "../_engine/format";

/**
 * Where to land after Discord sign-in: the page that sent the visitor here.
 *
 * The shared 401 handler bounces to `/login?next=<path>`. Only a path on THIS
 * dashboard is honoured - anything that resolves to another origin, or back to
 * /login, is dropped and sign-in lands on the default home instead, so the
 * parameter can never become an open redirect. The URL handed on is ABSOLUTE
 * because the server's redirect allowlist is anchored on `^https?://` and
 * silently replaces a bare path with the default.
 */
function signInReturnUrl(next: string | null): string | undefined {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) {
    return undefined;
  }
  try {
    const url = new URL(next, window.location.origin);
    if (url.origin !== window.location.origin || url.pathname === "/login") return undefined;
    return url.href;
  } catch {
    return undefined;
  }
}

export default function LoginPage() {
  const [stats, setStats] = useState<PublicStats | null>(null);
  const [searchParams] = useSearchParams();
  const loginHref = discordLoginUrl(signInReturnUrl(searchParams.get("next")));

  useEffect(() => {
    let alive = true;
    fetchPublicStats().then((s) => {
      if (alive) setStats(s);
    });
    return () => {
      alive = false;
    };
  }, []);

  return (
    <main className="login-main">
      <div className="login-hero">
        <img src="/brand/bot-avatar.png" className="login-mark" alt="" />
        <h1>The Codex Dashboard</h1>
        <p className="tagline">
          Sign in with Discord to view stats and manage your servers. Your Empire of Shadows
          session is shared - one login covers every bot dashboard.
        </p>
        <a href={loginHref} className="cta">
          Login with Discord
        </a>
        <p className="eos-muted" style={{ marginTop: "0.75rem", fontSize: "0.85rem" }}>
          One login covers every Empire of Shadows dashboard, so by signing in you agree to the{" "}
          <a
            href="https://eosofficial.club/privacy"
            target="_blank"
            rel="noopener noreferrer"
          >
            Empire of Shadows Privacy Policy
          </a>
          , which covers every bot, dashboard, and tool in the ecosystem. TheCodex has its own{" "}
          <Link to="/privacy">privacy page</Link> for the detail specific to this bot.
        </p>
        <p className="eos-muted" style={{ fontSize: "0.85rem" }}>
          New here?{" "}
          <a
            href="https://eosofficial.club/about"
            target="_blank"
            rel="noopener noreferrer"
          >
            Read what this project is about
          </a>{" "}
          - six bots, one ecosystem, and why it is built that way.
        </p>

        <p className="muted" style={{ fontSize: "0.85rem" }}>
          Want to know how it works?{" "}
          <a href={WIKI_URL} target="_blank" rel="noopener noreferrer">
            Read the TheCodex guide on the wiki
          </a>
          .
        </p>

        <div className="login-divider">Explore the ecosystem</div>

        <div className="login-tiles">
          <a
            className="tile-button"
            href="https://eosofficial.club"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="tile-title">Main Site</span>
            <span className="tile-desc">Empire of Shadows hub - news, links, community.</span>
          </a>
          <a
            className="tile-button"
            href="https://host.eosofficial.club"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="tile-title">TheHost</span>
            <span className="tile-desc">Games and stats dashboard for TheHost bot.</span>
          </a>
          <a
            className="tile-button"
            href="https://ecom.eosofficial.club"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="tile-title">Ecom</span>
            <span className="tile-desc">Leveling, embers, and economy for the Ecom bot.</span>
          </a>
          <a
            className="tile-button"
            href="https://reminder.eosofficial.club"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span className="tile-title">Reminder</span>
            <span className="tile-desc">Bump reminders to keep your server promoted.</span>
          </a>
        </div>

        {stats && (
          <div className="login-stats">
            <span>
              <span className="stat-num">{formatCount(stats.servers)}</span>servers
            </span>
            <span className="stat-sep">·</span>
            <span>
              <span className="stat-num">{formatCount(stats.suggestions)}</span>suggestions
            </span>
            <span className="stat-sep">·</span>
            <span>
              <span className="stat-num">{formatCount(stats.wyr_votes)}</span>daily question votes
            </span>
          </div>
        )}
      </div>

      {/* Reserved for future ecosystem info sections (bot features, screenshots, etc.). */}
      <div className="login-below" />
    </main>
  );
}