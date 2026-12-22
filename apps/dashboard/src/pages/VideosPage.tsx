import { useState } from "react";
import { api } from "../api/endpoints";
import type { AssetOut, AssetStatus } from "../api/types.gen";
import { AssetPreview } from "../components/AssetPreview";
import { Empty, Loading, PageHeader, Problem } from "../components/ui";
import { formatDateTime } from "../lib/format";
import { Link } from "../lib/router";
import { jobPath, projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

const FILTERS: { label: string; status?: AssetStatus }[] = [
  { label: "Waiting for review", status: "pending_review" },
  { label: "Approved", status: "approved" },
  { label: "Rejected", status: "rejected" },
  { label: "All" },
];

function seconds(asset: AssetOut): string {
  const value = Number(asset.metadata.duration_seconds);
  return Number.isFinite(value) && value > 0 ? `${value.toFixed(1)} s` : "";
}

export function VideosPage() {
  const [selected, setSelected] = useState(0);
  const filter = FILTERS[selected] ?? FILTERS[0]!;
  const videos = useResource(
    // role "video": finished videos only, not the short clips a Short is made from.
    (signal) =>
      api.assets.list({ kind: "video", role: "video", status: filter.status, limit: 100 }, { signal }),
    [selected],
    5000,
  );
  return (
    <>
      <PageHeader
        title="Videos"
        subtitle="Rendered Shorts. Each passed its checks before it got here; review them on the Approvals page."
      />
      <div className="filters" role="group" aria-label="Filter videos by review status">
        {FILTERS.map((option, index) => (
          <button
            key={option.label}
            type="button"
            className={index === selected ? "chip selected" : "chip"}
            aria-pressed={index === selected}
            onClick={() => setSelected(index)}
          >
            {option.label}
          </button>
        ))}
      </div>
      {videos.error ? <Problem error={videos.error} /> : null}
      {!videos.data ? (
        <Loading />
      ) : videos.data.length === 0 ? (
        <Empty>
          No videos here yet. Request a "Vertical Short" job in a project, choosing approved images and narration.
        </Empty>
      ) : (
        <div className="assets videos">
          {videos.data.map((video) => (
            <div key={video.id} className="video-card">
              <AssetPreview asset={video} />
              <p className="muted">
                {seconds(video)} · {formatDateTime(video.created_at)} ·{" "}
                {video.job_id ? <Link to={jobPath(video.job_id)}>Job and check report</Link> : null} ·{" "}
                <Link to={projectPath(video.project_id)}>Project</Link>
              </p>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
