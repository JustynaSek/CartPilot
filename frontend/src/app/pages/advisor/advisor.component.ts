import { HttpErrorResponse } from '@angular/common/http';
import { Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';

import { CartPilotApiService } from '../../core/api.service';
import { ShoppingAdvice } from '../../core/models';
import { AdviceResultComponent } from '../../shared/advice-result.component';
import { buildMockShoppingAdvice, isStylePreviewAllowed } from '../../shared/mock-advice';
import { ONBOARDING_STORAGE_KEY } from '../onboarding/onboarding.component';

@Component({
  selector: 'app-advisor',
  standalone: true,
  imports: [FormsModule, AdviceResultComponent],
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
          @if (showTestButton()) {
            <button
              type="button"
              class="chip chip-dev"
              [disabled]="loading()"
              (click)="loadMockAdvice()"
            >
              🧪 Podgląd testowy (0 zł)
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
        <app-advice-result [advice]="result" />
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
    .chip-dev {
      border-style: dashed;
      border-color: #94a3b8;
      color: #475569;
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
  `,
})
export class AdvisorComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  question = '';
  readonly loading = signal(false);
  readonly errorMessage = signal<string | null>(null);
  readonly advice = signal<ShoppingAdvice | null>(null);
  readonly showTestButton = signal(false);

  readonly quickPrompts = [
    'Gdzie dziś najlepiej pojechać na zakupy?',
    'Gdzie najtańsze masło?',
    'Promocje na kawę ziarnistą',
    'Gdzie tanio kupię nabiał i kurczaka?',
  ];

  ngOnInit(): void {
    const demoParam = this.route.snapshot.queryParamMap.get('demo');
    this.showTestButton.set(isStylePreviewAllowed(demoParam));

    const initialQ = this.route.snapshot.queryParamMap.get('q')?.trim();
    if (initialQ) {
      this.question = initialQ;
      this.ask();
      return;
    }

    if (!this.isOnboardingDismissed()) {
      this.api.getProfile().subscribe({
        next: (prof) => {
          const isBrandNew =
            prof.preferred_stores.length === 0 && prof.staple_products.length === 0;
          if (isBrandNew) {
            void this.router.navigate(['/welcome']);
          } else {
            try {
              localStorage.setItem(ONBOARDING_STORAGE_KEY, '1');
            } catch {
              // Ignore storage errors.
            }
          }
        },
        error: () => undefined,
      });
    }
  }

  private isOnboardingDismissed(): boolean {
    try {
      return localStorage.getItem(ONBOARDING_STORAGE_KEY) === '1';
    } catch {
      return false;
    }
  }

  askPreset(preset: string): void {
    this.question = preset;
    this.ask();
  }

  loadMockAdvice(): void {
    this.errorMessage.set(null);
    this.advice.set(buildMockShoppingAdvice());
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
}
