import { ShoppingAdvice } from '../core/models';

export function isStylePreviewAllowed(queryParamDemo: string | null): boolean {
  if (queryParamDemo === '1' || queryParamDemo === 'true') {
    return true;
  }
  if (typeof window === 'undefined') {
    return false;
  }
  const host = window.location.hostname;
  return host === 'localhost' || host === '127.0.0.1';
}

export function buildMockShoppingAdvice(): ShoppingAdvice {
  const today = new Date();
  const inTwoDays = new Date(today.getTime() + 2 * 86_400_000).toISOString().slice(0, 10);
  const inFiveDays = new Date(today.getTime() + 5 * 86_400_000).toISOString().slice(0, 10);
  const todayIso = today.toISOString().slice(0, 10);

  return {
    summary_text:
      'Najlepiej pojechać dziś do **Lidla** (łosoś, oliwa, masło) oraz przy okazji do **Stokrotki Express** po kawę ziarnistą.',
    highlights: [
      '**Lidl** — najtaniej za litr wychodzi oliwa Olitalia (**39,99 zł/l**) oraz filet z łososia (**49,90 zł/kg**)',
      '**Stokrotka Express** — dobra promocja na kawę Lavazza (**59,99 zł/kg**), startuje już za 2 dni',
      '**Uwaga na banany BIO** — zwykłe banany kupisz taniej bez promocji (~3,99 zł/kg)',
      '**Brak promocji:** jogurt kawowy Bakoma i kapsułki do zmywarki',
    ],
    recommended_stores: ['lidl', 'stokrotka'],
    matched_deals: [
      {
        store_name: 'lidl',
        store_format: '',
        product_name: 'Olitalia Oliwa z oliwek extra virgin 750 ml',
        promo_price: '29.99',
        unit_price_text: '39,99 zł/l',
        conditions: 'Z aktywnym kuponem w aplikacji Lidl Plus (limit: 2 szt.)',
        valid_from: todayIso,
        valid_to: inFiveDays,
        comparison_note: '🔥 Dobra okazja — w Lidlu oliwy zwykle ~47–52 zł/l',
      },
      {
        store_name: 'lidl',
        store_format: '',
        product_name: 'Masło Ekstra Pilos 200 g',
        promo_price: '4.99',
        unit_price_text: '24,95 zł/kg',
        conditions: 'Przy zakupie 3 szt. z aplikacją Lidl Plus',
        valid_from: todayIso,
        valid_to: inFiveDays,
        comparison_note: '🔥 Dobra okazja (zwykle ~7,49 zł/szt.)',
      },
      {
        store_name: 'lidl',
        store_format: '',
        product_name: 'BIO Banany, luzem 1 kg',
        promo_price: '6.99',
        unit_price_text: '6,99 zł/kg',
        conditions: null,
        valid_from: todayIso,
        valid_to: inFiveDays,
        comparison_note: '⚠️ Pozorna promocja — zwykłe banany bywają po ~3,49–3,99 zł/kg',
      },
      {
        store_name: 'stokrotka',
        store_format: 'express',
        product_name: 'Kawa ziarnista Lavazza Crema e Aroma 1 kg',
        promo_price: '59.99',
        unit_price_text: '59,99 zł/kg',
        conditions: 'Z aplikacją Nasza Stokrotka',
        valid_from: inTwoDays,
        valid_to: inFiveDays,
        comparison_note: '🔥 Dobra okazja (zwykle ~74–82 zł/kg)',
      },
    ],
    avoided_store_note:
      'Pominęłam **Biedronkę** zgodnie z Twoim profilem.\nPamiętaj o aktywacji kuponów w **Lidl Plus** przed podejściem do kasy.',
  };
}
