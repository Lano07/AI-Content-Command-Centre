// Generated from the command centre's API schema by `uv run python -m accc.api.typescript`.
// Do not edit by hand: change the Pydantic schemas, then regenerate.

export interface AnimateRequest {
  scenes?: number[] | null;
  actions?: Record<string, string>;
  seed?: number | null;
}

export type ApprovalAction = "run_generation" | "accept_result" | "delete_project" | "delete_asset" | "upload_private" | "publish_public" | "schedule_publish" | "connect_account" | "enable_trial_provider" | "approve_script" | "approve_storyboard" | "approve_character";

export interface ApprovalDecision {
  decision: "approve" | "reject";
  note?: string;
}

export interface ApprovalOut {
  id: string;
  action: ApprovalAction;
  status: ApprovalStatus;
  subject_type: string;
  subject_id: string;
  project_id: string | null;
  title: string;
  summary: string;
  details: Record<string, unknown>;
  requested_by: string;
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string;
}

export interface ApprovalRuleOut {
  required: boolean;
  locked: boolean;
}

export type ApprovalStatus = "pending" | "approved" | "rejected" | "cancelled";

export type AssetKind = "image" | "audio" | "video" | "subtitle" | "text" | "data";

export interface AssetOut {
  id: string;
  project_id: string;
  job_id: string | null;
  kind: AssetKind;
  role: string;
  status: AssetStatus;
  filename: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  metadata: Record<string, unknown>;
  created_at: string;
  decided_at: string | null;
  content_url: string;
}

export type AssetStatus = "pending_review" | "approved" | "rejected";

export type Audience = "general" | "made_for_kids";

export interface AuditEventOut {
  id: number;
  at: string;
  actor: string;
  action: string;
  subject_type: string;
  subject_id: string;
  details: Record<string, unknown>;
}

/** A character on screen in a scene (Milestone 5). */
export interface CastIn {
  character_id: string;
  pose: string;
  position?: "left" | "centre" | "right";
  enter?: "none" | "slide" | "pop";
  scale?: number;
  flip?: boolean;
}

export interface CastOut {
  character_id: string;
  character: string;
  version: number;
  pose: string;
  position: string;
  enter: string;
  scale: number;
  flip: boolean;
}

export interface CategoryOut {
  id: number;
  name: string;
}

export interface ChannelCreate {
  name: string;
  slug?: string | null;
  kind?: ChannelKind;
  audience?: Audience;
  monetised?: boolean;
  language?: string;
  description?: string;
  profile?: Record<string, unknown>;
}

export type ChannelKind = "entertainment" | "kids" | "clips" | "other";

export interface ChannelOut {
  id: string;
  slug: string;
  name: string;
  kind: ChannelKind;
  audience: Audience;
  monetised: boolean;
  language: string;
  description: string;
  profile: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
}

export interface ChannelUpdate {
  name?: string | null;
  kind?: ChannelKind | null;
  audience?: Audience | null;
  monetised?: boolean | null;
  language?: string | null;
  description?: string | null;
  profile?: Record<string, unknown> | null;
  archived?: boolean | null;
}

export interface CharacterCreate {
  channel_id: string;
  name: string;
  /** What the character looks like */
  description: string;
}

export interface CharacterOut {
  id: string;
  channel_id: string;
  name: string;
  slug: string;
  design_project_id: string;
  status: CharacterStatus;
  created_by: string;
  created_at: string;
  updated_at: string;
  current_version: number | null;
  versions: CharacterVersionOut[];
}

export type CharacterStatus = "active" | "retired";

export interface CharacterUpdate {
  status: CharacterStatus;
}

export interface CharacterVersionCreate {
  description: string;
  personality?: string;
  palette?: Colour[];
  voice?: VoiceProfile;
  relationships?: Relationship[];
  poses: PoseIn[];
  notes?: string;
}

export interface CharacterVersionOut {
  id: string;
  character_id: string;
  version: number;
  description: string;
  personality: string;
  palette: ColourOut[];
  voice: VoiceOut;
  relationships: RelationshipOut[];
  poses: PoseOut[];
  notes: string;
  checks: CheckOut[];
  status: DraftStatus;
  approval_id: string | null;
  created_by: string;
  created_at: string;
  decided_at: string | null;
}

export interface CheckOut {
  code: string;
  severity: CheckSeverity;
  message: string;
  project_id: string | null;
  score: number | null;
}

export type CheckSeverity = "notice" | "warning";

