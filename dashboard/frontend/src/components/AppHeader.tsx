import { useEffect, useState, type ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { isCodexStaff, staffPermissions } from "../api/client";
import type { User } from "../api/types";
import { AppShell } from "../_engine/components/AppShell";

function navClass({ isActive }: { isActive: boolean }) {
  return "nav-button" + (isActive ? " active" : "");
}

interface AppHeaderProps {
  user?: User | null;
  /** Optional override for the title text. Defaults to "TheCodex Dashboard". */
  title?: string;
  /** Slot rendered between the title and the user-info (e.g. builder back button + guild badge). */
  left?: ReactNode;
  /** Slot rendered to the right of the user-info (e.g. builder mode switch). */
  right?: ReactNode;
  /** Hide the user-info block entirely (logo + title only). */
  hideUser?: boolean;
}

/** TheCodex header: the shared AppShell wired with codex's brand + nav. */
export default function AppHeader({
  user,
  title = "TheCodex Dashboard",
  left,
  right,
  hideUser = false,
}: AppHeaderProps) {
  // Staff holding any of TheCodex's staff permissions get a Staff link. Asked
  // once per page load (staffPermissions shares one request), and only once
  // somebody is signed in.
  const [isStaff, setIsStaff] = useState(false);
  useEffect(() => {
    if (!user) return;
    let alive = true;
    staffPermissions().then((permissions) => {
      if (alive) setIsStaff(isCodexStaff(permissions));
    });
    return () => { alive = false; };
  }, [user]);

  return (
    <AppShell
      user={user}
      hideUser={hideUser}
      left={left}
      right={right}
      brand={
        <h1>
          <img src="/brand/bot-avatar.svg" alt="" />
          <span className="app-header__title-text">{title}</span>
        </h1>
      }
      nav={user ? (
        <>
          {/* "Dashboard" and "Manage", not "Stats" and "Settings": the guild
              tab bar underneath has a Settings tab of its own, and two links
              with the same word leading to different places is how you end up
              on the wrong one.

              Dashboard is `end`-matched because the member home is /me and the
              per-server pages and the privacy page sit underneath it. Without
              it this link would stay lit on every one of them, and on
              /me/privacy two links in the same bar would claim to be the
              current page. */}
          <NavLink to="/me" end className={navClass}>Dashboard</NavLink>
          <NavLink to="/me/privacy" className={navClass}>Privacy</NavLink>
          {user.can_access_settings_any && (
            <NavLink to="/settings" className={navClass}>Manage</NavLink>
          )}
          {/* Only for Empire of Shadows staff holding a codex.* permission.
              Hiding it is not the gate: the server refuses the staff routes to
              anyone else. */}
          {isStaff && (
            <NavLink to="/staff" className={navClass}>Staff</NavLink>
          )}
        </>
      ) : null}
    />
  );
}
