import { HttpErrorResponse } from '@angular/common/http';
import { Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { FormsModule } from '@angular/forms';
import { EMPTY, Subject, catchError, debounceTime, switchMap } from 'rxjs';

import { CartPilotApiService } from '../../core/api.service';
import { AuthService } from '../../core/auth.service';
import { UserProfile, formatStoreLabel } from '../../core/models';
import { PwaInstallService } from '../../core/pwa-install.service';

@Component({
  selector: 'app-profile',
  standalone: true,
  imports: [FormsModule],
  template: `
    <div class="page-container">
      <h1 class="page-title">⚙️ Mój profil i powiadomienia</h1>
      <p class="page-subtitle">
        Ustaw swoje sklepy i stałe produkty — CartPilot dopasuje do nich zarówno odpowiedzi, jak i maile po nowych gazetkach.
      </p>

      @if (loading()) {
        <div class="card loading-row">
          <span class="spinner"></span> Ładuję Twój profil...
        </div>
      } @else {
        @if (profile(); as prof) {
        @if (!pwa.installed()) {
          <div class="card pwa-card">
            <div class="toggle-row">
              <div>
                <h2 class="section-title" style="margin-bottom: 4px;">📲 Zainstaluj jako aplikację</h2>
                @if (pwa.canPromptInstall()) {
                  <p class="muted" style="margin: 0;">
                    Dodaj ikonę CartPilot na ekran główny telefonu — otwiera się na pełnym ekranie jak zwykła aplikacja.
                  </p>
                } @else if (pwa.isIos) {
                  <p class="muted" style="margin: 0;">
                    Na iPhonie kliknij ikonę <strong>Udostępnij</strong> (na dole Safari), a potem
                    <strong>„Do ekranu początkowego”</strong>.
                  </p>
                } @else {
                  <p class="muted" style="margin: 0;">
                    W menu przeglądarki (<code>⋮</code> w prawym górnym rogu Chrome) wybierz
                    <strong>„Zainstaluj aplikację”</strong> lub <strong>„Dodaj do ekranu głównego”</strong>.
                  </p>
                }
              </div>
              @if (pwa.canPromptInstall()) {
                <button type="button" class="btn btn-primary" (click)="pwa.promptInstall()">
                  Zainstaluj
                </button>
              }
            </div>
          </div>
        }

        <div class="card">
          <h2 class="section-title">👋 Jak mamy się do Ciebie zwracać?</h2>
          <p class="muted" style="margin: 0 0 10px;">
            To imię pojawia się w powitaniach w mailach i w nagłówku aplikacji.
          </p>
          <input
            type="text"
            name="displayName"
            class="input"
            maxlength="120"
            placeholder="np. Justyna"
            [(ngModel)]="displayName"
            (ngModelChange)="scheduleSave()"
          />
        </div>

        <div class="card">
          <div class="toggle-row">
            <div>
              <h2 class="section-title" style="margin-bottom: 4px;">📧 Mail po wyjściu nowych gazetek</h2>
              <p class="muted" style="margin: 0;">
                Wyślemy krótkie podsumowanie na <strong>{{ prof.email || 'Twój e-mail' }}</strong> tylko wtedy, gdy pojawią się nowe gazetki z pasującymi promocjami.
              </p>
            </div>
            <label class="switch">
              <input
                type="checkbox"
                [(ngModel)]="emailDigestEnabled"
                (ngModelChange)="scheduleSave()"
              />
              <span class="slider"></span>
            </label>
          </div>
        </div>

        <div class="card">
          <h2 class="section-title">🧺 Twoje stałe produkty</h2>
          <p class="muted" style="margin: 0 0 12px;">
            Produkty, które kupujesz regularnie — szukamy na nie promocji w pierwszej kolejności.
          </p>

          <form (ngSubmit)="addStaple()" class="inline-form">
            <input
              type="text"
              name="newStaple"
              class="input"
              placeholder="np. masło, mleko bez laktozy, kawa ziarnista"
              [(ngModel)]="newStaple"
            />
            <button type="submit" class="btn btn-secondary">Dodaj</button>
          </form>

          @if (stapleProducts.length > 0) {
            <div class="chip-row" style="margin-top: 12px;">
              @for (item of stapleProducts; track item) {
                <span class="chip chip-preferred">
                  {{ item }}
                  <button
                    type="button"
                    class="tag-remove"
                    (click)="removeStaple(item)"
                    aria-label="Usuń produkt"
                  >
                    ×
                  </button>
                </span>
              }
            </div>
          } @else {
            <div class="starter-box">
              <span class="muted">Szybki start — kliknij, żeby dodać:</span>
              <div class="chip-row" style="margin-top: 8px;">
                @for (s of starterStaples; track s) {
                  <button type="button" class="chip" (click)="addStapleDirect(s)">+ {{ s }}</button>
                }
              </div>
            </div>
          }
        </div>

        <div class="card">
          <h2 class="section-title">🏪 Preferowane sklepy</h2>
          <p class="muted" style="margin: 0 0 12px;">Sklepy, do których masz najbliżej lub jeździsz najchętniej.</p>
          <div class="chip-row">
            @for (store of prof.available_stores; track store) {
              <button
                type="button"
                class="chip"
                [class.chip-preferred]="preferredStores.includes(store)"
                (click)="togglePreferred(store)"
              >
                {{ preferredStores.includes(store) ? '✓ ' : '' }}{{ label(store) }}
              </button>
            }
          </div>

          <h2 class="section-title" style="margin-top: 20px;">⛔ Omijane sklepy</h2>
          <p class="muted" style="margin: 0 0 12px;">Tych sieci CartPilot nie będzie Ci polecać.</p>
          <div class="chip-row">
            @for (store of prof.available_stores; track store) {
              <button
                type="button"
                class="chip"
                [class.chip-avoided]="avoidedStores.includes(store)"
                (click)="toggleAvoided(store)"
              >
                {{ avoidedStores.includes(store) ? '✕ ' : '' }}{{ label(store) }}
              </button>
            }
          </div>
        </div>

        @if (multiFormatEntries().length > 0) {
          <div class="card">
            <h2 class="section-title">🏬 Formaty sklepów wieloformatowych</h2>
            <p class="muted" style="margin: 0 0 12px;">
              Wybierz dokładny format, do którego chodzisz (żeby nie dostawać ofert z innego typu sklepu).
            </p>
            @for (entry of multiFormatEntries(); track entry.store) {
              <div class="format-block">
                <div class="format-store">{{ label(entry.store) }}</div>
                <div class="chip-row">
                  @for (fmt of entry.formats; track fmt) {
                    <button
                      type="button"
                      class="chip"
                      [class.chip-preferred]="storeFormats[entry.store] === fmt"
                      (click)="selectStoreFormat(entry.store, fmt)"
                    >
                      {{ label(fmt) }}
                    </button>
                  }
                  <button
                    type="button"
                    class="chip"
                    [class.chip-preferred]="!storeFormats[entry.store] || storeFormats[entry.store] === 'wszystkie'"
                    (click)="selectStoreFormat(entry.store, 'wszystkie')"
                  >
                    Wszystkie
                  </button>
                </div>
              </div>
            }
          </div>
        }

        <div class="card">
          <h2 class="section-title">📌 Dodatkowe zasady i preferencje</h2>
          <p class="muted" style="margin: 0 0 12px;">
            Np. dieta, alergie, preferencje budżetowe (po jednej zasadzie).
          </p>
          <form (ngSubmit)="addRule()" class="inline-form">
            <input
              type="text"
              name="newRule"
              class="input"
              placeholder="np. kupujemy mleko bez laktozy"
              [(ngModel)]="newRule"
            />
            <button type="submit" class="btn btn-secondary">Dodaj</button>
          </form>

          @if (customRules.length > 0) {
            <ul class="rule-list">
              @for (rule of customRules; track rule) {
                <li class="rule-item">
                  <span>{{ rule }}</span>
                  <button type="button" class="btn btn-ghost" (click)="removeRule(rule)">Usuń</button>
                </li>
              }
            </ul>
          }
        </div>

        @if (errorMessage()) {
          <div class="alert alert-error">{{ errorMessage() }}</div>
        }
        }
      }

      @if (saving() || saveMessage()) {
        <div class="autosave-toast" [class.toast-saved]="!saving()">
          @if (saving()) {
            <span class="spinner toast-spinner"></span> Zapisuję...
          } @else {
            {{ saveMessage() }}
          }
        </div>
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
    .toggle-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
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
    .inline-form {
      display: flex;
      gap: 8px;
    }
    .tag-remove {
      border: none;
      background: transparent;
      color: inherit;
      font-size: 1.05rem;
      line-height: 1;
      cursor: pointer;
      padding: 0 2px;
    }
    .starter-box {
      margin-top: 12px;
      padding: 12px;
      background: var(--surface-subtle);
      border-radius: var(--radius-sm);
    }
    .format-block + .format-block {
      margin-top: 14px;
    }
    .format-store {
      font-weight: 600;
      font-size: 0.92rem;
      margin-bottom: 8px;
    }
    .rule-list {
      list-style: none;
      padding: 0;
      margin: 12px 0 0;
    }
    .rule-item {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 8px 0;
      border-bottom: 1px solid #f1f5f9;
      font-size: 0.93rem;
    }
    .rule-item:last-child {
      border-bottom: none;
    }
    .pwa-card {
      background: linear-gradient(135deg, #ecfdf5 0%, #ffffff 75%);
      border-color: var(--primary-border);
    }
    .autosave-toast {
      position: fixed;
      right: 16px;
      bottom: 78px;
      z-index: 30;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 8px 14px;
      border-radius: 999px;
      background: #0f172a;
      color: #ffffff;
      font-size: 0.85rem;
      font-weight: 600;
      box-shadow: 0 6px 20px rgba(15, 23, 42, 0.18);
    }
    .toast-saved {
      background: var(--primary);
    }
    .toast-spinner {
      width: 14px;
      height: 14px;
      border-width: 2px;
      border-color: rgba(255, 255, 255, 0.35);
      border-top-color: #ffffff;
    }
    @media (min-width: 680px) {
      .autosave-toast {
        bottom: 24px;
      }
    }
  `,
})
export class ProfileComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);
  private readonly auth = inject(AuthService);
  readonly pwa = inject(PwaInstallService);
  private readonly destroyRef = inject(DestroyRef);
  private readonly saveTrigger$ = new Subject<void>();
  private clearToastTimer: ReturnType<typeof setTimeout> | null = null;

  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly profile = signal<UserProfile | null>(null);
  readonly saveMessage = signal<string | null>(null);
  readonly errorMessage = signal<string | null>(null);

  displayName = '';
  emailDigestEnabled = false;
  preferredStores: string[] = [];
  avoidedStores: string[] = [];
  stapleProducts: string[] = [];
  customRules: string[] = [];
  storeFormats: Record<string, string> = {};

  newStaple = '';
  newRule = '';

  readonly starterStaples = [
    'masło',
    'mleko',
    'kawa ziarnista',
    'jajka',
    'filet z kurczaka',
    'ser żółty',
  ];

  ngOnInit(): void {
    this.saveTrigger$
      .pipe(
        debounceTime(300),
        switchMap(() => {
          this.saving.set(true);
          this.errorMessage.set(null);
          return this.api.updateProfile(this.buildPayload()).pipe(
            catchError((err: unknown) => {
              this.saving.set(false);
              this.errorMessage.set(this.extractError(err, 'Nie udało się zapisać zmian.'));
              return EMPTY;
            }),
          );
        }),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe((updated) => {
        this.profile.set(updated);
        const currentUser = this.auth.user();
        if (currentUser) {
          this.auth.user.set({
            ...currentUser,
            display_name: updated.display_name,
            email_digest_enabled: updated.email_digest_enabled,
          });
        }
        this.saving.set(false);
        this.showSavedToast();
      });

    this.api.getProfile().subscribe({
      next: (prof) => {
        this.hydrate(prof);
        this.loading.set(false);
      },
      error: (err: unknown) => {
        this.loading.set(false);
        this.errorMessage.set(this.extractError(err, 'Nie udało się wczytać profilu.'));
      },
    });
  }

  scheduleSave(): void {
    if (this.loading()) {
      return;
    }
    this.saveTrigger$.next();
  }

  multiFormatEntries(): Array<{ store: string; formats: string[] }> {
    const prof = this.profile();
    if (!prof) {
      return [];
    }
    return Object.entries(prof.multi_format_stores).map(([store, formats]) => ({
      store,
      formats,
    }));
  }

  label(raw: string): string {
    return formatStoreLabel(raw);
  }

  togglePreferred(store: string): void {
    if (this.preferredStores.includes(store)) {
      this.preferredStores = this.preferredStores.filter((s) => s !== store);
    } else {
      this.preferredStores = [...this.preferredStores, store];
      this.avoidedStores = this.avoidedStores.filter((s) => s !== store);
    }
    this.scheduleSave();
  }

  toggleAvoided(store: string): void {
    if (this.avoidedStores.includes(store)) {
      this.avoidedStores = this.avoidedStores.filter((s) => s !== store);
    } else {
      this.avoidedStores = [...this.avoidedStores, store];
      this.preferredStores = this.preferredStores.filter((s) => s !== store);
    }
    this.scheduleSave();
  }

  selectStoreFormat(store: string, fmt: string): void {
    this.storeFormats = { ...this.storeFormats, [store]: fmt };
    this.scheduleSave();
  }

  addStaple(): void {
    const parts = this.newStaple
      .split(/[,;\n]+/)
      .map((p) => p.trim())
      .filter(Boolean);
    let changed = false;
    for (const item of parts) {
      if (this.appendStaple(item)) {
        changed = true;
      }
    }
    this.newStaple = '';
    if (changed) {
      this.scheduleSave();
    }
  }

  addStapleDirect(item: string): void {
    if (this.appendStaple(item)) {
      this.scheduleSave();
    }
  }

  removeStaple(item: string): void {
    this.stapleProducts = this.stapleProducts.filter((p) => p !== item);
    this.scheduleSave();
  }

  addRule(): void {
    const trimmed = this.newRule.trim();
    if (!trimmed) {
      return;
    }
    if (!this.customRules.includes(trimmed)) {
      this.customRules = [...this.customRules, trimmed];
      this.scheduleSave();
    }
    this.newRule = '';
  }

  removeRule(rule: string): void {
    this.customRules = this.customRules.filter((r) => r !== rule);
    this.scheduleSave();
  }

  private appendStaple(item: string): boolean {
    const exists = this.stapleProducts.some((p) => p.toLowerCase() === item.toLowerCase());
    if (exists) {
      return false;
    }
    this.stapleProducts = [...this.stapleProducts, item];
    return true;
  }

  private buildPayload() {
    const formatRules = Object.entries(this.storeFormats)
      .filter(([, fmt]) => Boolean(fmt))
      .map(([store, fmt]) => `Format sklepu ${store}: ${fmt}`);

    return {
      display_name: this.displayName.trim() || undefined,
      preferred_stores: this.preferredStores,
      avoided_stores: this.avoidedStores,
      staple_products: this.stapleProducts,
      custom_rules: [...this.customRules, ...formatRules],
      email_digest_enabled: this.emailDigestEnabled,
    };
  }

  private showSavedToast(): void {
    this.saveMessage.set('✓ Zapisano');
    if (this.clearToastTimer) {
      clearTimeout(this.clearToastTimer);
    }
    this.clearToastTimer = setTimeout(() => {
      this.saveMessage.set(null);
      this.clearToastTimer = null;
    }, 2000);
  }

  private hydrate(prof: UserProfile): void {
    this.profile.set(prof);
    this.displayName = prof.display_name;
    this.emailDigestEnabled = prof.email_digest_enabled;
    this.preferredStores = [...prof.preferred_stores];
    this.avoidedStores = [...prof.avoided_stores];
    this.stapleProducts = [...prof.staple_products];

    const parsedFormats: Record<string, string> = {};
    const remainingRules: string[] = [];
    for (const rule of prof.custom_rules) {
      const match = /^format sklepu\s+([a-z0-9_]+)\s*:\s*(.+)$/i.exec(rule.trim());
      if (match) {
        parsedFormats[match[1].toLowerCase()] = match[2].trim().toLowerCase();
      } else {
        remainingRules.push(rule);
      }
    }
    this.storeFormats = parsedFormats;
    this.customRules = remainingRules;
  }

  private extractError(err: unknown, fallback: string): string {
    if (err instanceof HttpErrorResponse && err.error?.detail) {
      return String(err.error.detail);
    }
    return fallback;
  }
}
