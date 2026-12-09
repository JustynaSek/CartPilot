import { Component, OnInit, inject, signal } from '@angular/core';
import { Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { AuthService } from './core/auth.service';
import { PwaInstallService } from './core/pwa-install.service';
import { HelpModalComponent } from './shared/help-modal.component';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterOutlet, RouterLink, RouterLinkActive, HelpModalComponent],
  template: `
    @if (auth.isAuthenticated()) {
      <header class="topbar">
        <div class="topbar-inner">
          <a routerLink="/advisor" class="logo">🛒 CartPilot</a>
          <nav class="desktop-nav">
            <a routerLink="/advisor" routerLinkActive="active">Gdzie kupić?</a>
            <a routerLink="/shopping-list" routerLinkActive="active">Kończy się</a>
            <a routerLink="/upload" routerLinkActive="active">Zdjęcie</a>
            <a routerLink="/flyers" routerLinkActive="active">Gazetki</a>
            <a routerLink="/profile" routerLinkActive="active">Profil</a>
          </nav>
          <div class="user-actions">
            @if (pwa.canPromptInstall()) {
              <button type="button" class="btn btn-primary install-pill" (click)="pwa.promptInstall()">
                📲 Zainstaluj
              </button>
            }
            <button
              type="button"
              class="btn btn-ghost help-btn"
              (click)="showHelp.set(true)"
              title="Jak działa CartPilot?"
              aria-label="Pomoc"
            >
              ?
            </button>
            @if (auth.user(); as me) {
              <span class="user-name">{{ me.display_name }}</span>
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
          <small>Zakupy</small>
        </a>
        <a routerLink="/shopping-list" routerLinkActive="active">
          <span>📝</span>
          <small>Kończy się</small>
        </a>
        <a routerLink="/upload" routerLinkActive="active">
          <span>📸</span>
          <small>Zdjęcie</small>
        </a>
        <a routerLink="/flyers" routerLinkActive="active">
          <span>📰</span>
          <small>Gazetki</small>
        </a>
        <a routerLink="/profile" routerLinkActive="active">
          <span>⚙️</span>
          <small>Profil</small>
        </a>
      </nav>
    }
    @if (showHelp()) {
      <app-help-modal (closed)="showHelp.set(false)" (startWizard)="openWizard()" />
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
      gap: 10px;
    }
    .logo {
      font-weight: 800;
      font-size: 1.08rem;
      color: var(--text);
      text-decoration: none;
      white-space: nowrap;
    }
    .desktop-nav {
      display: none;
      gap: 4px;
    }
    .desktop-nav a {
      padding: 7px 10px;
      border-radius: 8px;
      color: var(--text-muted);
      text-decoration: none;
      font-weight: 600;
      font-size: 0.9rem;
      white-space: nowrap;
    }
    .desktop-nav a.active,
    .desktop-nav a:hover {
      background: var(--primary-soft);
      color: var(--primary-hover);
    }
    .user-actions {
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .install-pill {
      padding: 6px 10px;
      font-size: 0.82rem;
    }
    .help-btn {
      width: 30px;
      height: 30px;
      padding: 0;
      border-radius: 50%;
      border: 1px solid var(--border);
      font-weight: 700;
      font-size: 0.9rem;
    }
    .user-name {
      display: none;
      font-size: 0.85rem;
      color: var(--text-muted);
      max-width: 140px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .mobile-nav {
      position: fixed;
      bottom: 0;
      left: 0;
      right: 0;
      z-index: 20;
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      background: #ffffff;
      border-top: 1px solid var(--border);
      padding: 6px 4px calc(6px + env(safe-area-inset-bottom));
    }
    .mobile-nav a {
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 2px;
      padding: 6px 2px;
      border-radius: 10px;
      color: var(--text-muted);
      text-decoration: none;
      font-weight: 600;
      font-size: 0.72rem;
    }
    .mobile-nav a.active {
      color: var(--primary-hover);
      background: var(--primary-soft);
    }
    @media (min-width: 680px) {
      .desktop-nav {
        display: flex;
      }
      .user-name {
        display: inline;
      }
      .mobile-nav {
        display: none;
      }
    }
  `,
})
export class AppComponent implements OnInit {
  private readonly router = inject(Router);
  readonly auth = inject(AuthService);
  readonly pwa = inject(PwaInstallService);
  readonly showHelp = signal(false);

  ngOnInit(): void {
    if (this.auth.isAuthenticated() && !this.auth.user()) {
      this.auth.loadMe().subscribe({ error: () => undefined });
    }
  }

  openWizard(): void {
    this.showHelp.set(false);
    void this.router.navigate(['/welcome']);
  }
}
