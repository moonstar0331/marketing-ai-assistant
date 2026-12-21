import { campaignLink, quickLink } from './api';
import type { ExternalStatus } from './external-settings';
import type { AdContext } from './ads-types';
import type { Locator } from './source-viewer';

export type Evidence = {
  revision_id: number; campaign_id: string; version_id: string; block_id: string; unit_key: string;
  filename: string; version: number; edition: string; text: string; locator: Locator; needs_review: boolean; method: string;
  garbled?: boolean;
};
export type Candidate = { id: string; value: string; unit: string; source: Evidence; other_edition: boolean };
export type Fact = {
  field: string; label: string; scope: string; candidates: Candidate[]; confirmed: Candidate | null;
  state: 'unreviewed' | 'needs_review' | 'confirmed'; question: string;
  conflict: boolean; needs_ocr: boolean; requires_identity: boolean;
  review: { reviewer: string; reason: string; created_at: string; value: string; unit: string } | null;
};

export function evidenceLink(source: Evidence, quickTool?: string) {
  const query = new URLSearchParams({
    version: source.version_id, unit: source.unit_key, block: source.block_id, rev: String(source.revision_id),
  });
  if (quickTool) {
    query.set('tool', quickTool);
    return quickLink(source.campaign_id, query);
  }
  return campaignLink(source.campaign_id, query);
}

export type Rules = { limits: Record<string, number>; blocked: string[] };
export type DraftState = 'writing' | 'review_needed' | 'reviewed' | 'exported';
export const draftStates: Record<DraftState, string> = {
  writing: '작성 중', review_needed: '검토 필요', reviewed: '검토 완료', exported: '내보냄',
};
export type Revision = { id: number; version: number; fields: Record<string, string>; rules: Rules; citations: number[]; reused_from: number | null; reason: string };
export type DraftItem = { id: string; channel: string; state: DraftState; fields: Record<string, string>; current_revision_id: number; external_allowed: 0 | 1 };
export type DraftDetail = Omit<DraftItem, 'fields'> & {
  revision: Revision; history: { id: number; version: number; reason: string }[];
  review_on: string | null; review_note: string;
  publications: { id: number; outcome: 'posted' | 'failed'; publication_url: string; occurred_at: string; note: string }[];
  validation: { errors: string[]; warnings: string[]; counts: Record<string, { length: number; limit: number | null }> };
  reuse_origin: { draft_id: string; campaign_id: string; title: string; revision_id: number; version: number } | null;
  ad_context: AdContext | null;
};
export type Template = { name: string; fields: Record<string, string>; limits: Record<string, number>; optional: string[] };
export type Reusable = { id: number; title: string; channel: string; campaign_id: string; draft_id: string; fields: Record<string, string> };
export type ContentIndex = { drafts: DraftItem[]; templates: Record<string, Template>; template_version: number; is_demo: boolean; reusable: Reusable[] };
export type GenerationOptions = { facts: Fact[]; sources: Evidence[]; external: ExternalStatus;
  external_source_ids: number[]; external_memo_allowed: boolean; press_source_ids: number[]; external_press_source_ids: number[] };
export type GenerationProvider = 'local' | 'demo' | 'openai';
export type BannerVariant = { copy: string; citations: number[] };
export type GenerationRun = {
  id: string; draft_id: string | null; base_revision_id: number | null; purpose: 'draft' | 'question'; model: string;
  provider: GenerationProvider;
  followup_questions: string[];
  external_payload_digest: string | null;
  external_dispatched_at?: string | null;
  external_messages?: { role: string; content: string }[];
  status: 'preview' | 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  context: { facts: { id: string; label: string; value: string; unit: string }[]; sources: Evidence[]; related: { channel: string; text: string } | null;
    question: string; channel: string | null;
    conversation?: { question: string; answer: string }[]; revision_feedback?: { from: string; fields: Record<string, string> };
    launch_package?: boolean; external_account_label?: string };
  result: {
    citations: number[]; questions: string[]; fields?: Record<string, string>; answer?: string;
    variants?: BannerVariant[]; variant_notice?: string; applied_variant_index?: number;
  } | null;
  error: string | null; applied_revision_id: number | null; elapsed_ms: number | null;
  usage: { input_tokens: number | null; output_tokens: number | null } | null;
};
