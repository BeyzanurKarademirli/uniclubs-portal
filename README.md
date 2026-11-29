# UniClubs Portal

Üniversite kulüp ve etkinlik yönetim sistemi. Fırat Üniversitesi Teknoloji Fakültesi, YMH220.

| Katman | Teknoloji |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic |
| Ön yüz | React, TypeScript, Vite, PWA |
| Veritabanı | SQLite (WAL), PostgreSQL'e geçiş yolu açık |

## Klasör yapısı

```
backend/    FastAPI uygulaması (app/core, app/modules/<modül>, migrations, cli, tests)
frontend/   React + TypeScript PWA (src/pages, components, api, hooks, routes)
.github/    CI (GitHub Actions) ve PR şablonu
```

## Kurulum

```bash
git clone https://github.com/BeyzanurKarademirli/uniclubs-portal.git
cd uniclubs-portal
cp .env.example backend/.env
```

**Backend** (http://localhost:8000, Swagger: `/docs`):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

**Ön yüz** (http://localhost:5173):

```bash
cd frontend
npm install
npm run dev
```

## Çalışma kuralları

- `main` korumalıdır. Doğrudan push yapılmaz, her değişiklik PR ile gelir.
- Her iş için ayrı dal açılır: `feature/<kısa-ad>` veya `fix/<kısa-ad>`.
- PR açıklamasına ilgili FR/NFR numarası yazılır.
- PR birleşmeden önce en az 1 onay alır ve CI yeşil olur.
- İnceleme eşleri: Meryem ile Beyza birbirini, Meryem Dilara'yı inceler; Beyza'nın PR'larına Dilara da bakar.

```bash
git checkout main && git pull
git checkout -b feature/club-list-page
# ... çalış ...
git add . && git commit -m "Kulüp listesi sayfası eklendi"
git push -u origin feature/club-list-page
# GitHub'da PR aç
```

## Testler

```bash
cd backend  && ruff check . && black --check . && mypy app && pytest
cd frontend && npm run lint && npm run typecheck && npm test && npm audit
```
