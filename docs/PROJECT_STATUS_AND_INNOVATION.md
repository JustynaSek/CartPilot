# CartPilot — Status Projektu, Innowacyjność, Ewaluacje AI i Materiały pod Wniosek

> **Dokument żywy (aktualizowany przy każdym większym etapie).**  
> Ostatnia aktualizacja: **2026-12-10** | Poziom gotowości technologicznej: **TRL 5–6 (działające MVP w produkcji 24/7)**  
> Aplikacja na żywo (Web / PWA): `https://cartpilot-bot.fly.dev/` | Bot Telegram: `@CartPilotJs_bot`

---

## 1. Co już mamy w produkcji (stan na 2026-12-10)

CartPilot działa w modelu **multi-tenant** (wiele niezależnych gospodarstw domowych na jednej infrastrukturze) i udostępnia jeden wspólny „mózg” AI (`src/services/` + `src/agents/`) przez **trzy kanały**:
1. **Aplikacja webowa / PWA (Angular 19 + FastAPI)** — zero instalacji ze sklepu, działa na telefonie („Dodaj do ekranu głównego” w trybie pełnoekranowym) i komputerze:
   - Logowanie bez hasła 6-cyfrowym kodem na e-mail + ścisła whitelista `ALLOWED_EMAILS`.
   - **✨ 3-krokowy Kreator Startowy (`/welcome`) + Pomoc (`?`)** — automatyczny onboarding dla nowych użytkowników (Imię → Sklepy + formaty → Stałe produkty + Mail → od razu pierwsza rekomendacja, eliminuje *cold start* w 30 sekund!) oraz 4-punktowy przewodnik pod przyciskiem `?` w nagłówku.
   - **🧭 Gdzie kupić?** (`/advisor`) — interaktywny Doradca AI porównujący promocje z 9 sieci, przeliczający ceny na `zł/kg` i `zł/l`, wykrywający pozorne obniżki i uwzględniający promocje startujące za 1–3 dni.
   - **📝 Zapasy i cykle** (`/shopping-list`) — ręczna lista *„Co się kończy?”* (priorytet #1 dla AI), automatyczne szacowanie zapasów z kadencji paragonów, ostatni stan lodówki oraz podsumowanie wydatków z 30 dni per sklep i kategoria.
   - **📸 Zdjęcie** (`/upload`) — obsługa pojedynczych i wielu zdjęć naraz: równoległy multi-upload kilku niezależnych paragonów (do 3 naraz z izolowaną weryfikacją matematyki i refleksją) oraz tryb łączony (**1 długi paragon / kilka półek jednej lodówki** w jednym wywołaniu Vision, `POST /api/photos/combined`).
   - **📰 Gazetki** (`/flyers`) — podgląd świeżości ofert ze wszystkich 9 monitorowanych sieci.
   - **⚙️ Profil** (`/profile`) — imię, preferowane/omijane sklepy, formaty sieci wieloformatowych (np. Stokrotka *Express / Market / Supermarket*), stałe produkty (`staple_products`), reguły dietetyczne i przełącznik maili.
2. **Automatyczne personalizowane maile HTML** (`EmailDigestService`, SMTP Gmail + gotowy provider Resend API) — wysyłane automatycznie po pojawieniu się nowych gazetek, tylko gdy AI znajdzie pasujące promocje (zero spamu).
3. **Bot Telegram (`aiogram 3.x`)** — działający równolegle w tym samym procesie na Fly.io (obsługuje czat, zdjęcia, `/gdzie_kupic`, `/co_kupuje`, `/profil`, `/stale`, `/email`, `/statystyki`, `/powiadomienia`, oraz panel właściciela `/gazetki`, `/koszty`).

### Automatyczny pipeline gazetek (9 polskich sieci)
- **Sieci:** Lidl, Biedronka (Playwright), Kaufland, Aldi, Dino, Stokrotka (*Express / Market / Supermarket*), Delikatesy Centrum, **Żabka** (Publitas PDF), **FRAC** (`OGÓLNA.jpg` z wersjonowaniem ETag).
- **Harmonogram (punktualny, 0 zł):** lekki scheduler `asyncio` (`src/services/workflow_scheduler.py`) działający wewnątrz procesu 24/7 na Fly.io wysyła dokładnie o **06:15 czasu warszawskiego** (poniedziałki i czwartki, z automatyczną obsługą zmiany czasu CET/CEST) żądanie `workflow_dispatch` do GitHub Actions (`sync-flyers.yml`), a w piątki o **07:30** do `proactive-briefing.yml`. Omija to opóźnienia darmowego crona GitHuba przy zachowaniu 0 zł kosztu (ciężki Playwright dla Biedronki nadal działa na 7 GB runnerze GitHuba). Wbudowany `schedule` w GitHub Actions pozostaje jako bezpieczny backup (dzięki `concurrency` i deduplikacji SHA-256 nie powoduje duplikatów).
- **Deduplikacja i higiena bazy:** tabela `ingested_flyers` (SHA-256) gwarantuje 0 powtórnego parsowania aktualnych gazetek; `RetentionService` automatycznie czyści wygasłe oferty i stare paragony, zachowując zanonimizowane benchmarki cenowe.

---

## 2. Cztery filary innowacyjności w skali kraju (pod wniosek do akceleratora)

Konkurencja na polskim rynku (Blix, Gazetkowo, Moja Gazetka, Listonic, PanParagon) działa w modelu **pasywnym (pull)**: użytkownik sam przegląda dziesiątki stron gazetek i ręcznie szuka okazji. **CartPilot odwraca ten model na proaktywny (push) oparty o pamięć zakupową i agenta AI:**

| Filar innowacyjności | Jak działa w CartPilot (dowód w kodzie) | Status |
|---|---|---|
| **1. Personalizacja na bazie realnych zakupów** | Multimodalny OCR paragonów z pętlą refleksji (`receipt_ocr.py`, `receipt_math.py`), wektorowe pozycje w `pgvector` (`receipt_items`), automatyczna synteza profilu (`profiler.py`) + deklarowane sklepy, formaty sieci, stałe produkty i reguły dietetyczne. | ✅ W produkcji |
| **2. Szacowanie stanu zapasów** | Deterministyczny algorytm kadencji zakupowej (`src/domain/cadence.py` — średni interwał zakupu i wskaźnik pilności `urgency_ratio`), analiza zdjęć lodówki/spiżarni (`pantry_vision.py` → `pantry_snapshots`) oraz lista *„Co się kończy?”* (`shopping_list`) rozwiązująca problem *cold startu*. Widoczne w GUI na zakładce **Cykle, lodówka i wydatki**. | ✅ W produkcji |
| **3. Weryfikacja promocji (detektor pozornych obniżek)** | Anonimowa, współdzielona baza rynkowa `price_benchmarks` (ZERO `user_id` — pełne RODO, indeks HNSW `pgvector`), aktualizowana inkrementalnie O(1) z realnych cen półkowych (paragony) i gazetek. Doradca porównuje ceny za `1 kg / 1 l` i jawnie oznacza *„🔥 Dobra okazja”* vs *„⚠️ Pozorna promocja”*. Buduje efekt sieciowy danych (*data moat*). | ✅ W produkcji |
| **4. Proaktywne rekomendacje** | Automatyczny mailing HTML zaraz po wyjściu nowych gazetek (priorytet #1: kończące się produkty), piątkowy briefing oraz całodobowy interaktywny Doradca uwzględniający promocje nadchodzące za 1–3 dni. | ✅ W produkcji |

---

## 3. Twarde wyniki ewaluacji AI i optymalizacji kosztów (`pydantic-evals`)

W przeciwieństwie do większości prototypów AI, CartPilot posiada **powtarzalny zestaw automatycznych ewaluacji** (`evals/`) z 7 deterministycznymi ewaluatorami (zgodność ze sklepami omijanymi, formatami sieci, cenami za kg/l, warunkami promocji, nadchodzącymi ofertami i brakiem halucynacji):

### A. Ewaluacja Doradcy Zakupowego (`evals/results/advisor_eval_report.md`)
- **Zbiór testowy:** 12 izolowanych scenariuszy biznesowych (m.in. czekolady różnych gramatur, oliwa 0,75 l vs 1 l, sklepy omijane, formaty Stokrotki, promocje od jutra, fałszywe promocje, brak ofert).
- **Baseline (`tool_call`):** `11/12` zdanych (**97,9%**), średni czas `15,64 s`, koszt pełnego zestawu `1,14 zł`.
- **Po optymalizacji (`preload_profile=True` — wstrzyknięcie profilu do kontekstu zamiast dodatkowej rundy narzędzia):** **`12/12` zdanych (100,0% ✔)**, średni czas **`13,99 s` (-10,5%)**, koszt `1,09 zł`, **-10% tokenów wyjściowych**.

### B. Ewaluacja i optymalizacja OCR gazetek (`evals/results/flyer_resize_report.md`, `flyer_media_resolution_report.md`)
- **Kluczowe odkrycie techniczne (Gemini Vision):** samo zmniejszanie rozdzielczości obrazka PNG (`full` → `1536px` → `1280px` → `1024px`) dało **identyczne `13 891` tokenów wejściowych (0 zł oszczędności!)**, a przy `1024px` zaczęło zniekształcać gramatury (`2×115 g` → `2×116 g`).
- **Skuteczna optymalizacja (`media_resolution="medium"`):** zmniejszenie budżetu tokenów Vision przez parametr API z `high` na **`medium`** obniżyło zużycie z `13 891` do **`11 611` tokenów (-16% kosztów input)** przy **100% zachowania gramatur i wielopaków** (poziom `low` oszczędzał 24%, ale gubił gramatury na gęstych stronach — odrzucony na podstawie twardych danych).

### C. Unit economics i kontrola kosztów
- Każde wywołanie LLM loguje w `agent_runs` liczbę tokenów `in/out`, model, latencję i szacowany koszt USD (podgląd na żywo w `/koszty`).
- Koszt parsowania gazetek jest **stały (wspólny dla wszystkich użytkowników)** — rośnie wyłącznie liczba użytkowników dzielących ten sam koszt (`--max-total-pages 250` jako twardy bezpiecznik kosztowy + filtry archiwalnych gazetek).
- Koszt jednego spersonalizowanego zapytania Doradcy lub maila to rzędy **~0,05–0,09 zł** (ułamki grosza dla prostszych zapytań), a dzienny limit zdjęć chroni przed nadużyciami.

---

## 4. Architektura, prywatność i bezpieczeństwo (RODO-by-design)

- **Stack:** Python 3.12+/3.13, `uv`, FastAPI, Pydantic v2, PydanticAI, SQLAlchemy 2.0 async (`asyncpg`), Alembic, PostgreSQL 16 + `pgvector` (Neon), Angular 19 (standalone + signals, paczka ~94 kB po gzipie), Docker multi-stage na Fly.io (`ams`, 512 MB RAM — Web + API + Telegram w jednym procesie `asyncio`).
- **Prywatność zdjęć:** obrazy paragonów i lodówek przetwarzane wyłącznie jako `bytes` w pamięci RAM (limit 10 MB) — nigdy nie są zapisywane na dysku ani w bazie.
- **Anonimizacja benchmarków:** tabela `price_benchmarks` fizycznie nie zawiera kolumny `user_id`.
- **Retencja danych:** `RetentionService` automatycznie usuwa stare paragony (>120 dni), migawki lodówki (>14 dni), odrzucone/porzucone paragony (>7 dni) i wygasłe oferty (>3 dni).
- **Autoryzacja Web:** jednorazowe kody 6-cyfrowe przechowywane wyłącznie jako HMAC-SHA256 (ważne 15 min, limit 5 prób z persystencją licznika), podpisane tokeny sesyjne `Bearer` (30 dni) i twarda whitelista `ALLOWED_EMAILS`.

---

## 5. Cenne uwagi i wskazówki pod wniosek / demo dla komisji

1. **Konto demo przed złożeniem wniosku:** przygotuj 1 konto testowe z kilkoma wgranymi paragonami, 1 zdjęciem lodówki, wypełnioną listą *„Co się kończy”* i dodaj adres recenzenta do `ALLOWED_EMAILS` — wtedy od razu zobaczy pełny efekt wszystkich 4 filarów (w tym paski pilności kadencji i wykres wydatków!).
2. **Efekt sieciowy (Data Moat):** podkreśl we wniosku, że w przeciwieństwie do agregatorów gazetek, CartPilot z każdym nowym użytkownikiem buduje coraz dokładniejszą, anonimową bazę **rzeczywistych cen półkowych** z paragonów — to pozwala wiarygodnie wykrywać fałszywe promocje.
3. **Ścieżka do Sklepu Play (niski koszt wejścia):** aplikacja jest już pełnym **PWA** (`manifest.webmanifest`, ikony 192/512, tryb `standalone`). Po pozyskaniu dofinansowania i założeniu działalności (konto firmowe Google Play z numerem DUNS omija 14-dniowy wymóg 12 testerów!) można ją w 1 dzień spakować przez **TWA (Bubblewrap / PWABuilder)** bez przepisywania kodu.
4. **Kolejne sensowne etapy po akceleratorze / dofinansowaniu:**
   - własna domena + przełączenie wysyłki maili z Gmail SMTP na gotowy już `ResendEmailProvider`,
   - integracja z sieciami przez oficjalne źródła / rozszerzenie liczby sieci (Auchan, Netto, Carrefour, Rossmann, Hebe),
   - powiadomienia Web Push (Service Worker) jako alternatywa dla maila,
   - strona `/privacy` + przycisk „Usuń konto i dane” (wymóg RODO / Google Play),
   - opcjonalny eksport listy zakupów / współdzielony koszyk rodzinny (wspólne gospodarstwo domowe dla 2 kont, np. żona + mąż).
