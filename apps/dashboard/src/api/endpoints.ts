/** One typed function per API endpoint the dashboard uses. */

import { query, request, upload } from "./client";
import type * as T from "./types.gen";

type Signal = { signal?: AbortSignal };

/** What the operator records about a music track when adding it to the library. */
export interface LibraryMeta {
  title: string;
  licence: string;
  commercial_use: T.CommercialUse;
  source_url: string;
  attribution: string;
  author: string;
  verified_on: string | null;
  notes: string;
}

export const api = {
  me: () => request<T.SessionOut>("GET", "/auth/me", undefined, { notifySignedOut: false }),
  login: (token: string) =>
    request<T.SessionOut>("POST", "/auth/login", { token }, { notifySignedOut: false }),
  logout: () => request<void>("POST", "/auth/logout", undefined, { notifySignedOut: false }),
  status: (o: Signal = {}) => request<T.SystemStatusOut>("GET", "/system/status", undefined, o),

  channels: {
    list: (includeArchived = false, o: Signal = {}) =>
      request<T.ChannelOut[]>(
        "GET",
        `/channels${query({ include_archived: includeArchived })}`,
        undefined,
        o,
      ),
    create: (body: T.ChannelCreate) => request<T.ChannelOut>("POST", "/channels", body),
    update: (id: string, body: T.ChannelUpdate) =>
      request<T.ChannelOut>("PATCH", `/channels/${id}`, body),
  },

  projects: {
    list: (params: { channel_id?: string; include_archived?: boolean } = {}, o: Signal = {}) =>
      request<T.ProjectOut[]>("GET", `/projects${query(params)}`, undefined, o),
    get: (id: string, o: Signal = {}) =>
      request<T.ProjectDetailOut>("GET", `/projects/${id}`, undefined, o),
    create: (body: T.ProjectCreate) => request<T.ProjectOut>("POST", "/projects", body),
    update: (id: string, body: T.ProjectUpdate) =>
      request<T.ProjectOut>("PATCH", `/projects/${id}`, body),
  },

  jobs: {
    list: (
      params: { status?: readonly T.JobStatus[]; project_id?: string; limit?: number } = {},
      o: Signal = {},
    ) => request<T.JobOut[]>("GET", `/jobs${query(params)}`, undefined, o),
    get: (id: string, o: Signal = {}) =>
      request<T.JobDetailOut>("GET", `/jobs/${id}`, undefined, o),
    create: (body: T.JobCreate) => request<T.JobOut>("POST", "/jobs", body),
    cancel: (id: string, reason: string) =>
      request<T.JobOut>("POST", `/jobs/${id}/cancel`, { reason }),
    retry: (id: string) => request<T.JobOut>("POST", `/jobs/${id}/retry`),
  },

  approvals: {
    list: (
      params: { status?: T.ApprovalStatus; project_id?: string; limit?: number } = {},
      o: Signal = {},
    ) => request<T.ApprovalOut[]>("GET", `/approvals${query(params)}`, undefined, o),
    decide: (id: string, body: T.ApprovalDecision) =>
      request<T.ApprovalOut>("POST", `/approvals/${id}/decision`, body),
  },

  assets: {
    list: (
      params: {
        project_id?: string;
        job_id?: string;
        status?: T.AssetStatus;
        kind?: T.AssetKind;
        role?: string;
        limit?: number;
      } = {},
      o: Signal = {},
    ) => request<T.AssetOut[]>("GET", `/assets${query(params)}`, undefined, o),
  },

  requests: {
    list: (params: { status?: T.RequestStatus } = {}, o: Signal = {}) =>
      request<T.RequestOut[]>("GET", `/requests${query(params)}`, undefined, o),
    create: (body: T.RequestCreate) => request<T.RequestOut>("POST", "/requests", body),
    decide: (id: string, body: T.RequestDecision) =>
      request<T.RequestOut>("POST", `/requests/${id}/decision`, body),
    start: (id: string) => request<T.ProjectOut>("POST", `/requests/${id}/start`),
  },

  pipeline: {
    produce: (storyboardId: string, body: T.ProduceRequest) =>
      request<T.ProductionOut>("POST", `/storyboards/${storyboardId}/produce`, body),
    render: (productionId: string, body: T.RenderRequest = {}) =>
      request<T.ProductionOut>("POST", `/productions/${productionId}/render`, body),
    takes: (productionId: string, o: Signal = {}) =>
      request<T.SceneTakesOut[]>("GET", `/productions/${productionId}/takes`, undefined, o),
    chooseTakes: (productionId: string, body: T.TakeChoices) =>
      request<T.SceneTakesOut[]>("PUT", `/productions/${productionId}/takes`, body),
    animate: (productionId: string, body: T.AnimateRequest) =>
      request<T.ProductionOut>("POST", `/productions/${productionId}/animate`, body),
  },

  editorial: {
    get: (assetId: string, o: Signal = {}) =>
      request<T.EditorialOut>("GET", `/assets/${assetId}/editorial`, undefined, o),
    update: (assetId: string, body: T.EditorialUpdate) =>
      request<T.EditorialOut>("PUT", `/assets/${assetId}/editorial`, body),
  },

  library: {
    list: (params: { status?: T.LibraryStatus } = {}, o: Signal = {}) =>
      request<T.LibraryItemOut[]>("GET", `/library${query(params)}`, undefined, o),
    add: (file: File, mediaType: string, meta: LibraryMeta) =>
      upload<T.LibraryItemOut>(
        `/library/files/${encodeURIComponent(file.name)}${query({ meta: JSON.stringify(meta) })}`,
        file,
        mediaType,
      ),
    update: (id: string, body: T.LibraryItemUpdate) =>
      request<T.LibraryItemOut>("PATCH", `/library/${id}`, body),
    useInProject: (projectId: string, libraryItemId: string) =>
      request<T.AssetOut>("POST", `/projects/${projectId}/music`, { library_item_id: libraryItemId }),
  },

  characters: {
    list: (params: { channel_id?: string; status?: T.CharacterStatus } = {}, o: Signal = {}) =>
      request<T.CharacterOut[]>("GET", `/characters${query(params)}`, undefined, o),
    create: (body: T.CharacterCreate) => request<T.CharacterOut>("POST", "/characters", body),
    update: (id: string, body: T.CharacterUpdate) =>
      request<T.CharacterOut>("PATCH", `/characters/${id}`, body),
    drawPoses: (id: string, body: T.PoseSheetRequest) =>
      request<T.JobOut>("POST", `/characters/${id}/pose-sheets`, body),
  },

  youtube: {
    status: (o: Signal = {}) => request<T.YouTubeStatusOut>("GET", "/youtube", undefined, o),
    signIn: (channelId: string) =>
      request<T.SignInOut>("POST", `/channels/${channelId}/youtube/sign-in`),
    disconnect: (channelId: string) => request<void>("DELETE", `/channels/${channelId}/youtube`),
  },

  uploads: {
    list: (
      params: { project_id?: string; asset_id?: string; status?: T.UploadStatus; limit?: number } = {},
      o: Signal = {},
    ) => request<T.UploadOut[]>("GET", `/uploads${query(params)}`, undefined, o),
    prepare: (body: T.UploadCreate) => request<T.UploadOut>("POST", "/uploads", body),
    retry: (id: string) => request<T.UploadOut>("POST", `/uploads/${id}/retry`),
    cancel: (id: string) => request<T.UploadOut>("POST", `/uploads/${id}/cancel`),
    check: (id: string) => request<T.UploadOut>("POST", `/uploads/${id}/check`),
  },

  providers: {
    list: (o: Signal = {}) => request<T.ProviderOut[]>("GET", "/providers", undefined, o),
    update: (id: string, body: T.ProviderUpdate) =>
      request<T.ProviderUpdateResult>("PATCH", `/providers/${id}`, body),
  },
  models: (o: Signal = {}) => request<T.ModelOut[]>("GET", "/models", undefined, o),
  workflows: (o: Signal = {}) => request<T.WorkflowOut[]>("GET", "/workflows", undefined, o),
  workers: (o: Signal = {}) => request<T.WorkerOut[]>("GET", "/workers", undefined, o),
  audit: (params: { subject_id?: string; before_id?: number; limit?: number } = {}, o: Signal = {}) =>
    request<T.AuditEventOut[]>("GET", `/audit${query(params)}`, undefined, o),
};
