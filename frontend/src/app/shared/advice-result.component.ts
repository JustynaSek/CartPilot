import { Component, computed, input } from '@angular/core';

import { MatchedDeal, ShoppingAdvice, formatStoreLabel } from '../core/models';

interface StoreDealsGroup {
  key: string;
  label: string;
  deals: MatchedDeal[];
}

interface TextSegment {
  text: string;
  bold: boolean;
}

function parseBoldSegments(text: string): TextSegment[] {
  const segments: TextSegment[] = [];
  const regex = /\*\*(.+?)\*\*/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ text: text.slice(lastIndex, match.index), bold: false });
    }
    segments.push({ text: match[1], bold: true });
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    segments.push({ text: text.slice(lastIndex), bold: false });
  }
  return segments.length > 0 ? segments : [{ text, bold: false }];
}

function splitIntoReadableBlocks(raw: string): string[] {
  const explicitLines = raw
    .split(/\n+/)
    .map((line) => line.replace(/^[\s•\-*]+/, '').trim())
    .filter(Boolean);

  if (explicitLines.length > 1) {
    return explicitLines;
  }
  const single = explicitLines[0] ?? '';
  if (single.length <= 190) {
    return single ? [single] : [];
  }

  // Fallback for older/longer single-block responses: split gently between sentences
  // (avoiding decimal numbers like 4.99, dates like 09.12, and common abbreviations).
  const sentences = single
    .split(/(?<!\b(?:np|ok|tzn|tj|itd|itp|szt|opak|min|max|g|kg|ml|l|zł))(?<!\d)([.!?])\s+(?=[A-ZŁŚĆŻŹÓŃĘĄ*])/u)
    .reduce<string[]>((acc, part, idx, arr) => {
      if (idx % 2 === 1) {
        return acc;
      }
      const punct = arr[idx + 1] ?? '';
      const combined = `${part}${punct}`.trim();
      if (combined) {
        acc.push(combined);
      }
      return acc;
    }, []);

  if (sentences.length <= 1) {
    return [single];
  }
  return sentences;
}

@Component({
  selector: 'app-advice-result',
  standalone: true,
  imports: [],
  template: `
    <div class="card summary-card">
      <div class="summary-label">🧭 Rekomendacja CartPilot</div>

      <div class="summary-blocks">
        @for (block of summaryBlocks(); track $index) {
          <p class="summary-text">
            @for (seg of block; track $index) {
              @if (seg.bold) {
                <strong>{{ seg.text }}</strong>
              } @else {
                {{ seg.text }}
              }
            }
          </p>
        }
      </div>

      @if (advice().recommended_stores.length > 0) {
        <div class="chip-row" style="margin-top: 12px;">
          @for (store of advice().recommended_stores; track store) {
            <span class="badge badge-fresh">🏪 {{ storeLabel(store) }}</span>
          }
        </div>
      }

      @if (highlightItems().length > 0) {
        <ul class="highlights-list">
          @for (segs of highlightItems(); track $index) {
            <li class="highlight-item">
              <span class="highlight-dot"></span>
              <span>
                @for (seg of segs; track $index) {
                  @if (seg.bold) {
                    <strong>{{ seg.text }}</strong>
                  } @else {
                    {{ seg.text }}
                  }
                }
              </span>
            </li>
          }
        </ul>
      }
    </div>

    @if (tipBlocks().length > 0) {
      <div class="card tip-card">
        <div class="tip-label">💡 Warto wiedzieć</div>
        <ul class="tip-list">
          @for (segs of tipBlocks(); track $index) {
            <li class="tip-item">
              @for (seg of segs; track $index) {
                @if (seg.bold) {
                  <strong>{{ seg.text }}</strong>
                } @else {
                  {{ seg.text }}
                }
              }
            </li>
          }
        </ul>
      </div>
    }

    @for (group of groupedDeals(); track group.key) {
      <div class="card">
        <div class="store-header">🏪 {{ group.label }}</div>
        <ul class="deal-list">
          @for (deal of group.deals; track $index) {
            <li class="deal-item">
              <div class="deal-top">
                <div class="deal-name">
                  @if (isUpcoming(deal)) {
                    <span class="badge badge-warn">WKRÓTCE</span>
                  }
                  <strong>{{ deal.product_name }}</strong>
                </div>
                @if (deal.promo_price !== null) {
                  <div class="deal-price-box">
                    <span class="deal-price">{{ formatPrice(deal.promo_price) }} zł</span>
                    @if (deal.unit_price_text) {
                      <span class="deal-unit">{{ deal.unit_price_text }}</span>
                    }
                  </div>
                }
              </div>
              <div class="deal-meta">
                @if (formatDateRange(deal); as range) {
                  <span>📅 {{ range }}</span>
                }
                @if (deal.conditions) {
                  <span>· {{ deal.conditions }}</span>
                }
              </div>
              @if (deal.comparison_note) {
                <div class="deal-note">{{ deal.comparison_note }}</div>
              }
            </li>
          }
        </ul>
      </div>
    }
  `,
  styles: `
    .summary-card {
      margin-top: 16px;
      background: linear-gradient(135deg, #ecfdf5 0%, #ffffff 70%);
      border-color: var(--primary-border);
    }
    .summary-label {
      font-size: 0.78rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--primary-hover);
      margin-bottom: 10px;
    }
    .summary-blocks {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .summary-text {
      margin: 0;
      font-size: 1.02rem;
      line-height: 1.58;
      color: var(--text);
    }
    .highlights-list {
      list-style: none;
      margin: 14px 0 0;
      padding: 14px 0 0;
      border-top: 1px solid rgba(5, 150, 105, 0.16);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .highlight-item {
      display: flex;
      align-items: flex-start;
      gap: 9px;
      font-size: 0.94rem;
      line-height: 1.5;
    }
    .highlight-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--primary);
      margin-top: 8px;
      flex-shrink: 0;
    }
    .tip-card {
      background: #fffbeb;
      border-color: #fde68a;
      padding: 15px 18px;
    }
    .tip-label {
      font-size: 0.8rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: #92400e;
      margin-bottom: 8px;
    }
    .tip-list {
      list-style: none;
      margin: 0;
      padding: 0;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .tip-item {
      font-size: 0.91rem;
      line-height: 1.5;
      color: #78350f;
    }
    .store-header {
      font-size: 0.95rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      padding-bottom: 10px;
      border-bottom: 1px solid var(--border);
    }
    .deal-list {
      list-style: none;
      margin: 0;
      padding: 0;
    }
    .deal-item {
      padding: 12px 0;
      border-bottom: 1px solid #f1f5f9;
    }
    .deal-item:last-child {
      border-bottom: none;
      padding-bottom: 0;
    }
    .deal-top {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 12px;
    }
    .deal-name {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
      font-size: 0.96rem;
    }
    .deal-price-box {
      text-align: right;
      white-space: nowrap;
    }
    .deal-price {
      display: block;
      font-size: 1.08rem;
      font-weight: 700;
      color: var(--primary-hover);
    }
    .deal-unit {
      display: block;
      font-size: 0.78rem;
      color: var(--text-muted);
    }
    .deal-meta {
      margin-top: 4px;
      font-size: 0.84rem;
      color: var(--text-muted);
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .deal-note {
      margin-top: 5px;
      font-size: 0.86rem;
      font-weight: 500;
    }
  `,
})
export class AdviceResultComponent {
  readonly advice = input.required<ShoppingAdvice>();

