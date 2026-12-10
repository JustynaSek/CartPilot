import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { CartPilotApiService } from '../../core/api.service';
import { AuthService } from '../../core/auth.service';
import { UserProfile, formatStoreLabel } from '../../core/models';

export const ONBOARDING_STORAGE_KEY = 'cartpilot_onboarding_done';

@Component({
  selector: 'app-onboarding',
  standalone: true,
  imports: [FormsModule],
  template: `
    <div class="wizard-wrap">
      <div class="card wizard-card">
        <div class="wizard-top">
          <span class="step-pill">Krok {{ step() }} z 3</span>
          <button type="button" class="btn btn-ghost skip-btn" (click)="skip()">
            Pomiń
          </button>
        </div>

        <div class="progress-track">
          <div class="progress-fill" [style.width.%]="(step() / 3) * 100"></div>
        </div>

        @if (loading()) {
          <div class="loading-row" style="padding: 24px 0;">
            <span class="spinner"></span> Przygotowuję Twój start...
          </div>
        } @else {
          @if (step() === 1) {
            <div class="step-body">
              <div class="hero-emoji">🛒</div>
              <h1 class="wizard-title">Witaj w CartPilot!</h1>
              <p class="wizard-desc">
                Codziennie sprawdzamy gazetki z {{ availableStores().length || 9 }} sklepów za Ciebie i podpowiadamy,
                <strong>gdzie i po co opłaca się dziś pojechać</strong> — bez przeklikiwania setek stron.
              </p>

              <div class="mini-benefits">
                <div>🧭 <strong>Gdzie najtaniej</strong> — ceny za kg/l i prawdziwe okazje</div>
                <div>📝 <strong>Co się kończy</strong> — szybka lista priorytetów</div>
                <div>📧 <strong>Gotowy mail</strong> — gdy wyjdą nowe gazetki</div>
              </div>

              <label class="field-label" for="onb-name">Jak masz na imię?</label>
              <input
                id="onb-name"
                type="text"
                name="displayName"
                class="input"
                maxlength="120"
                placeholder="np. Basia, Marek, Justyna"
                [(ngModel)]="displayName"
                (keydown.enter)="nextStep()"
              />
              <p class="hint">Użyjemy go w powitaniach w aplikacji i w mailach z promocjami.</p>

              <div class="wizard-footer">
                <button type="button" class="btn btn-primary full-btn" (click)="nextStep()">
                  Dalej: wybierz sklepy →
                </button>
              </div>
            </div>
          }

          @if (step() === 2) {
            <div class="step-body">
              <h1 class="wizard-title">🏪 W jakich sklepach robisz zakupy?</h1>
              <p class="wizard-desc">
                Kliknij sieci, do których masz najbliżej. Pokażemy Ci promocje przede wszystkim z nich.
              </p>

              <div class="store-grid">
                @for (store of availableStores(); track store) {
                  <button
                    type="button"
                    class="store-tile"
                    [class.store-selected]="preferredStores.includes(store)"
                    (click)="toggleStore(store)"
                  >
                    <span class="store-check">{{ preferredStores.includes(store) ? '✓' : '+' }}</span>
                    <span>{{ label(store) }}</span>
                  </button>
                }
              </div>

              @for (entry of selectedMultiFormatStores(); track entry.store) {
                <div class="format-box">
                  <div class="format-label">
                    Do jakiej sieci <strong>{{ label(entry.store) }}</strong> chodzisz?
                  </div>
                  <div class="chip-row">
                    @for (fmt of entry.formats; track fmt) {
                      <button
                        type="button"
                        class="chip"
                        [class.chip-preferred]="storeFormats[entry.store] === fmt"
                        (click)="selectFormat(entry.store, fmt)"
                      >
                        {{ label(fmt) }}
                      </button>
                    }
                    <button
                      type="button"
                      class="chip"
                      [class.chip-preferred]="
                        !storeFormats[entry.store] || storeFormats[entry.store] === 'wszystkie'
                      "
                      (click)="selectFormat(entry.store, 'wszystkie')"
                    >
                      Wszystkie
                    </button>
                  </div>
                </div>
              }

              <div class="wizard-footer two-btns">
                <button type="button" class="btn btn-secondary" (click)="prevStep()">← Wstecz</button>
                <button type="button" class="btn btn-primary" (click)="nextStep()">
                  Dalej: ulubione produkty →
                </button>
              </div>
            </div>
          }

          @if (step() === 3) {
            <div class="step-body">
              <h1 class="wizard-title">🧺 Co kupujesz najczęściej?</h1>
              <p class="wizard-desc">
                Kliknij kilka produktów — dzięki temu już pierwszy mail i wyszukiwanie będą dopasowane do Ciebie.
              </p>

              <div class="chip-row" style="margin-bottom: 12px;">
                @for (item of suggestedStaples; track item) {
                  <button
                    type="button"
                    class="chip"
                    [class.chip-preferred]="isStapleSelected(item)"
                    (click)="toggleStaple(item)"
                  >
                    {{ isStapleSelected(item) ? '✓ ' : '+ ' }}{{ item }}
                  </button>
                }
              </div>

              <form (ngSubmit)="addCustomStaple()" class="inline-form">
                <input
                  type="text"
                  name="customStaple"
                  class="input"
                  placeholder="Dopisz własny produkt, np. jogurt grecki..."
                  [(ngModel)]="customStaple"
                />
                <button type="submit" class="btn btn-secondary">Dodaj</button>
              </form>

              @if (customAddedStaples().length > 0) {
                <div class="chip-row" style="margin-top: 10px;">
                  @for (extra of customAddedStaples(); track extra) {
                    <span class="chip chip-preferred">
                      ✓ {{ extra }}
                      <button
                        type="button"
                        class="tag-remove"
                        (click)="toggleStaple(extra)"
                        aria-label="Usuń"
                      >
                        ×
                      </button>
                    </span>
                  }
                </div>
              }

              <div class="mail-card">
                <div class="toggle-row">
                  <div>
                    <strong>📧 Mail po wyjściu nowych gazetek</strong>
                    <div class="hint" style="margin: 2px 0 0;">
                      Wyślemy gotowe podsumowanie okazji na Twój e-mail (zero spamu, możesz wyłączyć w Profilu).
                    </div>
                  </div>
                  <label class="switch">
                    <input type="checkbox" [(ngModel)]="emailDigestEnabled" />
                    <span class="slider"></span>
                  </label>
                </div>
              </div>

              @if (errorMessage()) {
                <div class="alert alert-error">{{ errorMessage() }}</div>
              }

              <div class="wizard-footer two-btns">
                <button
                  type="button"
                  class="btn btn-secondary"
                  [disabled]="saving()"
                  (click)="prevStep()"
                >
                  ← Wstecz
                </button>
                <button
                  type="button"
                  class="btn btn-primary"
                  [disabled]="saving()"
                  (click)="finish()"
                >
                  @if (saving()) {
                    <span class="spinner"></span> Zapisuję...
                  } @else {
                    🧭 Gotowe! Pokaż okazje
                  }
                </button>
              </div>
            </div>
          }
        }
      </div>
    </div>
  `,
  styles: `
    .wizard-wrap {
      max-width: 600px;
      margin: 0 auto;
      padding: 20px 16px 92px;
    }
    .wizard-card {
      padding: 24px 20px;
    }
    .wizard-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      margin-bottom: 10px;
    }
    .step-pill {
      font-size: 0.82rem;
      font-weight: 700;
      color: var(--primary-hover);
      background: var(--primary-soft);
      padding: 4px 10px;
      border-radius: 999px;
    }
    .skip-btn {
      font-size: 0.86rem;
    }
    .progress-track {
      height: 6px;
      background: var(--surface-subtle);
      border-radius: 999px;
      overflow: hidden;
      margin-bottom: 20px;
    }
    .progress-fill {
      height: 100%;
      background: var(--primary);
      border-radius: 999px;
      transition: width 0.25s ease;
    }
    .loading-row {
      display: flex;
      align-items: center;
      gap: 12px;
    }
    .hero-emoji {
      font-size: 2.3rem;
      line-height: 1;
      margin-bottom: 8px;
    }
    .wizard-title {
      margin: 0 0 8px;
      font-size: 1.4rem;
      font-weight: 800;
    }
    .wizard-desc {
      margin: 0 0 16px;
      font-size: 0.95rem;
      color: var(--text-muted);
    }
    .mini-benefits {
      display: flex;
      flex-direction: column;
      gap: 8px;
      padding: 12px 14px;
      background: var(--surface-subtle);
      border-radius: var(--radius-sm);
      margin-bottom: 18px;
      font-size: 0.9rem;
    }
    .field-label {
      display: block;
      font-weight: 600;
      font-size: 0.92rem;
      margin-bottom: 6px;
    }
    .hint {
      font-size: 0.83rem;
      color: var(--text-muted);
      margin: 6px 0 0;
    }
    .store-grid {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 10px;
    }
    .store-tile {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 13px 12px;
      border-radius: var(--radius-sm);
      border: 1.5px solid var(--border);
      background: #ffffff;
      color: var(--text);
      font-weight: 600;
      font-size: 0.94rem;
      cursor: pointer;
      text-align: left;
      transition: all 0.15s ease;
    }
    .store-tile:hover {
      border-color: #cbd5e1;
      background: var(--surface-subtle);
    }
    .store-selected {
      background: var(--primary-soft);
      border-color: var(--primary);
      color: var(--primary-hover);
    }
    .store-check {
      width: 22px;
      height: 22px;
      border-radius: 50%;
      background: var(--surface-subtle);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 0.85rem;
      flex-shrink: 0;
    }
    .store-selected .store-check {
      background: var(--primary);
      color: #ffffff;
    }
    .format-box {
      margin-top: 14px;
      padding: 12px;
      border-radius: var(--radius-sm);
      background: var(--surface-subtle);
    }
    .format-label {
      font-size: 0.88rem;
      margin-bottom: 8px;
    }
    .inline-form {
      display: flex;
      gap: 8px;
    }
    .tag-remove {
      border: none;
      background: transparent;
      color: inherit;
      font-size: 1rem;
      cursor: pointer;
      padding: 0 2px;
    }
    .mail-card {
      margin-top: 16px;
      padding: 14px;
      border-radius: var(--radius-sm);
      background: var(--primary-soft);
      border: 1px solid var(--primary-border);
    }
    .toggle-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
    }
    .switch {
      position: relative;
      display: inline-block;
      width: 48px;
      height: 28px;
      flex-shrink: 0;
    }
    .switch input {
      opacity: 0;
      width: 0;
      height: 0;
    }
    .slider {
      position: absolute;
      inset: 0;
      background: #cbd5e1;
      border-radius: 999px;
      cursor: pointer;
      transition: background 0.2s;
    }
    .slider::before {
      content: '';
      position: absolute;
      width: 22px;
      height: 22px;
      left: 3px;
      top: 3px;
      background: #ffffff;
      border-radius: 50%;
      transition: transform 0.2s;
    }
    .switch input:checked + .slider {
      background: var(--primary);
    }
    .switch input:checked + .slider::before {
      transform: translateX(20px);
    }
    .wizard-footer {
      margin-top: 22px;
    }
    .full-btn {
      width: 100%;
    }
    .two-btns {
      display: flex;
      justify-content: space-between;
      gap: 10px;
    }
    .two-btns .btn-primary {
      flex: 1;
    }
  `,
})
export class OnboardingComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  readonly step = signal<1 | 2 | 3>(1);
  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly availableStores = signal<string[]>([
    'lidl',
    'biedronka',
    'kaufland',
    'aldi',
    'dino',
    'stokrotka',
    'delikatesy_centrum',
  ]);
  readonly multiFormatMap = signal<Record<string, string[]>>({});

  displayName = '';
  preferredStores: string[] = [];
  stapleProducts: string[] = [];
  storeFormats: Record<string, string> = {};
  existingOtherRules: string[] = [];
  emailDigestEnabled = true;
  customStaple = '';

  readonly suggestedStaples = [
    'masło',
    'mleko',
    'mleko bez laktozy',
    'kawa ziarnista',
    'jajka',
    'ser żółty',
    'chleb',
    'jabłka',
    'banany',
    'pomidory',
    'filet z kurczaka',
    'łosoś',
    'oliwa',
    'kapsułki do zmywarki',
  ];

  ngOnInit(): void {
    this.api.getProfile().subscribe({
      next: (prof) => {
        this.hydrate(prof);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
      },
    });
  }

  label(raw: string): string {
    return formatStoreLabel(raw);
  }

  nextStep(): void {
    if (this.step() === 1) this.step.set(2);
    else if (this.step() === 2) this.step.set(3);
  }

  prevStep(): void {
    if (this.step() === 3) this.step.set(2);
    else if (this.step() === 2) this.step.set(1);
  }

  toggleStore(store: string): void {
    if (this.preferredStores.includes(store)) {
      this.preferredStores = this.preferredStores.filter((s) => s !== store);
    } else {
      this.preferredStores = [...this.preferredStores, store];
    }
  }

  selectedMultiFormatStores(): Array<{ store: string; formats: string[] }> {
    const map = this.multiFormatMap();
    return this.preferredStores
      .filter((store) => Boolean(map[store]?.length))
      .map((store) => ({ store, formats: map[store] }));
  }

  selectFormat(store: string, fmt: string): void {
    this.storeFormats = { ...this.storeFormats, [store]: fmt };
  }

  isStapleSelected(item: string): boolean {
    const target = item.toLowerCase();
    return this.stapleProducts.some((p) => p.toLowerCase() === target);
  }

  toggleStaple(item: string): void {
    const target = item.toLowerCase();
    if (this.isStapleSelected(item)) {
      this.stapleProducts = this.stapleProducts.filter((p) => p.toLowerCase() !== target);
    } else {
      this.stapleProducts = [...this.stapleProducts, item];
    }
  }

  addCustomStaple(): void {
    const parts = this.customStaple
      .split(/[,;\n]+/)
      .map((p) => p.trim())
      .filter(Boolean);
    for (const part of parts) {
      if (!this.isStapleSelected(part)) {
        this.stapleProducts = [...this.stapleProducts, part];
      }
    }
    this.customStaple = '';
  }

  customAddedStaples(): string[] {
    const preset = new Set(this.suggestedStaples.map((s) => s.toLowerCase()));
    return this.stapleProducts.filter((p) => !preset.has(p.toLowerCase()));
  }

  skip(): void {
    this.markDone();
    void this.router.navigate(['/advisor']);
  }

  finish(): void {
    this.saving.set(true);
    this.errorMessage.set(null);

    const formatRules = Object.entries(this.storeFormats)
      .filter(([, fmt]) => Boolean(fmt))
      .map(([store, fmt]) => `Format sklepu ${store}: ${fmt}`);

    this.api
      .updateProfile({
        display_name: this.displayName.trim() || undefined,
        preferred_stores: this.preferredStores,
        staple_products: this.stapleProducts,
        custom_rules: [...this.existingOtherRules, ...formatRules],
        email_digest_enabled: this.emailDigestEnabled,
      })
      .subscribe({
        next: (updated) => {
          const currentUser = this.auth.user();
          if (currentUser) {
            this.auth.user.set({
              ...currentUser,
              display_name: updated.display_name,
              email_digest_enabled: updated.email_digest_enabled,
            });
          }
          this.markDone();
          this.saving.set(false);
          void this.router.navigate(['/advisor'], {
            queryParams: {
              q: 'Gdzie dziś najlepiej pojechać na zakupy na podstawie moich sklepów i stałych produktów?',
            },
          });
        },
        error: (err: unknown) => {
          this.saving.set(false);
          const detail =
            err instanceof HttpErrorResponse && err.error?.detail
              ? String(err.error.detail)
              : 'Nie udało się zapisać ustawień. Spróbuj ponownie.';
          this.errorMessage.set(detail);
        },
      });
  }

  private hydrate(prof: UserProfile): void {
    this.availableStores.set(prof.available_stores);
    this.multiFormatMap.set(prof.multi_format_stores);
    const emailPrefix = prof.email ? prof.email.split('@')[0].toLowerCase() : '';
    const looksLikeEmailPrefix =
      Boolean(emailPrefix) && prof.display_name.trim().toLowerCase() === emailPrefix;
    this.displayName = looksLikeEmailPrefix ? '' : prof.display_name;
    this.preferredStores = [...prof.preferred_stores];
    this.stapleProducts = [...prof.staple_products];
    this.emailDigestEnabled = prof.email_digest_enabled || prof.preferred_stores.length === 0;

    const formats: Record<string, string> = {};
    const other: string[] = [];
    for (const rule of prof.custom_rules) {
      const m = /^format sklepu\s+([a-z0-9_]+)\s*:\s*(.+)$/i.exec(rule.trim());
      if (m) formats[m[1].toLowerCase()] = m[2].trim().toLowerCase();
      else other.push(rule);
    }
    this.storeFormats = formats;
    this.existingOtherRules = other;
  }

  private markDone(): void {
    try {
      localStorage.setItem(ONBOARDING_STORAGE_KEY, '1');
    } catch {
      // Ignore private browsing storage restrictions.
    }
  }
}
