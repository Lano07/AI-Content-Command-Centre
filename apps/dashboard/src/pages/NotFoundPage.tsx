import { PageHeader } from "../components/ui";
import { Link } from "../lib/router";

export function NotFoundPage({ path }: { path: string }) {
  return (
    <>
      <PageHeader title="Page not found" />
      <p>
        Nothing lives at <code>{path}</code>. Go back to the <Link to="/">overview</Link>.
      </p>
    </>
  );
}
