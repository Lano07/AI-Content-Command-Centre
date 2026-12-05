/**
 * The dashboard shell: checks the session, shows the sign-in page or the
 * navigation plus the current page. The operator is the only dashboard user.
 */

import { useCallback, useEffect, useState } from "react";
import { ApiError, onSignedOut, setCsrfToken } from "./api/client";
import { api } from "./api/endpoints";
import type { SessionOut, SystemStatusOut } from "./api/types.gen";
import { Loading, Problem } from "./components/ui";
import { Link, useRoute } from "./lib/router";
import type { Route } from "./lib/routes";
import { type Resource, useResource } from "./lib/useResource";
import { ApprovalsPage } from "./pages/ApprovalsPage";
import { AuditPage } from "./pages/AuditPage";
import { ChannelsPage } from "./pages/ChannelsPage";
import { JobDetailPage } from "./pages/JobDetailPage";
import { JobsPage } from "./pages/JobsPage";
import { CharactersPage } from "./pages/CharactersPage";
import { LibraryPage } from "./pages/LibraryPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OverviewPage } from "./pages/OverviewPage";
import { ProjectDetailPage } from "./pages/ProjectDetailPage";
import { ProjectsPage } from "./pages/ProjectsPage";
import { ProvidersPage } from "./pages/ProvidersPage";
import { StudioPage } from "./pages/StudioPage";
import { VideosPage } from "./pages/VideosPage";

type SessionState =
  | { state: "checking" }
  | { state: "unreachable"; error: unknown }
  | { state: "signed_out"; notice: string | null }
  | { state: "signed_in"; session: SessionOut };

const NAV: { to: string; label: string; pages: Route["page"][] }[] = [
  { to: "/", label: "Overview", pages: ["overview"] },
  { to: "/studio", label: "Studio", pages: ["studio"] },
  { to: "/approvals", label: "Approvals", pages: ["approvals"] },
  { to: "/jobs", label: "Jobs", pages: ["jobs", "job"] },
  { to: "/projects", label: "Projects", pages: ["projects", "project"] },
  { to: "/videos", label: "Videos", pages: ["videos"] },
  { to: "/library", label: "Library", pages: ["library"] },
  { to: "/characters", label: "Characters", pages: ["characters"] },
  { to: "/channels", label: "Channels", pages: ["channels"] },
  { to: "/providers", label: "Providers", pages: ["providers"] },
  { to: "/audit", label: "Audit log", pages: ["audit"] },
];

const TITLES: Record<Route["page"], string> = {
  overview: "Overview",
  studio: "AI Studio",
  approvals: "Approvals",
  jobs: "Jobs",
  job: "Job",
  projects: "Projects",
  project: "Project",
  channels: "Channels",
  providers: "Providers",
  videos: "Videos",
  library: "Library",
  characters: "Characters",
  audit: "Audit log",
  not_found: "Not found",
};

function Page({ route, status }: { route: Route; status: Resource<SystemStatusOut> }) {
  switch (route.page) {
    case "overview":
      return <OverviewPage status={status} />;
    case "studio":
      return <StudioPage />;
    case "approvals":
      return <ApprovalsPage onDecided={status.reload} />;
    case "jobs":
      return <JobsPage />;
    case "job":
      return <JobDetailPage key={route.id} id={route.id} />;
    case "projects":
      return <ProjectsPage />;
    case "project":
      return <ProjectDetailPage key={route.id} id={route.id} />;
    case "channels":
      return <ChannelsPage />;
    case "providers":
      return <ProvidersPage />;
    case "videos":
      return <VideosPage />;
    case "library":
      return <LibraryPage />;
    case "characters":
      return <CharactersPage />;
    case "audit":
      return <AuditPage />;
    case "not_found":
      return <NotFoundPage path={route.path} />;
  }
}

function Shell({ onSignOut }: { onSignOut: () => void }) {
  const route = useRoute();
  const status = useResource((signal) => api.status({ signal }), [], 5000);
  const pending = status.data?.pending_approvals ?? 0;

  useEffect(() => {
    document.title = `${TITLES[route.page]} - AI Content Command Centre`;
  }, [route.page]);

  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <Link to="/" className="brand">
          Content Command Centre
        </Link>
        <nav aria-label="Main">
          {NAV.map((item) => (
            <Link key={item.to} to={item.to}
              aria-current={item.pages.includes(route.page) ? "page" : undefined}>
              {item.label}
              {item.to === "/approvals" && pending > 0 ? (
                <span className="count" aria-label={`${pending} waiting`}>
                  {pending}
                </span>
              ) : null}
            </Link>
          ))}
        </nav>
        <button type="button" className="link-button" onClick={onSignOut}>
          Sign out
        </button>
      </header>
      <main id="main" className="content" tabIndex={-1}>
        <Page route={route} status={status} />
      </main>
    </div>
  );
}

export function App() {
  const [session, setSession] = useState<SessionState>({ state: "checking" });

  const checkSession = useCallback(() => {
    api.me().then(
      (me) => {
        if (me.role === "operator") {
          setCsrfToken(me.csrf_token);
          setSession({ state: "signed_in", session: me });
        } else {
          setSession({ state: "signed_out", notice: null });
        }
      },
      (error: unknown) => {
        if (error instanceof ApiError && error.status === 401) {
          setSession({ state: "signed_out", notice: null });
        } else {
          setSession({ state: "unreachable", error });
        }
      },
    );
  }, []);

  useEffect(checkSession, [checkSession]);

  useEffect(
    () =>
      onSignedOut(() => {
        setCsrfToken(null);
        setSession({ state: "signed_out", notice: "Your session ended. Sign in again." });
      }),
    [],
  );

  async function signOut() {
    try {
      await api.logout();
    } catch {
      // The session cookie expires on its own; signing out locally is enough.
    }
    setCsrfToken(null);
    setSession({ state: "signed_out", notice: "You are signed out." });
  }

  switch (session.state) {
    case "checking":
      return (
        <main className="login">
          <Loading what="Connecting" />
        </main>
      );
    case "unreachable":
      return (
        <main className="login">
          <div className="card login-card">
            <h1>AI Content Command Centre</h1>
            <Problem error={session.error} />
            <button
              type="button"
              className="primary"
              onClick={() => {
                setSession({ state: "checking" });
                checkSession();
              }}
            >
              Try again
            </button>
          </div>
        </main>
      );
    case "signed_out":
      return (
        <LoginPage
          notice={session.notice}
          onSignedIn={(me) => {
            setCsrfToken(me.csrf_token);
            setSession({ state: "signed_in", session: me });
          }}
        />
      );
    case "signed_in":
      return <Shell onSignOut={signOut} />;
  }
}
