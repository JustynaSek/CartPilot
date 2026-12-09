import { Component, HostListener, output } from '@angular/core';

@Component({
  selector: 'app-help-modal',
  standalone: true,
  imports: [],
  template: `
    <div class="backdrop" (click)="closed.emit()" role="dialog" aria-modal="true">
      <div class="card modal-card" (click)="$event.stopPropagation()">
        <div class="modal-head">
          <h2 class="modal-title">❓ Jak działa CartPilot?</h2>
          <button
            type="button"
            class="btn btn-ghost close-btn"
            (click)="closed.emit()"
            aria-label="Zamknij"
          >
            ✕
          </button>
        </div>

        <p class="modal-intro">
          CartPilot pilnuje promocji w 7 sieciach za Ciebie — bez przeglądania gazetek strona po stronie.
        </p>

        <ul class="guide-list">
          <li class="guide-item">
            <span class="guide-icon">🧭</span>
            <div>
              <strong>Zakupy („Gdzie dziś kupić?”)</strong>
              <p>Wpisz produkt lub kliknij podpowiedź — porównamy ceny za kg/l i wskażemy, gdzie naprawdę się opłaca pojechać.</p>
            </div>
          </li>
          <li class="guide-item">
            <span class="guide-icon">📝</span>
            <div>
              <strong>Kończy się (Twoja lista priorytetów)</strong>
              <p>Gdy coś kończy się w kuchni, dopisz to tutaj — AI sprawdzi te produkty <strong>w pierwszej kolejności</strong> i podpowie, gdzie są w promocji.</p>
            </div>
          </li>
          <li class="guide-item">
            <span class="guide-icon">📧</span>
            <div>
              <strong>Automatyczne maile po gazetkach</strong>
              <p>Gdy wejdą nowe gazetki (poniedziałek i czwartek), wyślemy Ci gotową, krótką ściągawkę na skrzynkę.</p>
            </div>
          </li>
          <li class="guide-item">
            <span class="guide-icon">📸</span>
            <div>
              <strong>Zdjęcia paragonów i lodówki (opcjonalne)</strong>
              <p>Możesz wrzucać paragony (nawet kilka naraz!) lub zdjęcie lodówki — aplikacja nauczy się Twoich cykli zakupów i podpowie, kiedy coś się kończy.</p>
            </div>
          </li>
        </ul>

        <div class="modal-actions">
          <button type="button" class="btn btn-secondary" (click)="startWizard.emit()">
            ✨ Uruchom kreator startowy (3 kroki)
          </button>
          <button type="button" class="btn btn-primary" (click)="closed.emit()">
            Rozumiem
          </button>
        </div>
      </div>
    </div>
  `,
  styles: `
    .backdrop {
      position: fixed;
      inset: 0;
      z-index: 50;
      background: rgba(15, 23, 42, 0.52);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 16px;
      overflow-y: auto;
    }
    .modal-card {
      width: 100%;
      max-width: 500px;
      padding: 22px 20px;
      max-height: calc(100vh - 32px);
      overflow-y: auto;
    }
    .modal-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .modal-title {
      margin: 0;
      font-size: 1.2rem;
      font-weight: 800;
    }
    .close-btn {
      font-size: 1rem;
      padding: 4px 8px;
    }
    .modal-intro {
      margin: 8px 0 14px;
      font-size: 0.92rem;
      color: var(--text-muted);
    }
    .guide-list {
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }
    .guide-item {
      display: flex;
      align-items: flex-start;
      gap: 10px;
      padding: 10px 12px;
      border-radius: var(--radius-sm);
      background: var(--surface-subtle);
    }
    .guide-icon {
      font-size: 1.25rem;
      line-height: 1.2;
      flex-shrink: 0;
    }
    .guide-item p {
      margin: 3px 0 0;
      font-size: 0.86rem;
      color: var(--text-muted);
    }
    .modal-actions {
      margin-top: 18px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      justify-content: flex-end;
    }
    .modal-actions .btn {
      flex: 1 1 140px;
    }
  `,
})
export class HelpModalComponent {
  readonly closed = output<void>();
  readonly startWizard = output<void>();

  @HostListener('document:keydown.escape')
  onEscape(): void {
    this.closed.emit();
  }
}
