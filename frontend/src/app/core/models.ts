export interface RequestCodeResponse {
  message: string;
  expires_at: string;
}

export interface AuthSessionResponse {
  access_token: string;
  token_type: string;
  expires_at: string;
  user_id: string;
  email: string;
  display_name: string;
}

export interface CurrentUser {
  id: string;
  email: string | null;
  display_name: string;
  email_digest_enabled: boolean;
  has_telegram: boolean;
}

export interface UserProfile {
  display_name: string;
  profile_markdown: string;
  preferred_stores: string[];
  avoided_stores: string[];
  staple_products: string[];
  shopping_list: string[];
  custom_rules: string[];
  email: string | null;
  email_digest_enabled: boolean;
  available_stores: string[];
  multi_format_stores: Record<string, string[]>;
}

export interface UpdateProfilePayload {
  display_name?: string;
  preferred_stores?: string[];
  avoided_stores?: string[];
  staple_products?: string[];
  shopping_list?: string[];
  custom_rules?: string[];
  profile_markdown?: string;
  email_digest_enabled?: boolean;
}

export interface ShoppingListResponse {
  items: string[];
  suggested_from_history: string[];
  staple_products: string[];
}

export interface ReceiptItemDto {
  raw_name: string;
  normalized_name: string;
  category: string;
  quantity: string | number;
  unit: string;
  unit_price: string | number | null;
  total_price: string | number;
}

export interface ReceiptExtractionDto {
  store_name: string;
  store_normalized: string;
  purchased_at: string | null;
  total_amount: string | number;
  items: ReceiptItemDto[];
}

export interface ReceiptValidationDto {
  is_valid: boolean;
  computed_sum: string | number;
  declared_total: string | number;
  sum_diff: string | number;
  reflection_feedback: string | null;
}

export interface PantryItemDto {
  name: string;
  category: string;
  level: 'high' | 'medium' | 'low' | 'empty';
}

export interface PantryExtractionDto {
  source_type: 'fridge' | 'pantry' | 'groceries';
  items: PantryItemDto[];
  summary_note: string;
}

export interface IngestionOutcome {
  status:
    | 'daily_limit_exceeded'
    | 'unsupported'
    | 'receipt_confirmed'
    | 'receipt_pending_review'
    | 'pantry_saved';
  receipt_id: string | null;
  receipt: ReceiptExtractionDto | null;
  validation: ReceiptValidationDto | null;
  reflection_used: boolean;
  pantry_snapshot_id: string | null;
  pantry: PantryExtractionDto | null;
  daily_used: number;
  daily_limit: number;
}

export interface ReceiptReviewResponse {
  receipt_id: string;
  status: 'confirmed' | 'rejected';
}

export interface CadenceItemDto {
  normalized_name: string;
  category: string;
  purchase_count: number;
  avg_interval_days: number;
  days_since_last: number;
  urgency_ratio: number;
  last_purchased_at: string;
}

export interface StoreSpendDto {
  store: string;
  label: string;
  visits: number;
  total_pln: string | number;
}

export interface CategorySpendDto {
  category: string;
  total_pln: string | number;
}

export interface PantrySnapshotDto {
  source_type: 'fridge' | 'pantry' | 'groceries';
  captured_at: string;
  summary_note: string;
  items: PantryItemDto[];
}

export interface InsightsResponse {
  days: number;
  total_spend_pln: string | number;
  stores: StoreSpendDto[];
  categories: CategorySpendDto[];
  restock_candidates: CadenceItemDto[];
  top_items: CadenceItemDto[];
  latest_pantry: PantrySnapshotDto | null;
}

export interface MatchedDeal {
  store_name: string;
  store_format: string;
  product_name: string;
  promo_price: string | number | null;
  unit_price_text: string | null;
  conditions: string | null;
  valid_from: string | null;
  valid_to: string | null;
  comparison_note: string | null;
}

export interface ShoppingAdvice {
  summary_text: string;
  highlights?: string[];
  recommended_stores: string[];
  matched_deals: MatchedDeal[];
  avoided_store_note: string | null;
}

export interface FlyerStoreStatus {
  store_name: string;
  label: string;
  active_offers: number;
  latest_valid_to: string | null;
  is_stale: boolean;
}

export interface FlyersStatus {
  stores: FlyerStoreStatus[];
  total_active_offers: number;
  stale_count: number;
}

const STORE_DISPLAY_OVERRIDES: Record<string, string> = {
  zabka: 'Żabka',
  frac: 'FRAC',
};

export function formatStoreLabel(storeName: string, storeFormat = ''): string {
  const normalized = storeName.trim().toLowerCase();
  const base =
    STORE_DISPLAY_OVERRIDES[normalized] ??
    storeName.replace(/_/g, ' ').replace(/\b\w/g, (ch) => ch.toUpperCase());
  if (!storeFormat) {
    return base;
  }
  const fmt = storeFormat
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
  return `${base} ${fmt}`;
}
