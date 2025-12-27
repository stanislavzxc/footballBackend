# ⚽ Football Booking System - Production
# Multi-stage build for frontend and backend

# Stage 1: Build frontend
FROM node:18-alpine AS frontend-builder

WORKDIR /frontend

# Copy frontend package files
COPY frontend/package*.json ./
RUN npm ci

# Copy frontend source and build
COPY frontend/ ./
RUN npm run build

# Stage 2: Production backend with built frontend
FROM python:3.12-slim

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app
ENV ENVIRONMENT=production

# Set work directory
WORKDIR /app

# Install system dependencies
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        postgresql-client \
        gcc \
        python3-dev \
        libpq-dev \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Create non-root user
RUN adduser --disabled-password --gecos '' --uid 1000 appuser

# Install Python dependencies first (for better caching)
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir gunicorn

# Copy project files
COPY --chown=appuser:appuser . .

# Copy built frontend from frontend-builder stage
COPY --from=frontend-builder --chown=appuser:appuser /frontend/dist ./frontend/dist

# Create necessary directories
RUN mkdir -p logs tmp \
    && chown -R appuser:appuser logs tmp \
    && chmod 755 logs tmp \
    && chmod 777 logs

# Remove development files
RUN rm -rf .git .gitignore .env.example README.md \
    && find . -name "*.pyc" -delete \
    && find . -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

# Switch to non-root user
USER appuser

# Expose port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=30s --start-period=40s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Production startup script
COPY --chown=appuser:appuser scripts/start-prod.sh /start-prod.sh
COPY --chown=appuser:appuser scripts/init_db.py /app/scripts/init_db.py
USER root
RUN chmod +x /start-prod.sh && chmod +x /app/scripts/init_db.py
USER appuser

# Run application with gunicorn in production
CMD ["/start-prod.sh"]