export interface ChecklistItemOut {
  key: string;
  label: string;
  kind: "auto" | "manual";
  state: string;
  detail: string;
  checked_by: string | null;
  checked_at: string | null;
}

export interface Claim {
  text: string;
  source_ids?: string[];
}

export interface ClaimOut {
  text: string;
  source_ids: string[];
}

export interface ClaimRequest {
  worker_id: string;
  providers: string[];
  engines: string[];
  protocol: string;
}

export interface Colour {
  /** In words, for the image model */
  name: string;
  /** For people: #RRGGBB */
  hex: string;
}

export interface ColourOut {
  name: string;
  hex: string;
}

export type CommercialUse = "allowed" | "conditional" | "non_commercial" | "unknown";

export interface CompleteRequest {
  outputs: CompletedOutput[];
  metrics?: Record<string, unknown>;
  log_tail?: string;
}

export interface CompletedOutput {
  filename: string;
  role: string;
  media_type: string;
  sha256: string;
  size: number;
  metadata?: Record<string, unknown>;
}

export type CostClass = "free" | "trial" | "paid" | "unknown";

/** Status of one script or storyboard version. */
export type DraftStatus = "pending_approval" | "approved" | "rejected" | "superseded";

export interface EditorialOut {
  asset_id: string;
  project_id: string;
  items: ChecklistItemOut[];
  synthetic_media: boolean | null;
  notes: string;
  report: Record<string, unknown>;
  complete: boolean;
  missing: string[];
}

export interface EditorialUpdate {
  answers?: Record<string, boolean>;
  synthetic_media?: boolean | null;
  notes?: string | null;
}

export type Execution = "local" | "remote";

export interface FailRequest {
  error: JobErrorIn;
  retryable?: boolean;
  log_tail?: string;
}

export interface Finding {
  severity: "info" | "minor" | "major" | "blocker";
  area: string;
  text: string;
}

export interface HTTPValidationError {
  detail?: ValidationError[];
}

export interface HealthOut {
  status: string;
  version: string;
}

export interface HeartbeatRequest {
  phase: "running" | "uploading";
  progress: number;
  message?: string;
}

export interface HeartbeatResponse {
  lease_expires_at: string;
  cancel_requested: boolean;
}

export type ImageSource = "sdxl" | "placeholder";

/** Which approved files a job may take as input, for one role. */
export interface InputRuleOut {
  role: string;
  media_types: string[];
  min_count: number;
  max_count: number;
}

export type IntegrationStatus = "available" | "planned" | "excluded";

export interface JobCancel {
  reason?: string;
}

export interface JobCreate {
  project_id: string;
  /** Workflow id ('key@version'), or a key to use its newest active version */
  workflow_id: string;
  /** Defaults to the workflow's first provider */
  provider_id?: string | null;
  parameters?: Record<string, unknown>;
  title?: string;
  priority?: number;
  /** Files from earlier jobs, in order (for example the scene images of a video) */
  inputs?: JobInputIn[];
}

export interface JobDetailOut {
  id: string;
  project_id: string;
  workflow_id: string;
  provider_id: string;
  capability: string;
  title: string;
  status: JobStatus;
  priority: number;
  parameters: Record<string, unknown>;
  inputs: JobInputOut[];
  attempt: number;
  max_attempts: number;
  requested_by: string;
  approval_id: string | null;
  policy_reasons: PolicyReasonOut[];
  policy_warnings: PolicyReasonOut[];
  worker_id: string | null;
  lease_expires_at: string | null;
  claimed_at: string | null;
  started_at: string | null;
  heartbeat_at: string | null;
  finished_at: string | null;
  progress: number;
  progress_message: string;
  cancel_requested: boolean;
  cancel_reason: string;
  error_code: string | null;
  error_message: string | null;
  metrics: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  events: JobEventOut[];
  assets: AssetOut[];
  log_tail: string;
}

export interface JobErrorIn {
  code: string;
  message: string;
}

export interface JobEventOut {
  id: number;
  at: string;
  from_status: JobStatus | null;
  to_status: JobStatus;
  actor: string;
  message: string;
  data: Record<string, unknown>;
}

export interface JobInputIn {
  /** An input role of the workflow */
  role: string;
  /** An approved file of the project */
  asset_id: string;
}

export interface JobInputOut {
  role: string;
  asset_id: string;
}

export interface JobManifestOut {
  protocol: string;
  job_id: string;
  attempt: number;
  provider_id: string;
  capability: string;
  lease: LeaseOut;
  workflow: WorkflowRefOut;
  parameters: Record<string, unknown>;
  inputs: ManifestInput[];
  outputs: ManifestOutputRule[];
  limits: LimitsOut;
}

