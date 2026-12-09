import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { CartPilotApiService } from '../../core/api.service';

@Component({
  selector: 'app-shopping-list',
  standalone: true,
  imports: [FormsModule],
  template: `
    <div class="page-container">
      <h1 class="page-title">📝 Co się kończy?</h1>
      <p class="page-subtitle">
        Wpisz rzeczy, które właśnie kończą się w domu — CartPilot będzie szukał na nie promocji
        <strong>w pierwszej kolejności</strong> w mailach po gazetkach i w zakładce „Gdzie kupić”.
      </p>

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
            <ul class="check-list">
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
                  >
                    Kupione ✓
                  </button>
                </li>
              }
            </ul>

            <div class="actions-bar">
              <button type="button" class="btn btn-primary" (click)="checkDealsNow()">
                🧭 Sprawdź promocje na tę listę
              </button>
              <button
                type="button"
                class="btn btn-ghost"
                [disabled]="saving()"
                (click)="clearAll()"
              >
                Wyczyść listę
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
    </div>
  `,
  styles: `
    .loading-row {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .muted {
      font-size: 0.87rem;
      color: var(--text-muted);
    }
    .add-form {
      display: flex;
      gap: 8px;
    }
    .check-list {
      list-style: none;
      margin: 14px 0 0;
      padding: 0;
    }
    .check-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 0;
      border-bottom: 1px solid #f1f5f9;
    }
    .check-item:last-child {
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
    .check-btn:hover .check-circle {
      background: var(--primary-soft);
    }
    .check-label {
      font-size: 0.98rem;
      font-weight: 500;
    }
    .remove-btn {
      font-size: 0.84rem;
      color: var(--primary-hover);
      white-space: nowrap;
    }
    .actions-bar {
      margin-top: 16px;
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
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
      font-size: 0.92rem;
    }
    .saving-hint {
      margin-top: 8px;
      font-size: 0.82rem;
      color: var(--text-muted);
    }
  `,
})
export class ShoppingListComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);
  private readonly router = inject(Router);

  newItem = '';
  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly items = signal<string[]>([]);
  readonly suggested = signal<string[]>([]);
  readonly staples = signal<string[]>([]);
  readonly errorMessage = signal<string | null>(null);

  readonly availableSuggestions = computed(() => {
    const existing = new Set(this.items().map((i) => i.toLowerCase()));
    return this.suggested().filter((s) => !existing.has(s.toLowerCase()));
  });

  readonly availableStaples = computed(() => {
    const existing = new Set(this.items().map((i) => i.toLowerCase()));
    return this.staples().filter((s) => !existing.has(s.toLowerCase()));
  });

  ngOnInit(): void {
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
    if (this.items().some((x) => x.toLowerCase() === name.toLowerCase())) {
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
    void this.router.navigate(['/advisor'], { queryParams: { q } });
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
