# Image du tableau de bord + page « Ask the data ». Conçue pour un Space Hugging Face (Docker, port 7860,
# utilisateur 1000) ; fonctionne tel quel sur tout hébergeur de conteneurs.
#   docker build -t ai-unit-economics .
#   docker run -p 7860:7860 -e ANTHROPIC_API_KEY=... ai-unit-economics
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Hugging Face lance les conteneurs avec l'utilisateur 1000
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --user -r requirements.txt

COPY --chown=user config config
COPY --chown=user src src
COPY --chown=user snapshot snapshot

# Mesures : copie en lecture seule dans l'image ; l'agent n'écrit que data/analysis.db.
# Le dossier data est créé ici (propriétaire : user) pour qu'un volume monté dessus soit inscriptible :
#   docker run -v aue-data:/home/user/app/data ...  -> analysis.db survit aux redémarrages
RUN mkdir -p data
ENV AUE_DB=snapshot/telemetry.db
EXPOSE 7860
CMD ["streamlit", "run", "src/dashboard.py", "--server.port=7860", "--server.address=0.0.0.0", "--server.headless=true"]
