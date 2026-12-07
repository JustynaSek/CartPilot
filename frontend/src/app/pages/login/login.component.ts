import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';

import { AuthService } from '../../core/auth.service';

@Component({
  selector: 'app-login',
  standalone: true,
  imports: [FormsModule],
  template: `
    <div class="login-wrap">
      <div class="card login-card">
        <div class="brand">
          <span class="brand-icon">🛒</span>
          <div>
            <h1>CartPilot</h1>
            <p class="brand-sub">Inteligentny asystent promocji i zakupów</p>
          </div>
        </div>

        @if (step() === 'email') {
          <form (ngSubmit)="onRequestCode()" class="login-form">
            <label class="field-label" for="email">Twój adres e-mail</label>
            <input
              id="email"
              name="email"
              type="email"
              class="input"
              placeholder="np. jan.kowalski@gmail.com"
              autocomplete="email"
              required
              [(ngModel)]="email"
              [disabled]="loading()"
            />
            <p class="hint">
              Wyślemy Ci jednorazowy 6-cyfrowy kod logowania — bez haseł do zapamiętywania.
            </p>
            <button type="submit" class="btn btn-primary full-width" [disabled]="loading()">
              @if (loading()) {
                <span class="spinner"></span> Wysyłam kod...
              } @else {
                Wyślij kod logowania
              }
            </button>
          </form>
        } @else {
          <form (ngSubmit)="onVerifyCode()" class="login-form">
            <div class="alert alert-success" style="margin-top: 0; margin-bottom: 14px;">
              Wysłaliśmy 6-cyfrowy kod na <strong>{{ email }}</strong>. Sprawdź skrzynkę (i ewentualnie Spam).
            </div>

            <label class="field-label" for="code">Kod z wiadomości e-mail</label>
            <input
              id="code"
              name="code"
              type="text"
              inputmode="numeric"
              autocomplete="one-time-code"
              maxlength="6"
              class="input code-input"
              placeholder="000000"
              required
              [(ngModel)]="code"
              [disabled]="loading()"
            />

            <button type="submit" class="btn btn-primary full-width" [disabled]="loading()">
              @if (loading()) {
                <span class="spinner"></span> Sprawdzam kod...
              } @else {
                Zaloguj się
              }
            </button>

            <button
              type="button"
              class="btn btn-ghost full-width"
              (click)="resetToEmail()"
              [disabled]="loading()"
            >
              ← Zmień adres lub wyślij kod ponownie
            </button>
          </form>
        }

        @if (errorMessage()) {
          <div class="alert alert-error">{{ errorMessage() }}</div>
        }
      </div>
    </div>
  `,
  styles: `
    .login-wrap {
      min-height: calc(100vh - 40px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px 16px;
    }
    .login-card {
      width: 100%;
      max-width: 420px;
      padding: 28px 24px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      margin-bottom: 22px;
    }
    .brand-icon {
      font-size: 2rem;
      line-height: 1;
    }
    .brand h1 {
      margin: 0;
      font-size: 1.45rem;
    }
    .brand-sub {
      margin: 2px 0 0;
      font-size: 0.88rem;
      color: var(--text-muted);
    }
    .login-form {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .field-label {
      font-size: 0.9rem;
      font-weight: 600;
    }
    .hint {
      margin: 0 0 6px;
      font-size: 0.84rem;
      color: var(--text-muted);
    }
    .code-input {
      text-align: center;
      font-size: 1.5rem;
      font-weight: 700;
      letter-spacing: 0.35em;
    }
    .full-width {
      width: 100%;
    }
  `,
})
export class LoginComponent {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);

  email = '';
  code = '';

  readonly step = signal<'email' | 'code'>('email');
  readonly loading = signal(false);
  readonly errorMessage = signal<string | null>(null);

  onRequestCode(): void {
    const trimmed = this.email.trim();
    if (!trimmed) {
      return;
    }
    this.loading.set(true);
    this.errorMessage.set(null);

    this.auth.requestCode(trimmed).subscribe({
      next: () => {
        this.loading.set(false);
        this.code = '';
        this.step.set('code');
      },
      error: (err: unknown) => {
        this.loading.set(false);
        this.errorMessage.set(this.extractError(err, 'Nie udało się wysłać kodu logowania.'));
      },
    });
  }

  onVerifyCode(): void {
    const cleanCode = this.code.replace(/\D/g, '');
    if (cleanCode.length !== 6) {
      this.errorMessage.set('Wpisz 6 cyfr z wiadomości e-mail.');
      return;
    }
    this.loading.set(true);
    this.errorMessage.set(null);

    this.auth.verifyCode(this.email.trim(), cleanCode).subscribe({
      next: () => {
        this.loading.set(false);
        void this.router.navigate(['/advisor']);
      },
      error: (err: unknown) => {
        this.loading.set(false);
        this.errorMessage.set(this.extractError(err, 'Kod jest nieprawidłowy lub wygasł.'));
      },
    });
  }

  resetToEmail(): void {
    this.step.set('email');
    this.code = '';
    this.errorMessage.set(null);
  }

  private extractError(err: unknown, fallback: string): string {
    if (err instanceof HttpErrorResponse && err.error?.detail) {
      return String(err.error.detail);
    }
    return fallback;
  }
}
