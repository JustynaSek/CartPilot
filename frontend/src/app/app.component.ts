import { Component, OnInit, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { AuthService } from './core/auth.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive],
  template: `
    @if (auth.isAuthenticated()) {
      <header class="topbar">
        <div class="topbar-inner">
          <a routerLink="/advisor" class="logo">🛒 CartPilot</a>
          <nav class="desktop-nav">
            <a routerLink="/advisor" routerLinkActive="active">Gdzie kupić?</a>
            <a routerLink="/flyers" routerLinkActive="active">Gazetki</a>
            <a routerLink="/profile" routerLinkActive="active">Mój profil</a>
          </nav>
          <div class="user-actions">
            @if (auth.user(); as me) {
              <span class="user-email">{{ me.email || me.display_name }}</span>
            }
            <button type="button" class="btn btn-ghost" (click)="auth.logout()">Wyloguj</button>
          </div>
        </div>
      </header>
    }

    <main>
      <router-outlet />
    </main>

    @if (auth.isAuthenticated()) {
      <nav class="mobile-nav" aria-label="Nawigacja główna">
        <a routerLink="/advisor" routerLinkActive="active">
          <span>🧭</span>
          <small>Gdzie kupić</small>
        </a>
        <a routerLink="/flyers" routerLinkActive="active">
          <span>📰</span>
          <small>Gazetki</small>
        </a>
        <a routerLink="/profile" routerLinkActive="active">
          <span>⚙️</span>
          <small>Mój profil</small>
        </a>
      </nav>
    }
  `,
  styles: `
    .topbar {
      position: sticky;
      top: 0;
      z-index: 20;
      background: rgba(255, 255, 255, 0.92);
      backdrop-filter: blur(8px);
      border-bottom: 1px solid var(--border);
    }
    .topbar-inner {
      max-width: 840px;
      margin: 0 auto;
      padding: 12px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .logo {
      font-weight: 800;
      font-size: 1.1rem;
      color: var(--text);
      text-decoration: none;
    }
    .desktop-nav {
      display: none;
      gap: 6px;
    }
    .desktop-nav a {
      padding: 7px 12px;
      border-radius: 8px;
      color: var(--text-muted);
      text-decoration: none;
      font-weight: 600;
      font-size: 0.92rem;
    }
    .desktop-nav a.active,
    .desktop-nav a:hover {
      background: var(--primary-soft);
      color: var(--primary-hover);
    }
    .user-actions {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .user-email {
      display: none;
      font-size: 0.85rem;
      color: var(--text-muted);
    }
    .mobile-nav {
      position: fixed;
      bottom: 0;
      left: 0;
      right: 0;
      z-index: 20;
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      background: #ffffff;
      border-top: 1px solid var(--border);
      padding: 6px 8px calc(6px + env(safe-area-inset-bottom));
    }
    .mobile-nav a {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 2px;
      padding: 6px 4px;
      border-radius: 10px;
      color: var(--text-muted);
      text-decoration: none;
      font-weight: 600;
    }
    .mobile-nav a.active {
      color: var(--primary-hover);
      background: var(--primary-soft);
    }
    @media (min-width: 640px) {
      .desktop-nav {
        display: flex;
      }
      .user-email {
        display: inline;
      }
      .mobile-nav {
        display: none;
      }
    }
  `,
})
export class AppComponent implements OnInit {
  readonly auth = inject(AuthService);

  ngOnInit(): void {
    if (this.auth.isAuthenticated() && !this.auth.user()) {
      this.auth.loadMe().subscribe({ error: () => undefined });
    }
  }
}
