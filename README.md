# Application Web Temps Réel – Liste partagée

Application minimaliste développée pour l'examen final de Développement d'Applications Web Temps Réel. Elle permet de partager une liste d'items entre plusieurs onglets du navigateur, avec synchronisation instantanée, authentification basique et monitoring intégré.

## Démarrage rapide

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip  # aucune dépendance externe n'est requise
python server.py
```

Ouvrir ensuite `http://localhost:8000` dans deux onglets pour observer la synchronisation. Le serveur WebSocket écoute sur `ws://localhost:8765`.