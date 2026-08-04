# ⛽ Prix Carburants France

Suivi en temps réel des **prix des carburants dans toutes les stations-service de France** (~10 000 stations) et du **cours du baril de Brent**, avec des graphiques interactifs.

## ✨ Fonctionnalités

- **Collecte autonome** : prix de toutes les stations (fichier officiel du gouvernement, mis à jour en continu) + cours du baril Brent (Yahoo Finance)
- **Historique** : prix moyens journaliers par carburant depuis janvier 2026 (backfill du fichier annuel officiel, 213 jours)
- **6 carburants** : Gazole, SP95, SP98, E10, E85, GPLc
- **Graphiques interactifs** (Chart.js) :
  - Évolution des prix moyens à la pompe (7 j / 30 j / 90 j / 1 an)
  - Cours du baril de Brent vs prix à la pompe
- **Carte de France** (Leaflet) : 200 meilleurs prix par carburant, colorés du meilleur au pire
- **Classement** : top 3 des stations les moins chères par carburant
- **API REST JSON** : snapshot, historique, stations (filtres par CP/ville), baril

## 🏗️ Architecture

```
carburants-france/
├── collect/
│   └── collector.py      # Collecteur : roulez-eco (stations) + Yahoo (baril) → SQLite
├── web/
│   ├── app.py            # API Flask + rendu de la page
│   ├── static/           # style.css, app.js (Chart.js + Leaflet)
│   └── templates/        # index.html
├── data/                 # Base SQLite (volume Docker)
├── Dockerfile
├── docker-compose.yml    # app web + conteneur de collecte (toutes les 30 min)
└── collect.sh            # Alternative cron système
```

### Base de données (SQLite)

| Table | Contenu |
|---|---|
| `stations` | adresse, ville, CP, lat/lon, type (route/autoroute), automate 24/24 |
| `prix` | prix par station/carburant, daté (snapshots) |
| `historique` | prix moyens/min/max journaliers par carburant |
| `baril` | cours du Brent par jour |
| `collect_log` | journal des collectes |

## 🚀 Démarrage

### Local (dev)

```bash
# 1. Collecte initiale : snapshot complet + cours du baril
python3 collect/collector.py --init

# 2. Backfill de l'historique annuel (une fois, ~30 s)
python3 collect/collector.py --backfill

# 3. Serveur web
pip install -r requirements.txt
gunicorn --bind 0.0.0.0:5001 --chdir web app:app
```

### Docker (prod)

```bash
docker compose up -d --build
```

- `carburants-app` : serveur web (Gunicorn, port 5001)
- `carburants-cron` : collecte toutes les 30 minutes (`--init` au démarrage, puis boucle)

### Cron système (alternative au conteneur de collecte)

```cron
30 * * * * /home/ubuntu/carburants-france/collect.sh >> /var/log/carburants-collect.log 2>&1
```

## 📡 API

| Endpoint | Description |
|---|---|
| `GET /api/snapshot` | Dernier snapshot : prix moyens, min, max, nb de stations par carburant |
| `GET /api/historique?jours=30` | Évolution des prix moyens (séries par carburant) |
| `GET /api/baril?jours=90` | Cours du baril Brent (USD) |
| `GET /api/stations?carburant=Gazole&cp=63&limit=200` | Stations avec prix (filtres CP/ville) |
| `GET /api/villes?q=clerm` | Autocomplete de villes (nb de stations par ville) |
| `GET /api/geo?ville=Clermont-Ferrand` | Géocode une ville (centroïde de ses stations) |
| `GET /api/trajet?a_lat=48.85&a_lon=2.34&b_lat=43.29&b_lon=5.36&carburant=Gazole&conso=6` | Simulateur de trajet : itinéraire OSRM réel, stations le long du parcours, coût au prix national vs optimisé, économie estimée, top stations |
| `GET /api/villes_top?carburant=Gazole` | Top 10 villes les moins chères (≥ 3 stations) |
| `GET /api/nearby?lat=45.77&lon=3.08&carburant=Gazole&litres=50&conso=6&rayon=25` | Station la plus rentable autour d'une position : coût total = litres × prix + aller-retour × conso/100 × prix, trié par coût croissant, avec la plus proche, la moins chère et l'économie réalisée |
| `GET /api/station?id=123&carburant=Gazole&jours=365` | Historique des prix d'une station (un point par changement de prix, depuis le fichier annuel + collectes) |
| `GET /api/departements` | Prix moyen par département (dernier snapshot, Corse 2A/2B, DOM regroupés) |
| `GET /api/top_series` | Top 3 stations par carburant + série journalière de prix (30 j) pour sparklines |
| `GET /api/stats?jours=30` | Agrégat complet pour la page d'accueil |
| `GET /api/collectes` | Journal des collectes |

## 📊 Sources de données

| Source | Données | Licence |
|---|---|---|
| [donnees.roulez-eco.fr](https://donnees.roulez-eco.fr/opendata/instantane) | Prix des carburants (fichier instantané + annuel), données officielles des stations françaises | Licence Ouverte (Etalab) |
| [Yahoo Finance](https://finance.yahoo.com/quote/BZ=F/) | Cours du baril de Brent (BZ=F) | Données publiques |

## ⚙️ Notes techniques

- **Format des coordonnées** : le fichier officiel fournit lat/lon × 100 000 (ex. `5004475` → `50.04475`)
- **Fichier annuel** : `PrixCarburants_annuel_2026.xml` (~259 Mo décompressé, 3,3 M d'événements de prix) — le backfill effectue un balayage incrémental O(n) pour construire les moyennes journalières sans charge mémoire excessive
- **Historique station par station** : table `historique_stations` (2,8 M points) — chaque événement de prix du fichier annuel devient un point daté ; à chaque collecte, un point n'est ajouté que si le prix a changé (idempotent)
- **Baril** : pas de cotation les week-ends/jours fériés — le collecteur conserve la dernière cote
- **SQLite en mode WAL** : lectures web concurrentes pendant les écritures de collecte
- **Chiffres affichés** : prix moyens pondérés par le nombre de stations déclarantes