  readonly summaryBlocks = computed<TextSegment[][]>(() =>
    splitIntoReadableBlocks(this.advice().summary_text).map(parseBoldSegments),
  );

  readonly highlightItems = computed<TextSegment[][]>(() =>
    (this.advice().highlights ?? [])
      .map((line) => line.replace(/^[\s•\-*]+/, '').trim())
      .filter(Boolean)
      .map(parseBoldSegments),
  );

  readonly tipBlocks = computed<TextSegment[][]>(() => {
    const note = this.advice().avoided_store_note?.trim();
    if (!note) {
      return [];
    }
    return splitIntoReadableBlocks(note).map(parseBoldSegments);
  });

  readonly groupedDeals = computed<StoreDealsGroup[]>(() => {
    const current = this.advice();
    if (!current || current.matched_deals.length === 0) {
      return [];
    }
    const map = new Map<string, StoreDealsGroup>();
    for (const deal of current.matched_deals) {
      const key = `${deal.store_name}::${deal.store_format}`;
      const existing = map.get(key);
      if (existing) {
        existing.deals.push(deal);
      } else {
        map.set(key, {
          key,
          label: formatStoreLabel(deal.store_name, deal.store_format),
          deals: [deal],
        });
      }
    }
    return Array.from(map.values());
  });

  storeLabel(storeName: string): string {
    return formatStoreLabel(storeName);
  }

  formatPrice(price: string | number): string {
    const num = Number(price);
    return Number.isFinite(num) ? num.toFixed(2).replace('.', ',') : String(price);
  }

  isUpcoming(deal: MatchedDeal): boolean {
    if (!deal.valid_from) {
      return false;
    }
    const todayIso = new Date().toISOString().slice(0, 10);
    return deal.valid_from > todayIso;
  }

  formatDateRange(deal: MatchedDeal): string | null {
    if (this.isUpcoming(deal) && deal.valid_from) {
      return `od ${this.shortDate(deal.valid_from)}`;
    }
    if (deal.valid_to) {
      return `do ${this.shortDate(deal.valid_to)}`;
    }
    return null;
  }

  private shortDate(iso: string): string {
    const parts = iso.split('-');
    return parts.length === 3 ? `${parts[2]}.${parts[1]}` : iso;
  }
}
