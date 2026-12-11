# Contributing to WorkPilot AI

Thank you for your interest in contributing to WorkPilot AI.

## Development Setup

1. **Clone the repository**
   ```bash
   git clone https://github.com/vanshul04/WORKPILOT.ai.git
   cd WORKPILOT.ai
   ```

2. **Backend setup**
   ```bash
   cd backend
   python -m venv .venv
   # Windows: .venv\Scripts\activate
   # Linux/macOS: source .venv/bin/activate
   pip install -e ".[dev]"
   cp .env.example .env
   alembic upgrade head
   uvicorn app.main:app --reload --port 8000
   ```

3. **Frontend setup**
   ```bash
   cd frontend
   npm install
   cp .env.example .env.local
   npm run dev
   ```

## Running Tests & Checks

- **Backend**:
  ```bash
  cd backend
  pytest
  ruff check .
  ```
- **Frontend**:
  ```bash
  cd frontend
  npm test
  npm run lint
  npm run build
  ```

## Pull Request Guidelines

- Keep changes focused and well-scoped.
- Add or update tests for any new features or bug fixes.
- Ensure all backend (`pytest`, `ruff`) and frontend (`npm test`, `npm run lint`, `npm run build`) checks pass.
- Never commit `.env`, `.env.local`, API keys, OAuth credentials, or database files.
- Use clear, conventional commit messages (e.g., `feat:`, `fix:`, `docs:`, `refactor:`, `test:`).
