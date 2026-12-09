import { Injectable, computed, signal } from '@angular/core';

interface BeforeInstallPromptEvent extends Event {
  prompt(): Promise<void>;
  readonly userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
}

@Injectable({ providedIn: 'root' })
export class PwaInstallService {
  private readonly deferredPrompt = signal<BeforeInstallPromptEvent | null>(null);
  readonly installed = signal(this.detectStandalone());
  readonly isIos = this.detectIos();
  readonly canPromptInstall = computed(
    () => !this.installed() && this.deferredPrompt() !== null,
  );

  constructor() {
    if (typeof window === 'undefined') {
      return;
    }
    window.addEventListener('beforeinstallprompt', (event: Event) => {
      event.preventDefault();
      this.deferredPrompt.set(event as BeforeInstallPromptEvent);
    });
    window.addEventListener('appinstalled', () => {
      this.deferredPrompt.set(null);
      this.installed.set(true);
    });
  }

  async promptInstall(): Promise<'accepted' | 'dismissed' | 'unavailable'> {
    const promptEvent = this.deferredPrompt();
    if (!promptEvent) {
      return 'unavailable';
    }
    await promptEvent.prompt();
    const choice = await promptEvent.userChoice;
    if (choice.outcome === 'accepted') {
      this.deferredPrompt.set(null);
      this.installed.set(true);
    }
    return choice.outcome;
  }

  private detectStandalone(): boolean {
    if (typeof window === 'undefined') {
      return false;
    }
    const nav = window.navigator as Navigator & { standalone?: boolean };
    return (
      window.matchMedia?.('(display-mode: standalone)').matches === true ||
      nav.standalone === true
    );
  }

  private detectIos(): boolean {
    if (typeof navigator === 'undefined') {
      return false;
    }
    return /iphone|ipad|ipod/i.test(navigator.userAgent);
  }
}
