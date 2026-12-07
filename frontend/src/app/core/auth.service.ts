import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Router } from '@angular/router';
import { Observable, tap } from 'rxjs';

import { AuthSessionResponse, CurrentUser, RequestCodeResponse } from './models';

const TOKEN_STORAGE_KEY = 'cartpilot_access_token';

@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly router = inject(Router);

  private readonly tokenSignal = signal<string | null>(this.readStoredToken());
  readonly user = signal<CurrentUser | null>(null);
  readonly isAuthenticated = computed(() => Boolean(this.tokenSignal()));

  getToken(): string | null {
    return this.tokenSignal();
  }

  requestCode(email: string): Observable<RequestCodeResponse> {
    return this.http.post<RequestCodeResponse>('/api/auth/request-code', { email });
  }

  verifyCode(email: string, code: string): Observable<AuthSessionResponse> {
    return this.http
      .post<AuthSessionResponse>('/api/auth/verify-code', { email, code })
      .pipe(
        tap((res) => {
          this.storeToken(res.access_token);
          this.user.set({
            id: res.user_id,
            email: res.email,
            display_name: res.display_name,
            email_digest_enabled: false,
            has_telegram: false,
          });
        }),
      );
  }

  loadMe(): Observable<CurrentUser> {
    return this.http.get<CurrentUser>('/api/me').pipe(tap((me) => this.user.set(me)));
  }

  logout(redirectToLogin = true): void {
    try {
      localStorage.removeItem(TOKEN_STORAGE_KEY);
    } catch {
      // Ignore storage errors in private browsing contexts.
    }
    this.tokenSignal.set(null);
    this.user.set(null);
    if (redirectToLogin) {
      void this.router.navigate(['/login']);
    }
  }

  private storeToken(token: string): void {
    try {
      localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } catch {
      // Ignore storage errors in private browsing contexts.
    }
    this.tokenSignal.set(token);
  }

  private readStoredToken(): string | null {
    try {
      return localStorage.getItem(TOKEN_STORAGE_KEY);
    } catch {
      return null;
    }
  }
}
