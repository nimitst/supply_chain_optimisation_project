# CAP-001 web application and solve worker: one image, two commands.
#   docker build -t cap001 .
#   docker run -p 8000:8000 -e CAP001_DATABASE_URL=... -e CAP001_SESSION_SECRET=... cap001
# The worker uses the same image with: python -m capstone.jobs.worker

# Stage 1: build the React app (frontend/) into static files. Node is only needed here,
# so it doesn't end up in the final image.
FROM node:24-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: the Python app, serving the built React app at /app/
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first, so editing code doesn't reinstall them on every build.
# The solver (HiGHS) comes from the highspy wheel; no system packages are needed.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend /frontend/dist frontend/dist

# Run as an unprivileged user; it only needs to write solve-run output.
RUN useradd --create-home --uid 1000 app \
    && mkdir -p capstone/artifacts \
    && chown -R app:app capstone/artifacts
USER app

EXPOSE 8000

# 0.0.0.0 so the app accepts connections from outside the container. No --reload here.
CMD ["uvicorn", "capstone.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
