# Réponses – Partie Théorique

1. **Services cloud temps réel**  
   a) Firebase Realtime DB et Supabase Realtime.
   b) Firebase = NoSQL + écoute d’événements + très scalable ;
      Supabase = SQL + écoute via replication + scalabilité liée au cluster.
   c) Firebase : chat ;
      Supabase : applis métiers structurées.

2. **Sécurité temps réel**  
   a) DDoS → rate limit ;
      token volé → tokens courts ;
      écriture malveillante → règles d’accès.
   b) L’identité garantit que seuls les bons utilisateurs envoient/voient les données.

3. **WebSockets vs Webhooks**  
   a) WebSocket = connexion persistante ;
      Webhook = callback HTTP envoyé côté serveur.
   b) WebSocket : + temps réel / - plus complexe ;
      Webhook : + simple / - pas continu.
   c) Webhook si l’événement est rare ou asynchrone.

4. **CRDT & Collaboration**  
   a) CRDT = structure permettant la fusion automatique d’états distribués.
   b) Exemple : édition collaborative type Google Docs.
   c) Il évite les conflits en garantissant la convergence automatique.

5. **Monitoring temps réel**  
   a) Latence, taux d’erreurs, nombre de connexions.
   b) Prometheus/Grafana : collecte + visualisation en temps réel.
   c) Logs = événements ; traces = parcours ; métriques = valeurs chiffrées.

6. **Déploiement & Connexions persistantes**  
   a) Load balancing doit garder la même instance ; scalabilité nécessite plus de nœuds.
   b) Kubernetes facilite la montée en charge automatique.

7. **Stratégies de résilience client**  
   a) Reconnexion auto, détection de perte, cache local.
   b) Exponential backoff = attendre de plus en plus longtemps entre les tentatives.