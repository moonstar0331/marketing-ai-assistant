export type Mapping = Record<string, number | null>;
export type AdOptions = {
  sheet?: string | null; encoding?: string | null; delimiter?: string | null; grain?: 'daily' | 'period' | null;
  creative: string; channel: string; account: string; currency: string; timezone: string; conversion_definition: string; mapping?: Mapping | null;
};
export type AdSource = { sha: string; filename: string; size?: number };
export type RowStatus = 'add' | 'update' | 'duplicate' | 'conflict' | 'error';
export type Metrics = { impressions: string | null; clicks: string | null; cost: string | null; conversions: string | null; revenue: string | null };
export type PreviewRow = {
  source_row: number; raw: string[]; status: RowStatus; key: string | null; messages: string[]; previous: Metrics | null;
  values: (Metrics & { start: string; end: string; creative: string; channel: string; account: string; currency: string }) | null;
};
export type AdPreview = {
  file: { sha: string; filename: string; format: 'csv' | 'xlsx'; sheets: string[]; sheet: string | null; encoding: string | null;
    delimiter: string | null; header: string[]; truncated: boolean; known_import: { filename: string; created_at: string } | null };
  profile: { grain: 'daily' | 'period'; creative: string; channel: string; account?: string; currency: string; timezone: string; conversion_definition: string };
  mapping: Mapping; problems: string[]; period: { start: string; end: string } | null;
  counts: Record<RowStatus, number>; total: number; new_overlaps: number; shown: number; rows: PreviewRow[];
  missing: Record<keyof Metrics, number>; update_keys: string[]; fingerprint: string;
};
export type ImportResult = { import_id: string; counts: Record<RowStatus, number>; repeated: boolean };
export type ImportRecord = {
  id: string; filename: string; file_sha: string; format: string; sheet: string | null; created_at: string;
  added: number; updated: number; duplicates: number; conflicts: number; errors: number;
  profile: AdPreview['profile'];
};

export type Summary = {
  rows: number; totals: Record<keyof Metrics, number | null>; missing: Record<keyof Metrics, number>;
  ratios: { ctr: string | null; cpc: string | null; conversion_rate: string | null; roas: string | null };
  reasons: Record<string, string>;
};
export type Source = { import_id: string; filename: string; sha: string; campaign_id: string; rows: number[]; row_ids: number[] };
export type Window = {
  status: 'ok' | 'pending' | 'partial' | 'empty'; note: string; start: string; end: string; units: string; daily_days: number;
  summary: Summary | null; sources: Source[];
};
export type Group = {
  label: string; currency: string; conversion_definition: string; channels: string[]; creatives: string[];
  current: Window; previous: Window; change: Record<string, string>;
};
export type Analysis = {
  group_by: 'creative' | 'channel' | 'edition' | 'all'; scope: 'campaign' | 'book';
  current: { start: string; end: string }; previous: { start: string; end: string }; groups: Group[]; formula: string;
};
export type Weekly = { empty: true } | { empty: false; overall: Analysis; by_creative: Analysis; by_channel: Analysis };

export type Overlap = {
  key: string; creative: string; channel: string; account: string; currency: string; conversion_definition: string; start: string; end: string;
  basis: 'daily' | 'period' | null; state: 'choose' | 'blocked' | 'resolved'; options: ('daily' | 'period')[];
  needs_rows: ('daily' | 'period')[]; kept: number[];
  totals: Partial<Record<'daily' | 'period', Summary>>;
  rows: (Metrics & { id: number; grain: 'daily' | 'period'; start: string; end: string; filename: string; source_row: number })[];
};

export type AdContext = {
  label: string; current: { start: string; end: string }; previous: { start: string | null; end: string | null };
  snapshot: {
    group_by: string; currency: string; conversion_definition: string; scope: string;
    current: { summary: Summary; units: string; daily_days: number };
    previous: { summary: Summary | null; units: string; status: string; note: string };
    change: Record<string, string>;
  };
  sources: Source[]; created_at: string; source_changed: boolean;
};
