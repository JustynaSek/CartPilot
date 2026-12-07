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
  profile_markdown: string;
  preferred_stores: string[];
  avoided_stores: string[];
  staple_products: string[];
  custom_rules: string[];
  email: string | null;
  email_digest_enabled: boolean;
  available_stores: string[];
  multi_format_stores: Record<string, string[]>;
}

export interface UpdateProfilePayload {
  preferred_stores?: string[];
  avoided_stores?: string[];
  staple_products?: string[];
  custom_rules?: string[];
  profile_markdown?: string;
  email_digest_enabled?: boolean;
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

export function formatStoreLabel(storeName: string, storeFormat = ''): string {
  const base = storeName
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
  if (!storeFormat) {
    return base;
  }
  const fmt = storeFormat
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
  return `${base} ${fmt}`;
}
