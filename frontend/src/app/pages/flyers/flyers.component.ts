import { Component, OnInit, inject, signal } from '@angular/core';

import { CartPilotApiService } from '../../core/api.service';
import { FlyersStatus } from '../../core/models';

@Component({
  selector: 'app-flyers',
  standalone: true,
  imports: [],
  template: `
    <div class="page-container">
      <h1 class="page-title">📰 Aktualne gazetki</h1>
      <p class="page-subtitle">
        Podgląd świeżości baz promocyjnych w monitorowanych sieciach handlowych.
      </p>

      @if (loading()) {
        <div class="card loading-row">
          <span class="spinner"></span> Sprawdzam aktualne gazetki...
        </div>
      } @else if (errorMessage()) {
        <div class="alert alert-error">{{ errorMessage() }}</div>
      } @else {
        @if (status(); as data) {
        <div class="stats-strip">
          <div class="card stat-tile">
            <div class="stat-val">{{ data.total_active_offers }}</div>
            <div class="stat-lbl">Aktywnych promocji w bazie</div>
          </div>
          <div class="card stat-tile">
            <div class="stat-val">{{ data.stores.length - data.stale_count }} / {{ data.stores.length }}</div>
            <div class="stat-lbl">Sieci ze świeżą gazetką</div>
          </div>
        </div>

        <div class="stores-grid">
          @for (store of data.stores; track store.store_name) {
            <div class="card store-card">
              <div class="store-top">
                <strong>{{ store.label }}</strong>
                @if (store.is_stale) {
                  <span class="badge badge-warn">Brak aktualnych</span>
                } @else {
                  <span class="badge badge-fresh">Aktualne</span>
                }
              </div>
              <div class="store-meta">
                @if (store.is_stale) {
                  Czeka na kolejną synchronizację gazetek.
                } @else {
                  <strong>{{ store.active_offers }}</strong> ofert
                  @if (store.latest_valid_to) {
                    · ważne do {{ formatDate(store.latest_valid_to) }}
                  }
                }
              </div>
            </div>
          }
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
    .stats-strip {
      display: grid;
      grid-template-columns: repeat(2, 1fr);
      gap: 12px;
      margin-bottom: 16px;
    }
    .stat-tile {
      margin-top: 0 !important;
      text-align: center;
      padding: 16px;
    }
    .stat-val {
      font-size: 1.55rem;
      font-weight: 800;
      color: var(--primary-hover);
    }
    .stat-lbl {
      font-size: 0.82rem;
      color: var(--text-muted);
      margin-top: 2px;
    }
    .stores-grid {
      display: grid;
      grid-template-columns: 1fr;
      gap: 12px;
    }
    .store-card {
      margin-top: 0 !important;
      padding: 16px;
    }
    .store-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 1rem;
    }
    .store-meta {
      margin-top: 6px;
      font-size: 0.88rem;
      color: var(--text-muted);
    }
    @media (min-width: 640px) {
      .stores-grid {
        grid-template-columns: repeat(2, 1fr);
      }
    }
  `,
})
export class FlyersComponent implements OnInit {
  private readonly api = inject(CartPilotApiService);

  readonly loading = signal(true);
  readonly status = signal<FlyersStatus | null>(null);
  readonly errorMessage = signal<string | null>(null);

  ngOnInit(): void {
    this.api.getFlyersStatus().subscribe({
      next: (data) => {
        this.status.set(data);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('Nie udało się pobrać statusu gazetek.');
      },
    });
  }

  formatDate(iso: string): string {
    const parts = iso.split('-');
    return parts.length === 3 ? `${parts[2]}.${parts[1]}.${parts[0]}` : iso;
  }
}
