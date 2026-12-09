import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnDestroy, inject, signal } from '@angular/core';
import { EMPTY, catchError, from, mergeMap, tap } from 'rxjs';

import { CartPilotApiService } from '../../core/api.service';
import { IngestionOutcome } from '../../core/models';

interface UploadCardItem {
  id: number;
  title: string;
  previewUrl: string | null;
  status: 'uploading' | 'done' | 'error';
  outcome: IngestionOutcome | null;
  error: string | null;
  reviewing: boolean;
  reviewDone: boolean;
  reviewMessage: string | null;
}

interface StagedPhoto {
  id: number;
  file: File;
  previewUrl: string;
}

const MAX_COMBINED_FILES = 5;

@Component({
  selector: 'app-upload',
  standalone: true,
  imports: [],
  template: `
    <div class="page-container">
      <h1 class="page-title">📸 Dodaj paragon lub lodówkę</h1>
      <p class="page-subtitle">
        Wrzuć pojedynczy paragon, kilka paragonów naraz (równolegle!) albo połącz 2–5 zdjęć jednego długiego paragonu lub półek lodówki.
      </p>

      <div class="tabs">
        <button
          type="button"
          class="tab-btn"
          [class.tab-active]="mode() === 'separate'"
          (click)="switchMode('separate')"
        >
          🧾 Osobne paragony
        </button>
        <button
          type="button"
          class="tab-btn"
          [class.tab-active]="mode() === 'combined'"
          (click)="switchMode('combined')"
        >
          🧩 1 długi paragon / lodówka
        </button>
      </div>

      @if (mode() === 'separate') {
        <div class="card">
          <div class="upload-actions">
            <label class="btn btn-primary upload-btn">
              📷 Zrób zdjęcie aparatem
              <input
                type="file"
                accept="image/*"
                capture="environment"
                hidden
                (change)="onSeparateFilesSelected($event)"
              />
            </label>
            <label class="btn btn-secondary upload-btn">
              🖼️ Wybierz z galerii (wiele naraz)
              <input
                type="file"
                accept="image/*"
                multiple
                hidden
                (change)="onSeparateFilesSelected($event)"
              />
            </label>
          </div>

          <p class="privacy-note">
            🔒 Możesz zaznaczyć kilka paragonów naraz — każdy analizowany jest równolegle z własną
            weryfikacją sumy. Zdjęcia nigdy nie są zapisywane na dysku.
          </p>
        </div>
      } @else {
        <div class="card">
          <p class="muted" style="margin: 0 0 12px;">
            Dodaj <strong>2–5 zdjęć tego samego długiego paragonu</strong> (np. góra + dół) albo
            <strong>kilka półek jednej lodówki</strong>, a potem kliknij „Przeanalizuj razem”.
          </p>

          <div class="upload-actions">
            <label class="btn btn-secondary upload-btn">
              📷 Dodaj z aparatu
              <input
                type="file"
                accept="image/*"
                capture="environment"
                hidden
                [disabled]="staged().length >= maxCombined"
                (change)="onCombinedFilesAdded($event)"
              />
            </label>
            <label class="btn btn-secondary upload-btn">
              🖼️ Dodaj z galerii
              <input
                type="file"
                accept="image/*"
                multiple
                hidden
                [disabled]="staged().length >= maxCombined"
                (change)="onCombinedFilesAdded($event)"
              />
            </label>
          </div>

          @if (staged().length > 0) {
            <div class="staged-grid">
              @for (item of staged(); track item.id; let idx = $index) {
                <div class="staged-tile">
                  <img [src]="item.previewUrl" [alt]="'Część ' + (idx + 1)" class="staged-img" />
                  <span class="staged-badge">{{ idx + 1 }}</span>
                  <button
                    type="button"
                    class="staged-remove"
                    (click)="removeStaged(item.id)"
                    aria-label="Usuń zdjęcie"
                  >
                    ✕
                  </button>
                </div>
              }
            </div>

            <div class="combined-bar">
              <button
                type="button"
                class="btn btn-primary combined-submit"
                [disabled]="combinedUploading()"
                (click)="submitCombined()"
              >
                @if (combinedUploading()) {
                  <span class="spinner"></span> Analizuję razem...
                } @else {
                  ✨ Przeanalizuj razem ({{ staged().length }} {{ photoWord(staged().length) }})
                }
              </button>
              <button
                type="button"
                class="btn btn-ghost"
                [disabled]="combinedUploading()"
                (click)="clearStaged()"
              >
                Wyczyść
              </button>
            </div>
          }

          @if (stagedError()) {
            <div class="alert alert-error">{{ stagedError() }}</div>
          }
        </div>
      }

      @for (card of cards(); track card.id) {
        <div
          class="card"
          [class.result-ok]="
            card.outcome?.status === 'receipt_confirmed' || card.outcome?.status === 'pantry_saved'
          "
        >
          <div class="card-head">
            <div class="head-left">
              @if (card.previewUrl) {
                <img [src]="card.previewUrl" [alt]="card.title" class="thumb" />
              }
              <div>
                <strong>{{ card.title }}</strong>
                @if (card.status === 'uploading') {
                  <div class="muted">Analizuję zdjęcie (zwykle 5–12 sek.)...</div>
                }
              </div>
            </div>
            @if (card.status === 'uploading') {
              <span class="spinner"></span>
            }
          </div>

          @if (card.status === 'error' && card.error) {
            <div class="alert alert-error">{{ card.error }}</div>
          }

          @if (card.outcome; as res) {
            @if (res.status === 'daily_limit_exceeded') {
              <div class="alert alert-error">
                Osiągnięto dzienny limit zdjęć ({{ res.daily_used }}/{{ res.daily_limit }}). Spróbuj jutro!
              </div>
            } @else if (res.status === 'unsupported') {
              <div class="muted" style="margin-top: 10px;">
                🤔 Nie rozpoznałam paragonu ani lodówki — upewnij się, że zdjęcie jest czytelne.
              </div>
            } @else if (res.status === 'pantry_saved' && res.pantry) {
              <div style="margin-top: 12px;">
                <div class="status-line">🧊 Zapisano stan lodówki / spiżarni</div>
                <p style="margin: 4px 0 10px; font-size: 0.93rem;">{{ res.pantry.summary_note }}</p>
                <div class="chip-row">
                  @for (item of res.pantry.items; track $index) {
                    <span
                      class="badge"
                      [class.badge-fresh]="item.level === 'high' || item.level === 'medium'"
                      [class.badge-warn]="item.level === 'low' || item.level === 'empty'"
                    >
                      {{ levelIcon(item.level) }} {{ item.name }}
                    </span>
                  }
                </div>
              </div>
            } @else if (
              (res.status === 'receipt_confirmed' || res.status === 'receipt_pending_review') &&
              res.receipt
            ) {
              <div class="receipt-header">
                <div>
                  <div class="status-line">
                    @if (res.status === 'receipt_confirmed') {
                      ✅ Paragon zapisany
                    } @else {
                      ⚠️ Paragon wymaga potwierdzenia
                    }
                  </div>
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

                @if (!card.reviewDone && res.receipt_id) {
                  <div class="review-actions">
                    <button
                      type="button"
                      class="btn btn-primary"
                      [disabled]="card.reviewing"
                      (click)="reviewReceipt(card.id, res.receipt_id, 'confirm')"
                    >
                      ✅ Zatwierdź mimo różnicy
                    </button>
                    <button
                      type="button"
                      class="btn btn-secondary"
                      [disabled]="card.reviewing"
                      (click)="reviewReceipt(card.id, res.receipt_id, 'reject')"
                    >
                      ❌ Odrzuć paragon
                    </button>
                  </div>
                } @else if (card.reviewMessage) {
                  <div class="alert alert-success">{{ card.reviewMessage }}</div>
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
            }
          }
        </div>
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
      font-size: 0.88rem;
      color: var(--text-muted);
      cursor: pointer;
    }
    .tab-active {
      background: #ffffff;
      color: var(--text);
      box-shadow: var(--shadow);
    }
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
    .muted {
      font-size: 0.86rem;
      color: var(--text-muted);
    }
    .staged-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(92px, 1fr));
      gap: 10px;
      margin-top: 14px;
    }
    .staged-tile {
      position: relative;
      border-radius: var(--radius-sm);
      overflow: hidden;
      border: 1px solid var(--border);
      aspect-ratio: 3 / 4;
      background: var(--surface-subtle);
    }
    .staged-img {
      width: 100%;
      height: 100%;
      object-fit: cover;
    }
    .staged-badge {
      position: absolute;
      left: 6px;
      top: 6px;
      background: rgba(15, 23, 42, 0.78);
      color: #ffffff;
      font-size: 0.72rem;
      font-weight: 700;
      padding: 2px 6px;
      border-radius: 999px;
    }
    .staged-remove {
      position: absolute;
      right: 4px;
      top: 4px;
      width: 24px;
      height: 24px;
      border: none;
      border-radius: 50%;
      background: rgba(220, 38, 38, 0.9);
      color: #ffffff;
      font-size: 0.75rem;
      cursor: pointer;
    }
    .combined-bar {
      margin-top: 14px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      justify-content: space-between;
    }
    .combined-submit {
      flex: 1 1 220px;
    }
    .card-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .head-left {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .thumb {
      width: 48px;
      height: 48px;
      border-radius: 8px;
      object-fit: cover;
      border: 1px solid var(--border);
      flex-shrink: 0;
    }
    .result-ok {
      border-color: var(--primary-border);
      background: linear-gradient(180deg, #f0fdf4 0%, #ffffff 30%);
    }
    .status-line {
      font-weight: 700;
      font-size: 0.98rem;
    }
    .receipt-header {
      margin-top: 12px;
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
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
  private nextId = 1;

  readonly maxCombined = MAX_COMBINED_FILES;
  readonly mode = signal<'separate' | 'combined'>('separate');
  readonly cards = signal<UploadCardItem[]>([]);
  readonly staged = signal<StagedPhoto[]>([]);
  readonly stagedError = signal<string | null>(null);
  readonly combinedUploading = signal(false);

  ngOnDestroy(): void {
    for (const c of this.cards()) {
      if (c.previewUrl) URL.revokeObjectURL(c.previewUrl);
    }
    for (const s of this.staged()) {
      URL.revokeObjectURL(s.previewUrl);
    }
  }

  switchMode(next: 'separate' | 'combined'): void {
    this.mode.set(next);
    this.stagedError.set(null);
  }

  onSeparateFilesSelected(event: Event): void {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (files.length === 0) {
      return;
    }

    const jobs = files.map((file) => {
      const id = this.nextId++;
      const card: UploadCardItem = {
        id,
        title: file.name || `Zdjęcie #${id}`,
        previewUrl: URL.createObjectURL(file),
        status: 'uploading',
        outcome: null,
        error: null,
        reviewing: false,
        reviewDone: false,
        reviewMessage: null,
      };
      return { file, card };
    });

    this.cards.update((prev) => [...jobs.map((j) => j.card), ...prev]);

    // Process up to 3 independent receipts concurrently for fast progressive UX.
    from(jobs)
      .pipe(
        mergeMap(
          ({ file, card }) =>
            this.api.uploadPhoto(file).pipe(
              tap((res) =>
                this.patchCard(card.id, { status: 'done', outcome: res, error: null }),
              ),
              catchError((err: unknown) => {
                this.patchCard(card.id, {
                  status: 'error',
                  error: this.extractError(err, 'Nie udało się przeanalizować zdjęcia.'),
                });
                return EMPTY;
              }),
            ),
          3,
        ),
      )
      .subscribe();
  }

  onCombinedFilesAdded(event: Event): void {
    const input = event.target as HTMLInputElement;
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (files.length === 0) {
      return;
    }
    this.stagedError.set(null);

    const remaining = MAX_COMBINED_FILES - this.staged().length;
    if (remaining <= 0) {
      this.stagedError.set(`Możesz połączyć maksymalnie ${MAX_COMBINED_FILES} zdjęć naraz.`);
      return;
    }

    const added = files.slice(0, remaining).map((file) => ({
      id: this.nextId++,
      file,
      previewUrl: URL.createObjectURL(file),
    }));
    if (files.length > remaining) {
      this.stagedError.set(`Dodano tylko pierwsze ${remaining} zdjęcia (limit: ${MAX_COMBINED_FILES}).`);
    }
    this.staged.update((prev) => [...prev, ...added]);
  }

  removeStaged(id: number): void {
    const target = this.staged().find((s) => s.id === id);
    if (target) {
      URL.revokeObjectURL(target.previewUrl);
    }
    this.staged.update((prev) => prev.filter((s) => s.id !== id));
    this.stagedError.set(null);
  }

  clearStaged(): void {
    for (const s of this.staged()) {
      URL.revokeObjectURL(s.previewUrl);
    }
    this.staged.set([]);
    this.stagedError.set(null);
  }

  submitCombined(): void {
    const batch = this.staged();
    if (batch.length === 0 || this.combinedUploading()) {
      return;
    }
    const files = batch.map((b) => b.file);
    const previewUrl = URL.createObjectURL(files[0]);
    const cardId = this.nextId++;
    const card: UploadCardItem = {
      id: cardId,
      title: `Połączone zdjęcia (${files.length} ${this.photoWord(files.length)})`,
      previewUrl,
      status: 'uploading',
      outcome: null,
      error: null,
      reviewing: false,
      reviewDone: false,
      reviewMessage: null,
    };

    this.cards.update((prev) => [card, ...prev]);
    this.combinedUploading.set(true);
    this.clearStaged();

    this.api.uploadPhotosCombined(files).subscribe({
      next: (res) => {
        this.combinedUploading.set(false);
        this.patchCard(cardId, { status: 'done', outcome: res, error: null });
      },
      error: (err: unknown) => {
        this.combinedUploading.set(false);
        this.patchCard(cardId, {
          status: 'error',
          error: this.extractError(err, 'Nie udało się przeanalizować połączonych zdjęć.'),
        });
      },
    });
  }

  reviewReceipt(cardId: number, receiptId: string, action: 'confirm' | 'reject'): void {
    this.patchCard(cardId, { reviewing: true, error: null });

    this.api.reviewReceipt(receiptId, action).subscribe({
      next: (res) => {
        this.patchCard(cardId, {
          reviewing: false,
          reviewDone: true,
          reviewMessage:
            res.status === 'confirmed'
              ? '✅ Paragon został zatwierdzony i dodany do historii cen.'
              : '❌ Paragon został odrzucony i usunięty.',
        });
      },
      error: (err: unknown) => {
        this.patchCard(cardId, {
          reviewing: false,
          error: this.extractError(err, 'Nie udało się zapisać decyzji.'),
        });
      },
    });
  }

  photoWord(count: number): string {
    if (count === 1) return 'zdjęcie';
    if (count >= 2 && count <= 4) return 'zdjęcia';
    return 'zdjęć';
  }

  levelIcon(level: 'high' | 'medium' | 'low' | 'empty'): string {
    if (level === 'high') return '🟢';
    if (level === 'medium') return '🔵';
    if (level === 'low') return '🟡';
    return '🔴';
  }

  formatPln(val: string | number): string {
    const num = Number(val);
    return Number.isFinite(num) ? num.toFixed(2).replace('.', ',') : String(val);
  }

  private patchCard(id: number, patch: Partial<UploadCardItem>): void {
    this.cards.update((list) => list.map((c) => (c.id === id ? { ...c, ...patch } : c)));
  }

  private extractError(err: unknown, fallback: string): string {
    if (err instanceof HttpErrorResponse && err.error?.detail) {
      return String(err.error.detail);
    }
    return fallback;
  }
}
