import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute } from '@angular/router';

import { CartPilotApiService } from '../../core/api.service';
import { MatchedDeal, ShoppingAdvice, formatStoreLabel } from '../../core/models';

interface StoreDealsGroup {
  key: string;
  label: string;
  deals: MatchedDeal[];
}

@Component({
  selector: 'app-advisor',
  standalone: true,
  imports: [FormsModule],
  template: `
    <div class="page-container">
      <h1 class="page-title">🧭 Gdzie dziś kupić?</h1>
      <p class="page-subtitle">
        Zapytaj o dowolne produkty lub kliknij podpowiedź — sprawdzę aktualne gazetki i porównam ceny za kg/l.
      </p>

      <div class="card">
        <form (ngSubmit)="ask()" class="search-form">
          <input
            type="text"
            name="question"
            class="input"
            placeholder="np. Gdzie kupię tanie masło i kawę ziarnistą?"
            [(ngModel)]="question"
            [disabled]="loading()"
          />
          <button type="submit" class="btn btn-primary search-btn" [disabled]="loading()">
            @if (loading()) {
              <span class="spinner"></span> Szukam...
            } @else {
              Sprawdź
            }
          </button>
        </form>

        <div class="chip-row quick-prompts">
          @for (prompt of quickPrompts; track prompt) {
            <button
              type="button"
              class="chip"
              [disabled]="loading()"
              (click)="askPreset(prompt)"
            >
              {{ prompt }}
            </button>
          }
        </div>
      </div>

      @if (loading()) {
        <div class="card loading-card">
          <span class="spinner"></span>
          <div>
            <strong>Analizuję aktualne gazetki i Twój profil...</strong>
            <div class="muted">Sprawdzam promocje, gramatury i historię cen (zwykle 5–12 sek.).</div>
          </div>
        </div>
      }

      @if (errorMessage()) {
        <div class="alert alert-error">{{ errorMessage() }}</div>
      }

      @if (advice(); as result) {
        <div class="card summary-card">
          <div class="summary-label">Rekomendacja CartPilot</div>
          <p class="summary-text">{{ result.summary_text }}</p>
          @if (result.recommended_stores.length > 0) {
            <div class="chip-row" style="margin-top: 10px;">
              @for (store of result.recommended_stores; track store) {
                <span class="badge badge-fresh">🏪 {{ storeLabel(store) }}</span>
              }
            </div>
          }
          @if (result.avoided_store_note) {
            <p class="avoided-note">ℹ️ {{ result.avoided_store_note }}</p>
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
      }
    </div>
  `,
  styles: `
    .search-form {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }
    .search-form .input {
      flex: 1 1 240px;
    }
    .search-btn {
      min-width: 120px;
    }
    .quick-prompts {
      margin-top: 12px;
    }
    .loading-card {
      margin-top: 16px;
      display: flex;
      align-items: center;
      gap: 14px;
    }
    .muted {
      font-size: 0.86rem;
      color: var(--text-muted);
    }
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
export class AdvisorComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);
  private readonly route = inject(ActivatedRoute);

  question = '';

  ngOnInit(): void {
    const initialQ = this.route.snapshot.queryParamMap.get('q')?.trim();
    if (initialQ) {
      this.question = initialQ;
      this.ask();
    }
  }
  readonly loading = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly advice = signal<ShoppingAdvice | null>(null);

  readonly quickPrompts = [
    'Gdzie dziś najlepiej pojechać na zakupy?',
    'Gdzie najtańsze masło?',
    'Promocje na kawę ziarnistą',
    'Gdzie tanio kupię nabiał i kurczaka?',
  ];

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

  askPreset(preset: string): void {
    this.question = preset;
    this.ask();
  }

  ask(): void {
    this.loading.set(true);
    this.errorMessage.set(null);

    this.api.askAdvisor(this.question.trim()).subscribe({
      next: (res) => {
        this.advice.set(res);
        this.loading.set(false);
      },
      error: (err: unknown) => {
        this.loading.set(false);
        const msg =
          err instanceof HttpErrorResponse && err.error?.detail
            ? String(err.error.detail)
            : 'Nie udało się pobrać rekomendacji. Spróbuj ponownie za chwilę.';
        this.errorMessage.set(msg);
      },
    });
  }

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
