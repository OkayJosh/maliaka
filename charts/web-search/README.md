# Web Search Helm Chart

Helm chart for deploying the Web Search MVP (Django API, Kafka workers, Elasticsearch client, React frontend) to Kubernetes. Default values target a Minikube cluster with Bitnami dependencies installed locally.

## Prerequisites
- Minikube running with enough memory/CPU for ES, Kafka, Postgres, Redis.
- Images built and loaded into Minikube (no registry needed):
  - `minikube image build -t web-search-backend:dev backend`
  - `minikube image build -t web-search-frontend:dev frontend`
- Dependencies (single-node):
  - Postgres: `helm upgrade --install pg bitnami/postgresql --set auth.postgresPassword=search_password,auth.username=search_user,auth.password=search_password,auth.database=search_db`
  - Redis: `helm upgrade --install redis bitnami/redis --set replica.replicaCount=0`
  - Kafka: `helm upgrade --install kafka bitnami/kafka --set controller.replicaCount=1,broker.replicaCount=1,listeners.client.protocol=PLAINTEXT`
  - Elasticsearch: `helm upgrade --install es elastic/elasticsearch --set replicas=1,minimumMasterNodes=1,antiAffinity=soft`

## Install
```bash
helm upgrade --install web-search charts/web-search -f charts/web-search/values-minikube.yaml
```

## Access
- API: `kubectl port-forward svc/web-search-backend 8000:8000`
- Frontend: `kubectl port-forward svc/web-search-frontend 5173:5173`

## Tuning
- Adjust replicas under `components.*.replicas`.
- Attach HPAs per component (fetch/parse/enrich/index) keyed to CPU or custom Kafka lag metrics.
- Update `config.env` for service hostnames or topic names to mirror cluster reality.
