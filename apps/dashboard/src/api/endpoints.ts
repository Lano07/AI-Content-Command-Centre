/** One typed function per API endpoint the dashboard uses. */

import { query, request } from "./client";
import type * as T from "./types.gen";

type Signal = { signal?: AbortSignal };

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
        limit?: number;
      } = {},
      o: Signal = {},
    ) => request<T.AssetOut[]>("GET", `/assets${query(params)}`, undefined, o),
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
