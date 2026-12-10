import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { CartPilotApiService } from '../../core/api.service';
import { InsightsResponse, ShoppingAdvice } from '../../core/models';
import { AdviceResultComponent } from '../../shared/advice-result.component';
import { buildMockShoppingAdvice, isStylePreviewAllowed } from '../../shared/mock-advice';

@Component({
  selector: 'app-shopping-list',
  standalone: true,
  imports: [FormsModule, RouterLink, AdviceResultComponent],
  template: `
    <div class="page-container">
      <h1 class="page-title">📝 Zapasy i cykle zakupowe</h1>
      <p class="page-subtitle">
        Zarządzaj listą „Co się kończy” (priorytet #1 dla AI) i podejrzyj szacowanie zapasów oraz wydatki z paragonów.
      </p>

      <div class="tabs">
        <button
          type="button"
          class="tab-btn"
          [class.tab-active]="activeTab() === 'list'"
          (click)="switchTab('list')"
        >
          📝 Lista „Kończy się” ({{ items().length }})
        </button>
        <button
          type="button"
          class="tab-btn"
          [class.tab-active]="activeTab() === 'insights'"
          (click)="switchTab('insights')"
        >
          📊 Cykle, lodówka i wydatki
        </button>
      </div>

      @if (activeTab() === 'list') {
        @if (loading()) {
          <div class="card loading-row">
            <span class="spinner"></span> Ładuję Twoją listę...
          </div>
        } @else {
          <div class="card">
            <form (ngSubmit)="addFromInput()" class="add-form">
              <input
                type="text"
                name="newItem"
                class="input"
                placeholder="np. kapsułki do zmywarki, oliwa, mąka..."
                [(ngModel)]="newItem"
                [disabled]="saving()"
              />
              <button type="submit" class="btn btn-primary" [disabled]="saving()">Dodaj</button>
            </form>

            @if (items().length > 0) {
              <div class="top-actions-bar">
                <button
                  type="button"
                  class="btn btn-primary check-deals-btn"
                  [disabled]="dealsLoading()"
                  (click)="checkDealsNow()"
                >
                  @if (dealsLoading()) {
                    <span class="spinner"></span> Sprawdzam promocje...
                  } @else {
                    🧭 Sprawdź promocje na tę listę ({{ items().length }})
                  }
                </button>
                @if (showTestButton()) {
                  <button
                    type="button"
                    class="btn btn-secondary"
                    (click)="loadMockDeals()"
                  >
                    🧪 Test (0 zł)
                  </button>
                }
                <button
                  type="button"
                  class="btn btn-ghost"
                  [disabled]="saving()"
                  (click)="clearAll()"
                >
                  Wyczyść
                </button>
              </div>
            } @else {
              <div class="empty-box">
                Lista jest pusta — dopisz wyżej produkt albo kliknij podpowiedź poniżej!
              </div>
            }

            @if (saving()) {
              <div class="saving-hint">Zapisuję zmiany...</div>
            }
            @if (errorMessage()) {
              <div class="alert alert-error">{{ errorMessage() }}</div>
            }
          </div>

          @if (dealsLoading()) {
            <div class="card loading-row">
              <span class="spinner"></span>
              <div>
                <strong>Szukam promocji na Twoją listę...</strong>
                <div class="muted">Sprawdzam aktualne gazetki i porównuję ceny za kg/l.</div>
              </div>
            </div>
          }

          @if (dealsError()) {
            <div class="alert alert-error">{{ dealsError() }}</div>
          }

          @if (dealsAdvice(); as result) {
            <div class="deals-header">
              <span class="muted">Promocje na Twoją listę „Kończy się”:</span>
              <button type="button" class="btn btn-ghost" (click)="clearDeals()">Ukryj ✕</button>
            </div>
            <app-advice-result [advice]="result" />
          }

          @if (items().length > 0) {
            <div class="card">
              <h2 class="section-title" style="margin-bottom: 4px;">
                Do kupienia ({{ items().length }})
              </h2>
              <ul class="check-list" style="margin-top: 4px;">
                @for (item of items(); track item) {
                  <li class="check-item">
                    <button
                      type="button"
                      class="check-btn"
                      [disabled]="saving()"
                      (click)="removeItem(item)"
                      title="Odhacz jako kupione"
                    >
                      <span class="check-circle"></span>
                      <span class="check-label">{{ item }}</span>
                    </button>
                    <button
                      type="button"
                      class="btn btn-ghost remove-btn"
                      [disabled]="saving()"
                      (click)="removeItem(item)"
                      title="Usuń z listy"
                      aria-label="Usuń z listy"
                    >
                      ✕
                    </button>
                  </li>
                }
              </ul>
            </div>
          }

          @if (availableSuggestions().length > 0) {
            <div class="card">
              <h2 class="section-title">🔮 Wykryte z paragonów i lodówki</h2>
              <p class="muted" style="margin: 0 0 10px;">
                Te produkty mogą się kończyć na podstawie Twojej historii — kliknij, żeby dodać na listę:
              </p>
              <div class="chip-row">
                @for (s of availableSuggestions(); track s) {
                  <button type="button" class="chip" [disabled]="saving()" (click)="addItem(s)">
                    + {{ s }}
                  </button>
                }
              </div>
            </div>
          }

          @if (availableStaples().length > 0) {
            <div class="card">
              <h2 class="section-title">🧺 Szybkie dodanie ze stałych produktów</h2>
              <p class="muted" style="margin: 0 0 10px;">
                Kliknij produkt z Twojego profilu, jeśli właśnie się kończy:
              </p>
              <div class="chip-row">
                @for (st of availableStaples(); track st) {
                  <button type="button" class="chip" [disabled]="saving()" (click)="addItem(st)">
                    + {{ st }}
                  </button>
                }
              </div>
            </div>
          }
        }
      } @else {
        @if (insightsLoading()) {
          <div class="card loading-row">
            <span class="spinner"></span> Liczę cykle zakupowe i wydatki...
          </div>
        } @else if (insightsError()) {
          <div class="alert alert-error">{{ insightsError() }}</div>
        } @else {
          @if (insights(); as data) {
            <div class="card">
              <h2 class="section-title">🔮 Szacowanie zapasów (na bazie paragonów)</h2>
              @if (data.restock_candidates.length > 0) {
                <p class="muted" style="margin: 0 0 12px;">
                  Produkty, dla których zbliża się lub minął typowy cykl zakupu:
                </p>
                <div class="cadence-list">
                  @for (c of data.restock_candidates; track c.normalized_name) {
                    <div class="cadence-row">
                      <div class="cadence-top">
                        <div>
                          <strong>{{ c.normalized_name }}</strong>
                          <span class="muted"> · co ~{{ formatNum(c.avg_interval_days) }} dni</span>
                        </div>
                        @if (isOnList(c.normalized_name)) {
                          <span class="badge badge-fresh">✓ Na liście</span>
                        } @else {
                          <button
                            type="button"
                            class="chip"
                            [disabled]="saving()"
                            (click)="addItem(c.normalized_name)"
                          >
                            + Na listę
                          </button>
                        }
                      </div>
                      <div class="bar-track">
                        <div
                          class="bar-fill"
                          [class.bar-urgent]="c.urgency_ratio >= 1"
                          [style.width.%]="clampPercent(c.urgency_ratio * 100)"
                        ></div>
                      </div>
                      <div class="cadence-sub">
                        Ostatni zakup: {{ formatNum(c.days_since_last) }} dni temu ({{ c.purchase_count }}× w historii)
                      </div>
                    </div>
                  }
                </div>
              } @else {
                <div class="empty-box" style="margin-top: 0;">
                  Brak produktów wymagających pilnego uzupełnienia z historii paragonów.
                  <div style="margin-top: 8px;">
                    <a routerLink="/upload" class="link-primary">📸 Dodaj zdjęcia paragonów</a>, aby uruchomić automatyczne cykle!
                  </div>
                </div>
              }
            </div>

            <div class="card">
              <h2 class="section-title">🧊 Ostatni stan lodówki / spiżarni</h2>
              @if (data.latest_pantry; as pantry) {
                <div class="muted" style="margin-bottom: 8px;">
                  Zeskanowano: {{ formatDateTime(pantry.captured_at) }}
                </div>
                @if (pantry.summary_note) {
                  <p style="margin: 0 0 10px; font-size: 0.93rem;">{{ pantry.summary_note }}</p>
                }
                <div class="chip-row">
                  @for (item of pantry.items; track $index) {
                    <span
                      class="badge"
                      [class.badge-fresh]="item.level === 'high' || item.level === 'medium'"
                      [class.badge-warn]="item.level === 'low' || item.level === 'empty'"
                    >
                      {{ levelIcon(item.level) }} {{ item.name }}
                    </span>
                  }
                </div>
              } @else {
                <div class="empty-box" style="margin-top: 0;">
                  Nie dodano jeszcze zdjęcia lodówki ani spiżarni.
                  <div style="margin-top: 8px;">
                    <a routerLink="/upload" class="link-primary">📸 Zrób zdjęcie lodówki</a>
                  </div>
                </div>
              }
            </div>

            @if (data.top_items.length > 0) {
              <div class="card">
                <h2 class="section-title">🔁 Najczęściej kupowane (Top {{ data.top_items.length }})</h2>
                <ul class="simple-list">
                  @for (item of data.top_items; track item.normalized_name) {
                    <li class="simple-row">
                      <span>{{ item.normalized_name }}</span>
                      <span class="muted">
                        <strong>{{ item.purchase_count }}×</strong> · co ~{{ formatNum(item.avg_interval_days) }} dni
                      </span>
                    </li>
                  }
                </ul>
              </div>
            }

            <div class="card">
              <div class="spend-hero">
                <div>
                  <h2 class="section-title" style="margin-bottom: 2px;">💰 Wydatki (ostatnie {{ data.days }} dni)</h2>
                  <div class="muted">Na podstawie zatwierdzonych paragonów</div>
                </div>
                <div class="spend-total">{{ formatPln(data.total_spend_pln) }} zł</div>
              </div>

              @if (data.stores.length > 0) {
                <h3 class="sub-title">Według sklepów</h3>
                <div class="bars-block">
                  @for (st of data.stores; track st.store) {
                    <div class="bar-item">
                      <div class="bar-head">
                        <span><strong>{{ st.label }}</strong> <span class="muted">({{ st.visits }} wizyt)</span></span>
                        <strong>{{ formatPln(st.total_pln) }} zł</strong>
                      </div>
                      <div class="bar-track">
                        <div class="bar-fill" [style.width.%]="sharePercent(st.total_pln, data.total_spend_pln)"></div>
                      </div>
                    </div>
                  }
                </div>
              }

              @if (data.categories.length > 0) {
                <h3 class="sub-title">Według kategorii</h3>
                <div class="bars-block">
                  @for (cat of data.categories; track cat.category) {
                    <div class="bar-item">
                      <div class="bar-head">
                        <span>{{ formatCategory(cat.category) }}</span>
                        <strong>{{ formatPln(cat.total_pln) }} zł</strong>
                      </div>
                      <div class="bar-track">
                        <div class="bar-fill" [style.width.%]="sharePercent(cat.total_pln, data.total_spend_pln)"></div>
                      </div>
                    </div>
                  }
                </div>
              }
            </div>
          }
        }
      }
    </div>
  `,
  styles: `
    .tabs {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 8px;
      margin-bottom: 16px;
      background: var(--surface-subtle);
      padding: 4px;
      border-radius: 12px;
    }
    .tab-btn {
      border: none;
      background: transparent;
      padding: 10px 8px;
      border-radius: 9px;
      font-weight: 600;
      font-size: 0.9rem;
      color: var(--text-muted);
      cursor: pointer;
    }
    .tab-active {
      background: #ffffff;
      color: var(--text);
      box-shadow: var(--shadow);
    }
    .loading-row {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .muted {
      font-size: 0.86rem;
      color: var(--text-muted);
    }
    .add-form {
      display: flex;
      gap: 8px;
    }
    .check-list,
    .simple-list {
      list-style: none;
      margin: 12px 0 0;
      padding: 0;
    }
    .check-item,
    .simple-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 0;
      border-bottom: 1px solid #f1f5f9;
      font-size: 0.94rem;
    }
    .check-item:last-child,
    .simple-row:last-child {
      border-bottom: none;
    }
    .check-btn {
      display: flex;
      align-items: center;
      gap: 10px;
      background: transparent;
      border: none;
      padding: 4px 0;
      cursor: pointer;
      text-align: left;
      color: var(--text);
      flex: 1;
    }
    .check-circle {
      width: 20px;
      height: 20px;
      border-radius: 50%;
      border: 2px solid var(--primary);
      flex-shrink: 0;
    }
    .check-label {
      font-size: 0.98rem;
      font-weight: 500;
    }
    .remove-btn {
      font-size: 0.95rem;
      color: var(--text-muted);
      padding: 4px 8px;
      line-height: 1;
    }
    .remove-btn:hover:not(:disabled) {
      color: var(--danger);
      background: var(--danger-soft);
    }
    .top-actions-bar {
      margin-top: 12px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: space-between;
    }
    .check-deals-btn {
      flex: 1 1 220px;
    }
    .deals-header {
      margin-top: 14px;
      margin-bottom: -10px;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .empty-box {
      margin-top: 14px;
      padding: 16px;
      text-align: center;
      background: var(--surface-subtle);
      border-radius: var(--radius-sm);
      color: var(--text-muted);
      font-size: 0.91rem;
    }
    .link-primary {
      color: var(--primary-hover);
      font-weight: 600;
      text-decoration: none;
    }
    .saving-hint {
      margin-top: 8px;
      font-size: 0.82rem;
      color: var(--text-muted);
    }
    .cadence-list,
    .bars-block {
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .cadence-top,
    .bar-head,
    .spend-hero {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      font-size: 0.93rem;
    }
    .cadence-sub {
      margin-top: 4px;
      font-size: 0.8rem;
      color: var(--text-muted);
    }
    .bar-track {
      height: 8px;
      background: var(--surface-subtle);
      border-radius: 999px;
      overflow: hidden;
      margin-top: 6px;
    }
    .bar-fill {
      height: 100%;
      background: var(--primary);
      border-radius: 999px;
    }
    .bar-urgent {
      background: #d97706;
    }
    .spend-total {
      font-size: 1.45rem;
      font-weight: 800;
      color: var(--primary-hover);
      white-space: nowrap;
    }
    .sub-title {
      margin: 18px 0 8px;
      font-size: 0.9rem;
      color: var(--text-muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
  `,
})
export class ShoppingListComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);
  private readonly route = inject(ActivatedRoute);

  newItem = '';
  readonly activeTab = signal<'list' | 'insights'>('list');
  readonly showTestButton = signal(false);

  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly items = signal<string[]>([]);
  readonly suggested = signal<string[]>([]);
  readonly staples = signal<string[]>([]);
  readonly errorMessage = signal<string | null>(null);

  readonly dealsLoading = signal(false);
  readonly dealsAdvice = signal<ShoppingAdvice | null>(null);
  readonly dealsError = signal<string | null>(null);

  readonly insightsLoading = signal(false);
  readonly insights = signal<InsightsResponse | null>(null);
  readonly insightsError = signal<string | null>(null);

  readonly availableSuggestions = computed(() => {
    const existing = new Set(this.items().map((i) => i.toLowerCase()));
    return this.suggested().filter((s) => !existing.has(s.toLowerCase()));
  });

  readonly availableStaples = computed(() => {
    const existing = new Set(this.items().map((i) => i.toLowerCase()));
    return this.staples().filter((s) => !existing.has(s.toLowerCase()));
  });

  ngOnInit(): void {
    this.showTestButton.set(isStylePreviewAllowed(this.route.snapshot.queryParamMap.get('demo')));
    this.api.getShoppingList().subscribe({
      next: (res) => {
        this.items.set(res.items);
        this.suggested.set(res.suggested_from_history);
        this.staples.set(res.staple_products);
        this.loading.set(false);
      },
      error: (err: unknown) => {
        this.loading.set(false);
        this.errorMessage.set(this.extractError(err, 'Nie udało się wczytać listy.'));
      },
    });
  }

  switchTab(tab: 'list' | 'insights'): void {
    this.activeTab.set(tab);
    if (tab === 'insights' && !this.insights() && !this.insightsLoading()) {
      this.loadInsights();
    }
  }

  loadInsights(): void {
    this.insightsLoading.set(true);
    this.insightsError.set(null);
    this.api.getInsights(30).subscribe({
      next: (data) => {
        this.insights.set(data);
        this.insightsLoading.set(false);
      },
      error: (err: unknown) => {
        this.insightsLoading.set(false);
        this.insightsError.set(this.extractError(err, 'Nie udało się pobrać statystyk.'));
      },
    });
  }

  isOnList(name: string): boolean {
    const target = name.trim().toLowerCase();
    return this.items().some((i) => i.trim().toLowerCase() === target);
  }

  addFromInput(): void {
    const parts = this.newItem
      .split(/[,;\n]+/)
      .map((p) => p.trim())
      .filter(Boolean);
    if (parts.length === 0) {
      return;
    }
    const nextList = [...this.items()];
    for (const part of parts) {
      if (!nextList.some((x) => x.toLowerCase() === part.toLowerCase())) {
        nextList.push(part);
      }
    }
    this.newItem = '';
    this.persist(nextList);
  }

  addItem(name: string): void {
    if (this.isOnList(name)) {
      return;
    }
    this.persist([...this.items(), name]);
  }

  removeItem(name: string): void {
    this.persist(this.items().filter((x) => x !== name));
  }

  clearAll(): void {
    this.persist([]);
  }

  checkDealsNow(): void {
    const list = this.items();
    if (list.length === 0) {
      return;
    }
    const q = `Kończą mi się w domu: ${list.join(', ')}. Gdzie najlepiej je teraz kupić?`;
    this.dealsLoading.set(true);
    this.dealsError.set(null);

    this.api.askAdvisor(q).subscribe({
      next: (res) => {
        this.dealsAdvice.set(res);
        this.dealsLoading.set(false);
      },
      error: (err: unknown) => {
        this.dealsLoading.set(false);
        this.dealsError.set(
          this.extractError(err, 'Nie udało się sprawdzić promocji. Spróbuj ponownie.'),
        );
      },
    });
  }

  clearDeals(): void {
    this.dealsAdvice.set(null);
    this.dealsError.set(null);
  }

  loadMockDeals(): void {
    this.dealsError.set(null);
    this.dealsAdvice.set(buildMockShoppingAdvice());
  }

  clampPercent(pct: number): number {
    return Math.max(8, Math.min(100, Math.round(pct)));
  }

  sharePercent(part: string | number, total: string | number): number {
    const p = Number(part);
    const t = Number(total);
    if (!Number.isFinite(p) || !Number.isFinite(t) || t <= 0) {
      return 0;
    }
    return this.clampPercent((p / t) * 100);
  }

  formatNum(val: number): string {
    return val.toFixed(1).replace('.', ',');
  }

  formatPln(val: string | number): string {
    const num = Number(val);
    return Number.isFinite(num) ? num.toFixed(2).replace('.', ',') : String(val);
  }

  formatDateTime(iso: string): string {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) {
      return iso;
    }
    return dt.toLocaleDateString('pl-PL', {
      day: '2-digit',
      month: '2-digit',
      year: 'numeric',
    });
  }

  formatCategory(cat: string): string {
    return cat.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());
  }

  levelIcon(level: 'high' | 'medium' | 'low' | 'empty'): string {
    if (level === 'high') return '🟢';
    if (level === 'medium') return '🔵';
    if (level === 'low') return '🟡';
    return '🔴';
  }

  private persist(nextItems: string[]): void {
    const previous = this.items();
    this.items.set(nextItems);
    this.saving.set(true);
    this.errorMessage.set(null);

    this.api.updateShoppingList(nextItems).subscribe({
      next: (res) => {
        this.items.set(res.items);
        this.suggested.set(res.suggested_from_history);
        this.staples.set(res.staple_products);
        this.saving.set(false);
      },
      error: (err: unknown) => {
        this.items.set(previous);
        this.saving.set(false);
        this.errorMessage.set(this.extractError(err, 'Nie udało się zapisać listy.'));
      },
    });
  }

  private extractError(err: unknown, fallback: string): string {
    if (err instanceof HttpErrorResponse && err.error?.detail) {
      return String(err.error.detail);
    }
    return fallback;
  }
}
