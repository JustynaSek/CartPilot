import { Component, computed, input } from '@angular/core';

import { MatchedDeal, ShoppingAdvice, formatStoreLabel } from '../core/models';

interface StoreDealsGroup {
  key: string;
  label: string;
  deals: MatchedDeal[];
}

@Component({
  selector: 'app-advice-result',
  standalone: true,
  imports: [],
  template: `
    <div class="card summary-card">
      <div class="summary-label">Rekomendacja CartPilot</div>
      <p class="summary-text">{{ advice().summary_text }}</p>
      @if (advice().recommended_stores.length > 0) {
        <div class="chip-row" style="margin-top: 10px;">
          @for (store of advice().recommended_stores; track store) {
            <span class="badge badge-fresh">🏪 {{ storeLabel(store) }}</span>
          }
        </div>
      }
      @if (advice().avoided_store_note) {
        <p class="avoided-note">ℹ️ {{ advice().avoided_store_note }}</p>
      }
    </div>

    @for (group of groupedDeals(); track group.key) {
      <div class="card">
        <div class="store-header">🏪 {{ group.label }}</div>
        <ul class="deal-list">
          @for (deal of group.deals; track $index) {
            <li class="deal-item">
              <div class="deal-top">
                <div class="deal-name">
                  @if (isUpcoming(deal)) {
                    <span class="badge badge-warn">WKRÓTCE</span>
                  }
                  <strong>{{ deal.product_name }}</strong>
                </div>
                @if (deal.promo_price !== null) {
                  <div class="deal-price-box">
                    <span class="deal-price">{{ formatPrice(deal.promo_price) }} zł</span>
                    @if (deal.unit_price_text) {
                      <span class="deal-unit">{{ deal.unit_price_text }}</span>
                    }
                  </div>
                }
              </div>
              <div class="deal-meta">
                @if (formatDateRange(deal); as range) {
                  <span>📅 {{ range }}</span>
                }
                @if (deal.conditions) {
                  <span>· {{ deal.conditions }}</span>
                }
              </div>
              @if (deal.comparison_note) {
                <div class="deal-note">{{ deal.comparison_note }}</div>
              }
            </li>
          }
        </ul>
      </div>
    }
  `,
  styles: `
    .summary-card {
      margin-top: 16px;
      background: linear-gradient(135deg, #ecfdf5 0%, #ffffff 70%);
      border-color: var(--primary-border);
    }
    .summary-label {
      font-size: 0.78rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--primary-hover);
      margin-bottom: 6px;
    }
    .summary-text {
      margin: 0;
      font-size: 1.03rem;
      font-weight: 500;
    }
    .avoided-note {
      margin: 12px 0 0;
      font-size: 0.86rem;
      color: var(--text-muted);
    }
    .store-header {
      font-size: 0.95rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      padding-bottom: 10px;
      border-bottom: 1px solid var(--border);
    }
    .deal-list {
      list-style: none;
      margin: 0;
      padding: 0;
    }
    .deal-item {
      padding: 12px 0;
      border-bottom: 1px solid #f1f5f9;
    }
    .deal-item:last-child {
      border-bottom: none;
      padding-bottom: 0;
    }
    .deal-top {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
    }
    .deal-name {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
      font-size: 0.96rem;
    }
    .deal-price-box {
      text-align: right;
      white-space: nowrap;
    }
    .deal-price {
      display: block;
      font-size: 1.08rem;
      font-weight: 700;
      color: var(--primary-hover);
    }
    .deal-unit {
      display: block;
      font-size: 0.78rem;
      color: var(--text-muted);
    }
    .deal-meta {
      margin-top: 4px;
      font-size: 0.84rem;
      color: var(--text-muted);
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .deal-note {
      margin-top: 5px;
      font-size: 0.86rem;
      font-weight: 500;
    }
  `,
})
export class AdviceResultComponent {
  readonly advice = input.required<ShoppingAdvice>();

  readonly groupedDeals = computed<StoreDealsGroup[]>(() => {
    const current = this.advice();
    if (!current || current.matched_deals.length === 0) {
      return [];
    }
    const map = new Map<string, StoreDealsGroup>();
    for (const deal of current.matched_deals) {
      const key = `${deal.store_name}::${deal.store_format}`;
      const existing = map.get(key);
      if (existing) {
        existing.deals.push(deal);
      } else {
        map.set(key, {
          key,
          label: formatStoreLabel(deal.store_name, deal.store_format),
          deals: [deal],
        });
      }
    }
    return Array.from(map.values());
  });

  storeLabel(storeName: string): string {
    return formatStoreLabel(storeName);
  }

  formatPrice(price: string | number): string {
    const num = Number(price);
    return Number.isFinite(num) ? num.toFixed(2).replace('.', ',') : String(price);
  }

  isUpcoming(deal: MatchedDeal): boolean {
    if (!deal.valid_from) {
      return false;
    }
    const todayIso = new Date().toISOString().slice(0, 10);
    return deal.valid_from > todayIso;
  }

  formatDateRange(deal: MatchedDeal): string | null {
    if (this.isUpcoming(deal) && deal.valid_from) {
      return `od ${this.shortDate(deal.valid_from)}`;
    }
    if (deal.valid_to) {
      return `do ${this.shortDate(deal.valid_to)}`;
    }
    return null;
  }

  private shortDate(iso: string): string {
    const parts = iso.split('-');
    return parts.length === 3 ? `${parts[2]}.${parts[1]}` : iso;
  }
}
