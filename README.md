# 🔬 LFR-AI: Lead-Cooled Fast Reactor AI Platform

**LFR-AI** is a state-of-the-art research and analysis platform for **Lead-Cooled Fast Reactors (LFRs)**. The project integrates advanced AI workflows (RAG, Fine-tuning), high-fidelity nuclear simulations (OpenMC), and distributed data management into a modular microservices architecture. By bridging the gap between complex nuclear physics and actionable AI insights, LFR-AI accelerates innovation in next-generation reactor design.

---

## 🚀 Caracteristici Principale

- **RAG System (Retrieval-Augmented Generation)**: Interogarea bazei de cunoștințe tehnice folosind modele de embedding (`e5-base-v2`) și reranking (`bge-reranker-base`).
- **Nuclear Orchestrator**: Gestionarea joburilor pentru simulări neutonice, colectarea metricilor și antrenarea modelelor.
- **Data Ingestion Pipeline**: Ingestie automată de date din surse externe (arXiv, OSTI) sau fișiere locale în MinIO.
- **Model Serving**: Interfață pentru încărcarea și testarea adapterilor LoRA finetunați pe date nucleare.
- **Data Quality & Synthetic Data**: Generarea de date sintetice prin copule Gaussiene și validarea calității datelor (DQ).
- **Interfețe Multiple**: Console administrative în Next.js și interfață interactivă AI în Gradio.

---

## 🏗️ Arhitectură Sistem

Sistemul este compus din următoarele componente:

| Serviciu | Tehnologie | Descriere |
| :--- | :--- | :--- |
| **API Gateway** | FastAPI | Punctul central de acces și orchestratorul de joburi. |
| **Console UI** | Next.js | Panoul de control administrativ pentru gestionarea joburilor. |
| **Gradio Demo** | Gradio | Interfață interactivă pentru Q&A și testarea modelelor. |
| **Vector DB** | Qdrant | Stocarea și căutarea semantică a vectorilor. |
| **Object Store** | MinIO | Stocarea PDF-urilor, textelor procesate și a modelelor. |
| **Message Queue** | Redis | Gestionarea cozilor de procesare (ingestion, RAG, training, etc.). |
| **Database** | PostgreSQL | Stocarea metadatelor și a structurilor de date tradiționale. |

---

## 🛠️ Instalare și Pornire

### Cerințe de Sistem
- Docker și Docker Compose
- Minim 16GB RAM (recomandat 32GB pentru modelele LLM)
- Cheie API OpenAI (opțional, pentru generarea de răspunsuri RAG)

### Pași pentru pornire
1. Clonează repository-ul:
   ```bash
   git clone https://github.com/soringet/lfr-ai.git
   cd lfr-ai
   ```

2. Configurează mediul `.env`:
   ```bash
   cp .env.example .env
   # Adaugă cheile necesare în .env
   ```

3. Pornește întreaga infrastructură:
   ```bash
   docker-compose -f infra/docker-compose.yml up -d --build
   ```

---

## 🌐 Porturi și Acces

Odată ce containerele sunt active, poți accesa serviciile la următoarele adrese:

- **LFR-AI Console**: `http://localhost:3000`
- **AI Gradio Interface**: `http://localhost:7860`
- **FastAPI Swagger Docs**: `http://localhost:8080/docs`
- **MinIO Console**: `http://localhost:9001` (User: `minio`, Parolă: `minio12345`)
- **Qdrant Dashboard**: `http://localhost:6333/dashboard`

---

## 📂 Structura Proiectului

```text
lfr-ai/
├── apps/
│   ├── api/            # Backend principal (FastAPI)
│   ├── ui/             # Frontend Next.js & Gradio
│   ├── workers/        # Computație distribuită (RAG, Simulation, Training)
│   └── serving/        # Inference logic pentru LLMs
├── configs/            # Configurații YAML pentru fluxurile de lucru
├── data/               # Volume persistente Docker
├── infra/              # Dockerfiles și Docker-compose
├── shared/             # Cod comun (config, utilitare, storage logic)
└── weights/            # Cache pentru modele și adapteri
```

---

## 👨‍💻 Dezvoltare

Pentru a adăuga un worker nou:
1. Creează un director în `apps/workers/`.
2. Implementează logica de procesare a cozii folosind `shared.job_status`.
3. Adaugă serviciul în `infra/docker-compose.yml`.

---

## ⚖️ Licență
Acest proiect este dezvoltat pentru cercetare în domeniul energiei nucleare și AI. Consultați fișierul `LICENSE` pentru detalii suplimentare.
