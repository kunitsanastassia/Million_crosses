FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py .
COPY assets/milestones ./assets/milestones
RUN python -c "from pathlib import Path; p=Path('assets/milestones'); assert all((p / f'{n}.jpg').is_file() for n in (50000, *range(100000,1000001,100000)))"
RUN useradd --create-home --uid 10001 botuser && mkdir -p /app/data && chown -R botuser:botuser /app
USER botuser
CMD ["python", "bot.py"]