export interface JobOut {
  id: string;
  project_id: string;
  workflow_id: string;
  provider_id: string;
  capability: string;
  title: string;
  status: JobStatus;
  priority: number;
  parameters: Record<string, unknown>;
  inputs: JobInputOut[];
  attempt: number;
  max_attempts: number;
  requested_by: string;
  approval_id: string | null;
  policy_reasons: PolicyReasonOut[];
  policy_warnings: PolicyReasonOut[];
  worker_id: string | null;
  lease_expires_at: string | null;
  claimed_at: string | null;
  started_at: string | null;
  heartbeat_at: string | null;
  finished_at: string | null;
  progress: number;
  progress_message: string;
  cancel_requested: boolean;
  cancel_reason: string;
  error_code: string | null;
  error_message: string | null;
  metrics: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export type JobStatus = "draft" | "awaiting_approval" | "queued" | "waiting_for_provider" | "claimed" | "running" | "uploading_result" | "completed" | "failed" | "cancelled" | "blocked_by_policy";

export interface LeaseOut {
  token: string;
  expires_at: string;
  heartbeat_interval_seconds: number;
}

export interface LibraryItemOut {
  id: string;
  kind: LibraryKind;
  title: string;
  filename: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  licence: string;
  commercial_use: CommercialUse;
  attribution: string;
  source_url: string;
  author: string;
  verified_on: string | null;
  notes: string;
  status: LibraryStatus;
  created_by: string;
  created_at: string;
  content_url: string;
}

export interface LibraryItemUpdate {
  status?: LibraryStatus | null;
  notes?: string | null;
}

export type LibraryKind = "music";

export type LibraryStatus = "active" | "retired";

export interface LimitsOut {
  max_runtime_seconds: number;
  max_output_bytes: number;
}

export interface LoginRequest {
  token: string;
}

/** An input file the worker downloads before running the job. */
export interface ManifestInput {
  role: string;
  asset_id: string;
  filename: string;
  media_type: string;
  size: number;
  sha256: string;
}

export interface ManifestOutputRule {
  role: string;
  media_types: string[];
  min_count: number;
  max_count: number;
}

export interface ModelOut {
  id: string;
  name: string;
  capability: string;
  code_licence: string;
  weights_licence: string;
  commercial_use: CommercialUse;
  licence_url: string;
  source_url: string;
  verified_on: string | null;
  notes: string;
  in_config: boolean;
}

export interface MusicChoice {
  library_item_id: string;
}

export interface OutputRuleOut {
  role: string;
  media_types: string[];
  min_count: number;
  max_count: number;
}

export interface PolicyReasonOut {
  code: string;
  message: string;
}

export interface PoseIn {
  name: string;
  asset_id: string;
}

export interface PoseOut {
  name: string;
  asset_id: string;
  content_url: string;
}

/** Ask SDXL (on Kaggle) to draw the character in a few poses, side by side. */
export interface PoseSheetRequest {
  poses: string[];
  description?: string | null;
  style?: string;
  takes?: number;
  seed?: number | null;
}

export interface ProduceRequest {
  images?: ImageSource | null;
  voice?: string | null;
  speed?: number | null;
  music_asset_id?: string | null;
  moving_scenes?: boolean | null;
}

export interface ProductionOut {
  id: string;
  project_id: string;
  storyboard_id: string;
  status: ProductionStatus;
  image_source: ImageSource;
  settings: Record<string, unknown>;
  narration_job_id: string | null;
  image_job_ids: string[];
  clip_job_ids: string[];
  render_job_id: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  stage: string;
  stage_message: string;
}

export type ProductionStatus = "active" | "superseded";

export interface ProjectCreate {
  channel_id: string;
  title: string;
  format?: ProjectFormat;
  brief?: string;
}

export interface ProjectDetailOut {
  id: string;
  channel_id: string;
  title: string;
  format: ProjectFormat;
  status: ProjectStatus;
  brief: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  channel: ChannelOut;
  jobs: JobOut[];
  assets: AssetOut[];
  approvals: ApprovalOut[];
  requests: RequestOut[];
  sources: SourceOut[];
  scripts: ScriptOut[];
  storyboards: StoryboardOut[];
  productions: ProductionOut[];
}

export type ProjectFormat = "short" | "episode" | "clip" | "other" | "character";

export interface ProjectOut {
  id: string;
  channel_id: string;
  title: string;
  format: ProjectFormat;
  status: ProjectStatus;
  brief: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
}

export type ProjectStatus = "draft" | "in_production" | "in_review" | "approved" | "changes_requested";

export interface ProjectUpdate {
  title?: string | null;
  format?: ProjectFormat | null;
  status?: ProjectStatus | null;
  brief?: string | null;
  archived?: boolean | null;
}

export type ProviderKind = "mock" | "local" | "cloud_notebook" | "hosted_space" | "hosted_api";

export interface ProviderOut {
  id: string;
  name: string;
  kind: ProviderKind;
  execution: Execution;
  transport: TransportKind;
  cost_class: CostClass;
  integration_status: IntegrationStatus;
  enabled: boolean;
  capabilities: string[];
  source: string;
  terms_url: string;
  verified_on: string | null;
  quota_notes: string;
  notes: string;
  in_config: boolean;
  updated_at: string;
  policy: ProviderPolicyOut;
  pending_approval_id: string | null;
}

export interface ProviderPolicyOut {
  can_enable: boolean;
  needs_approval: boolean;
  reasons: PolicyReasonOut[];
}

export interface ProviderUpdate {
  enabled: boolean;
  /** Why (kept in the audit log) */
  note?: string;
}

export interface ProviderUpdateResult {
  provider: ProviderOut;
  /** Set when enabling needs an approval (trial providers) */
  approval_id: string | null;
}

export interface QualityReport {
  summary: string;
  recommendation: "approve" | "fix" | "reject";
  findings?: Finding[];
}

export interface Relationship {
  character_id: string;
  /** For example "best friend" */
  relation: string;
}

export interface RelationshipOut {
  character_id: string;
  relation: string;
}

export interface RenderRequest {
  motion?: ("ken_burns" | "still") | null;
  music_volume_db?: number | null;
  caption_style?: ("pop" | "classic") | null;
  transition?: ("fade" | "dip" | "slide" | "zoom" | "cut") | null;
  grade?: ("cinematic" | "warm" | "cool" | "vivid" | "none") | null;
  whoosh?: boolean | null;
}

export interface RequestCreate {
  channel_id: string;
  title: string;
  brief?: string;
}

export interface RequestDecision {
  decision: "accept" | "decline";
  note?: string;
}

export type RequestKind = "request" | "pitch";

export interface RequestOut {
  id: string;
  channel_id: string;
  kind: RequestKind;
  status: RequestStatus;
  title: string;
  brief: string;
  project_id: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string;
}

export type RequestStatus = "proposed" | "open" | "in_progress" | "done" | "declined";

export type Role = "operator" | "agent" | "worker" | "system";

export interface SceneClipOut {
  asset_id: string;
  picture_asset_id: string | null;
  action: string;
  seconds: number;
  seed: number | null;
  status: string;
  content_url: string;
}

export interface SceneIn {
  narration: string;
  visual: string;
  notes?: string;
  motion?: "auto" | "push_in" | "pull_out" | "pan_left" | "pan_right" | "pan_up" | "pan_down" | "still";
  action?: string;
  speaker?: string | null;
  cast?: CastIn[];
}

export interface SceneOut {
  narration: string;
  visual: string;
  notes: string;
  words: number;
  motion: string;
  action: string;
  speaker: string | null;
  speaker_name: string | null;
  cast: CastOut[];
}

export interface SceneTakesOut {
  scene: number;
  visual: string;
  action: string;
  chosen: string | null;
  takes: TakeOut[];
  chosen_clip: string | null;
  clips: SceneClipOut[];
  clip_on_its_way: boolean;
}

export interface ScriptCreate {
  title: string;
  body: string;
  notes?: string;
  claims?: Claim[];
}

export interface ScriptOut {
  id: string;
  project_id: string;
  version: number;
  title: string;
  body: string;
  notes: string;
  claims: ClaimOut[];
  word_count: number;
  estimated_seconds: number;
  checks: CheckOut[];
  status: DraftStatus;
  approval_id: string | null;
  created_by: string;
  created_at: string;
  decided_at: string | null;
}

export interface SessionOut {
  role: Role;
  /** Send as X-ACCC-CSRF on every change made with the session */
  csrf_token: string | null;
  expires_at: string | null;
}

export interface SignInOut {
  authorization_url: string;
}

export interface SourceCreate {
  url: string;
  title: string;
  publisher?: string;
  accessed_on?: string | null;
  excerpt?: string;
  notes?: string;
}

export interface SourceOut {
  id: string;
  project_id: string;
  url: string;
  title: string;
  publisher: string;
  accessed_on: string;
  excerpt: string;
  notes: string;
  created_by: string;
  created_at: string;
}

export interface StoryboardCreate {
  script_id?: string | null;
  style?: string;
  negative_prompt?: string;
  scenes: SceneIn[];
  notes?: string;
}

export interface StoryboardOut {
  id: string;
  project_id: string;
  script_id: string;
  version: number;
  style: string;
  negative_prompt: string;
  scenes: SceneOut[];
  notes: string;
  checks: CheckOut[];
  status: DraftStatus;
  approval_id: string | null;
  created_by: string;
  created_at: string;
  decided_at: string | null;
}

export interface SystemStatusOut {
  version: string;
  environment: string;
  server_time: string;
  started_at: string;
  database_revision: string | null;
  job_counts: Record<string, number>;
  pending_approvals: number;
  workers_online: number;
  providers_enabled: number;
  approval_policy: Record<string, ApprovalRuleOut>;
  limits: Record<string, unknown>;
}

export interface TakeChoices {
  choices?: Record<string, string>;
  clips?: Record<string, string | null>;
}

export interface TakeOut {
  asset_id: string;
  take: number;
  seed: number | null;
  status: string;
  content_url: string;
}

export type TransportKind = "http_pull" | "folder" | "kaggle_api" | "none";

export interface UploadCreate {
  asset_id: string;
  title: string;
  description?: string;
  tags?: string[];
  category_id?: number;
}

export interface UploadOut {
  id: string;
  project_id: string;
  channel_id: string;
  asset_id: string;
  status: UploadStatus;
  title: string;
  description: string;
  tags: string[];
  category_id: number;
  language: string;
  made_for_kids: boolean;
  synthetic_media: boolean;
  privacy: string;
  youtube_channel_id: string;
  youtube_title: string;
  approval_id: string | null;
  size_bytes: number;
  bytes_sent: number;
  attempts: number;
  next_attempt_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  youtube_video_id: string | null;
  youtube_state: Record<string, string>;
  checked_at: string | null;
  error_code: string | null;
  error_message: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
  /** Where the operator edits the video, and makes it public when ready. */
  studio_url: string | null;
}

export interface UploadResponse {
  filename: string;
  size: number;
  sha256: string;
}

export type UploadStatus = "awaiting_approval" | "queued" | "uploading" | "uploaded" | "failed" | "rejected" | "cancelled";

export interface ValidationError {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}

export interface VoiceOut {
  voice: string;
  speed: number;
}

export interface VoiceProfile {
  voice?: "af_heart" | "af_bella" | "af_nicole" | "af_sarah" | "af_aoede" | "af_kore" | "am_michael" | "am_fenrir" | "am_puck" | "bf_emma" | "bf_isabella" | "bm_george" | "bm_fable" | "bm_lewis";
  speed?: number;
}

export interface WorkerAck {
  job_id: string;
  status: string;
  duplicate: boolean;
  assets: string[];
  approval_id: string | null;
}

export interface WorkerOut {
  id: string;
  providers: string[];
  engines: string[];
  protocol: string;
  first_seen_at: string;
  last_seen_at: string;
  current_job_id: string | null;
  online: boolean;
}

export interface WorkflowOut {
  id: string;
  key: string;
  version: number;
  name: string;
  description: string;
  engine: string;
  capability: string;
  model_id: string | null;
  providers: string[];
  parameters_schema: Record<string, unknown>;
  inputs: InputRuleOut[];
  outputs: OutputRuleOut[];
  limits: Record<string, unknown>;
  checksum: string;
  source_path: string;
  status: WorkflowStatus;
  created_at: string;
}

export interface WorkflowRefOut {
  id: string;
  key: string;
  version: number;
  engine: string;
  checksum: string;
  engine_config: Record<string, unknown>;
}

export type WorkflowStatus = "active" | "deprecated" | "blocked";

export interface YouTubeAccountOut {
  channel_id: string;
  youtube_channel_id: string;
  youtube_title: string;
  youtube_handle: string;
  status: YouTubeAccountStatus;
  status_message: string;
  connected_by: string;
  connected_at: string;
  last_used_at: string | null;
}

export type YouTubeAccountStatus = "connected" | "reconnect_needed";

/** Is YouTube set up, and which channels are connected (never any token). */
export interface YouTubeStatusOut {
  configured: boolean;
  redirect_uri: string;
  scopes: string[];
  categories: CategoryOut[];
  accounts: YouTubeAccountOut[];
}
