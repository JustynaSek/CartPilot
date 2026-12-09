import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnDestroy, inject, signal } from '@angular/core';

import { CartPilotApiService } from '../../core/api.service';
import { IngestionOutcome } from '../../core/models';

@Component({
  selector: 'app-upload',
  standalone: true,
  imports: [],
  template: `
    <div class="page-container">
      <h1 class="page-title">📸 Dodaj paragon lub lodówkę</h1>
      <p class="page-subtitle">
        Zrób zdjęcie paragonu albo otwartej lodówki — AI samo rozpozna typ zdjęcia, wyciągnie ceny
        i zaktualizuje Twoje nawyki oraz bazę porównawczą cen.
      </p>

      <div class="card">
        <div class="upload-actions">
          <label class="btn btn-primary upload-btn">
            📷 Zrób zdjęcie aparatem
            <input
              type="file"
              accept="image/*"
              capture="environment"
              hidden
              [disabled]="uploading()"
              (change)="onFileSelected($event)"
            />
          </label>
          <label class="btn btn-secondary upload-btn">
            🖼️ Wybierz z galerii
            <input
              type="file"
              accept="image/*"
              hidden
              [disabled]="uploading()"
              (change)="onFileSelected($event)"
            />
          </label>
        </div>

        <p class="privacy-note">
          🔒 Prywatność: zdjęcie jest analizowane wyłącznie w pamięci RAM i nigdy nie jest zapisywane
          na dysku ani w bazie danych.
        </p>

        @if (previewUrl(); as url) {
          <div class="preview-box">
            <img [src]="url" alt="Podgląd wybranego zdjęcia" class="preview-img" />
          </div>
        }
      </div>

      @if (uploading()) {
        <div class="card loading-row">
          <span class="spinner"></span>
          <div>
            <strong>Analizuję zdjęcie...</strong>
            <div class="muted">Rozpoznaję paragon lub zawartość lodówki (zwykle 5–15 sek.).</div>
          </div>
        </div>
      }

      @if (errorMessage()) {
        <div class="alert alert-error">{{ errorMessage() }}</div>
      }

      @if (outcome(); as res) {
        @if (res.status === 'daily_limit_exceeded') {
          <div class="alert alert-error">
            Osiągnięto dzienny limit zdjęć ({{ res.daily_used }}/{{ res.daily_limit }}). Spróbuj jutro!
          </div>
        } @else if (res.status === 'unsupported') {
          <div class="card">
            <h2 class="section-title">🤔 Nie rozpoznałam paragonu ani lodówki</h2>
            <p class="muted" style="margin: 0;">
              Upewnij się, że zdjęcie przedstawia czytelny paragon sklepowy, lodówkę, spiżarnię lub zakupy.
            </p>
          </div>
        } @else if (res.status === 'pantry_saved' && res.pantry) {
          <div class="card result-ok">
            <h2 class="section-title">🧊 Zapisano stan lodówki / spiżarni</h2>
            <p style="margin: 0 0 12px;">{{ res.pantry.summary_note }}</p>
            <div class="chip-row">
              @for (item of res.pantry.items; track $index) {
                <span
                  class="badge"
                  [class.badge-fresh]="item.level === 'full'"
                  [class.badge-warn]="item.level !== 'full'"
                >
                  {{ levelIcon(item.level) }} {{ item.name }}
                </span>
              }
            </div>
          </div>
        } @else if ((res.status === 'receipt_confirmed' || res.status === 'receipt_pending_review') && res.receipt) {
          <div class="card" [class.result-ok]="res.status === 'receipt_confirmed'">
            <div class="receipt-header">
              <div>
                <h2 class="section-title" style="margin-bottom: 2px;">
                  @if (res.status === 'receipt_confirmed') {
                    ✅ Paragon zapisany
                  } @else {
                    ⚠️ Paragon wymaga potwierdzenia
                  }
                </h2>
                <div class="muted">
                  🏪 {{ res.receipt.store_name }}
                  @if (res.reflection_used) {
                    · poprawiony w kroku refleksji
                  }
                </div>
              </div>
              <div class="total-badge">{{ formatPln(res.receipt.total_amount) }} zł</div>
            </div>

            @if (res.status === 'receipt_pending_review' && res.validation) {
              <div class="alert alert-error" style="margin-bottom: 12px;">
                Suma pozycji: <strong>{{ formatPln(res.validation.computed_sum) }} zł</strong> vs
                SUMA PLN: <strong>{{ formatPln(res.validation.declared_total) }} zł</strong>.
                @if (res.validation.reflection_feedback) {
                  <div>{{ res.validation.reflection_feedback }}</div>
                }
              </div>

              @if (!reviewDone() && res.receipt_id) {
                <div class="review-actions">
                  <button
                    type="button"
                    class="btn btn-primary"
                    [disabled]="reviewing()"
                    (click)="reviewReceipt(res.receipt_id, 'confirm')"
                  >
                    ✅ Zatwierdź mimo różnicy
                  </button>
                  <button
                    type="button"
                    class="btn btn-secondary"
                    [disabled]="reviewing()"
                    (click)="reviewReceipt(res.receipt_id, 'reject')"
                  >
                    ❌ Odrzuć paragon
                  </button>
                </div>
              } @else if (reviewMessage()) {
                <div class="alert alert-success">{{ reviewMessage() }}</div>
              }
            }

            <ul class="items-list">
              @for (item of res.receipt.items; track $index) {
                <li class="receipt-item">
                  <span>{{ item.normalized_name }}</span>
                  <strong>{{ formatPln(item.total_price) }} zł</strong>
                </li>
              }
            </ul>
          </div>
        }
      }
    </div>
  `,
  styles: `
    .upload-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
    }
    .upload-btn {
      flex: 1 1 200px;
    }
    .privacy-note {
      margin: 12px 0 0;
      font-size: 0.83rem;
      color: var(--text-muted);
    }
    .preview-box {
      margin-top: 14px;
      text-align: center;
    }
    .preview-img {
      max-width: 100%;
      max-height: 260px;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border);
      object-fit: contain;
    }
    .loading-row {
      margin-top: 16px;
      display: flex;
      align-items: center;
      gap: 14px;
    }
    .muted {
      font-size: 0.86rem;
      color: var(--text-muted);
    }
    .result-ok {
      border-color: var(--primary-border);
      background: linear-gradient(180deg, #f0fdf4 0%, #ffffff 35%);
    }
    .receipt-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
      margin-bottom: 12px;
    }
    .total-badge {
      font-size: 1.2rem;
      font-weight: 800;
      color: var(--primary-hover);
      white-space: nowrap;
    }
    .review-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 12px;
    }
    .items-list {
      list-style: none;
      margin: 10px 0 0;
      padding: 0;
      border-top: 1px solid var(--border);
    }
    .receipt-item {
      display: flex;
      justify-content: space-between;
      gap: 10px;
      padding: 7px 0;
      border-bottom: 1px solid #f1f5f9;
      font-size: 0.92rem;
    }
    .receipt-item:last-child {
      border-bottom: none;
    }
  `,
})
export class UploadComponent implements OnDestroy {
  private readonly api = inject(CartPilotApiService);

