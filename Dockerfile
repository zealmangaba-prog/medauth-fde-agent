FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY tests/ ./tests/
COPY data/ ./data/
RUN python -c "from pathlib import Path; from app.database import init_db; from app.rag import ingest_benefit_guide_pdf; init_db('medauth.db', seed=True); total = sum(ingest_benefit_guide_pdf(p, 'Discovery Health' if 'discovery' in p.name.lower() else 'GEMS', 'medauth.db') for p in sorted(Path('data/guides').glob('*.pdf'))); print('Indexed chunks:', total); assert total > 0"


EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]