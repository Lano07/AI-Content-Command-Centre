/** Shows a generated file: image, audio, video or text (captions, JSON). */

import { useEffect, useState } from "react";
import type { AssetOut } from "../api/types.gen";
import { formatBytes } from "../lib/format";
import { ReportPreview } from "./ReportPreview";
import { Badge } from "./ui";

const TEXT_LIMIT = 4000;

function TextPreview({ url }: { url: string }) {
  const [text, setText] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    fetch(url, { credentials: "same-origin", signal: controller.signal })
      .then((response) => (response.ok ? response.text() : Promise.reject(new Error("failed"))))
      .then((body) => setText(body.length > TEXT_LIMIT ? `${body.slice(0, TEXT_LIMIT)}\n...` : body))
      .catch((error: unknown) => {
        if (!(error instanceof DOMException && error.name === "AbortError")) setFailed(true);
      });
    return () => controller.abort();
  }, [url]);
  if (failed) return <p className="muted">Preview unavailable.</p>;
  return <pre className="text-preview">{text ?? "Loading..."}</pre>;
}

/** Minimal shape needed for a preview (approval details carry only these fields). */
export interface PreviewAsset {
  id: string;
  filename: string;
  media_type: string;
  size_bytes: number;
  role?: string;
  status?: AssetOut["status"];
  /** What a clip was asked to show. */
  caption?: string;
}

export function AssetPreview({ asset }: { asset: PreviewAsset }) {
  const url = `/api/assets/${asset.id}/content`;
  const type = asset.media_type;
  let body;
  if (type.startsWith("image/")) {
    body = <img src={url} alt={`Generated image ${asset.filename}`} loading="lazy" />;
  } else if (type.startsWith("audio/")) {
    body = <audio controls preload="none" src={url} aria-label={`Audio ${asset.filename}`} />;
  } else if (type.startsWith("video/")) {
    // "#t=0.1" makes browsers show a frame before playing instead of a black box.
    body = <video controls preload="metadata" src={`${url}#t=0.1`} aria-label={`Video ${asset.filename}`} />;
  } else if (asset.role === "report" && type === "application/json") {
    body = <ReportPreview url={url} />;
  } else {
    body = <TextPreview url={url} />;
  }
  return (
    <figure className="asset">
      <div className="asset-body">{body}</div>
      <figcaption>
        <span className="asset-name" title={asset.filename}>
          {asset.role ? <strong>{asset.role}</strong> : null} {asset.filename}
        </span>
        {asset.caption ? <span className="asset-caption">{asset.caption}</span> : null}
        <span className="muted">
          {type}, {formatBytes(asset.size_bytes)}
        </span>
        {asset.status ? <Badge value={asset.status} /> : null}
        <a href={url} target="_blank" rel="noreferrer">
          Open
        </a>
      </figcaption>
    </figure>
  );
}