  readonly uploading = signal(false);
  readonly reviewing = signal(false);
  readonly reviewDone = signal(false);
  readonly reviewMessage = signal<string | null>(null);
  readonly errorMessage = signal<string | null>(null);
  readonly outcome = signal<IngestionOutcome | null>(null);
  readonly previewUrl = signal<string | null>(null);

  ngOnDestroy(): void {
    this.revokePreview();
  }

  onFileSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (!file) {
      return;
    }

    this.revokePreview();
    this.previewUrl.set(URL.createObjectURL(file));
    this.uploading.set(true);
    this.errorMessage.set(null);
    this.outcome.set(null);
    this.reviewDone.set(false);
    this.reviewMessage.set(null);

    this.api.uploadPhoto(file).subscribe({
      next: (res) => {
        this.outcome.set(res);
        this.uploading.set(false);
      },
      error: (err: unknown) => {
        this.uploading.set(false);
        const detail =
          err instanceof HttpErrorResponse && err.error?.detail
            ? String(err.error.detail)
            : 'Nie udało się przeanalizować zdjęcia. Spróbuj ponownie.';
        this.errorMessage.set(detail);
      },
    });
  }

  reviewReceipt(receiptId: string, action: 'confirm' | 'reject'): void {
    this.reviewing.set(true);
    this.errorMessage.set(null);

    this.api.reviewReceipt(receiptId, action).subscribe({
      next: (res) => {
        this.reviewing.set(false);
        this.reviewDone.set(true);
        this.reviewMessage.set(
          res.status === 'confirmed'
            ? '✅ Paragon został zatwierdzony i dodany do historii cen.'
            : '❌ Paragon został odrzucony i usunięty.',
        );
      },
      error: (err: unknown) => {
        this.reviewing.set(false);
        const detail =
          err instanceof HttpErrorResponse && err.error?.detail
            ? String(err.error.detail)
            : 'Nie udało się zapisać decyzji.';
        this.errorMessage.set(detail);
      },
    });
  }

  levelIcon(level: 'full' | 'low' | 'empty'): string {
    if (level === 'full') return '🟢';
    if (level === 'low') return '🟡';
    return '🔴';
  }

  formatPln(val: string | number): string {
    const num = Number(val);
    return Number.isFinite(num) ? num.toFixed(2).replace('.', ',') : String(val);
  }

  private revokePreview(): void {
    const current = this.previewUrl();
    if (current) {
      URL.revokeObjectURL(current);
      this.previewUrl.set(null);
    }
  }
}
