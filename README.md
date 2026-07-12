# ⚽ footballBackend

<p align="center">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/Nginx-009639?style=for-the-badge&logo=nginx&logoColor=white" alt="Nginx">
  <img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
</p>

A high-performance, production-ready **FastAPI** backend for a football-focused web service. This repository features a comprehensive, multi-layered security infrastructure designed to handle high traffic, filter malicious actors, and protect database layers.

---

## 🔒 Production-Grade Security Infrastructure

The core architecture prioritizes application resilience and strict data sanitization through automated middleware and low-level proxying.

### 1. Advanced Anti-DDoS & Rate Limiting
* **Multi-Layer Throttling:** Dual-layer rate limiting configured via application-level FastAPI custom middlewares and connection limits at the Nginx reverse proxy level.
* **Automated IP Banning:** Dynamically tracks abuse parameters; logs and automatically blocks violating client IPs.
* **Proxy-Aware Tracking:** Evaluates the `X-Forwarded-For` headers to accurately map client sources.

### 2. Strict SQL Injection (SQLi) & Attack Defense
* **ORM Protection:** Database mutations leverage the SQLAlchemy ORM layer to prevent direct SQL string concatenation.
* **Input Sanitization:** Inbound strings are proactively evaluated against threat patterns (e.g., `UNION`, `DROP`, `SELECT`, `OR 1=1`).
* **XSS/CSRF Prevention:** Includes HTML sanitization using `bleach` and strict header validation (Origin/Referer).
* **Hardened Security Headers:** Enforces `nosniff`, `DENY` frames, and `Content-Security-Policy`.

---

## 🏗️ Project Structure

```text
./
├── api/                  # API routes, middleware, security filters
├── bot/                  # Telegram Bot integration
├── database/             # SQLAlchemy ORM schemas
├── nginx/                # Rate-limiting & reverse-proxy configuration
├── scripts/              # Setup, cleanup, and helper scripts
├── docker-compose.yml    # App, db, and nginx orchestrator
└── main.py               # Main application entry point
```

---

## 🚀 Deployment & Local Setup

### 1. Prerequisites
Ensure you have **Python 3.10+** and **Docker Compose** installed.

### 2. Running with Docker Compose (Recommended)
```bash
docker compose up --build -d
```

### 3. Local Manual Development
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 main.py
```

---

## 📊 Security Logs & Monitoring
All intercepted threat indicators (SQLi, DDoS, etc.) are logged in `logs/api.log`.
