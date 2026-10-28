# CAP-001 web application and solve worker: one image, two commands.
#   docker build -t cap001 .
#   docker run -p 8000:8000 -e CAP001_DATABASE_URL=... -e CAP001_SESSION_SECRET=... cap001
# The worker uses the same image with: python -m capstone.jobs.worker
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so editing code doesn't reinstall them on every build.
# The solver (HiGHS) comes from the highspy wheel; no system packages are needed.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as an unprivileged user; it only needs to write solve-run output.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p capstone/artifacts \
    && chown -R app:app capstone/artifacts
USER app

EXPOSE 8000

# 0.0.0.0 so the app accepts connections from outside the container. No --reload here.
CMD ["uvicorn", "capstone.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
