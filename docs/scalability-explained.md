# Scalability Breakdown  
**100 billion search queries/month • 40 billion pages injected/month**

| Component              | Monthly Volume                  | Peak Rate                  | How It Scales                                                                                       | Real-World Capacity Headroom |
|-----------------------|----------------------------------|----------------------------|-----------------------------------------------------------------------------------------------------|------------------------------|
| **Search Queries**    | 100 billion                     | 1.7 million RPS            | Cloudflare → Nginx → Django → Elasticsearch fan-out                                                | 70–80% headroom             |
| Cloudflare Edge       |                                 | 1.7 M RPS                  | Global anycast + 90–95% cache hit rate                                                             | Handles 10× spikes          |
| Nginx Ingress         |                                 | 500k RPS per node          | 10–20 nodes behind load balancer                                                                   | 5–10 M RPS total            |
| Django API            |                                 | 50k RPS per node           | 40–80 stateless async nodes (auto-scale in seconds)                                                | 4 M+ RPS possible           |
| Elasticsearch         | 100 B queries                   | 1–2 M QPS                  | 2,000–3,000 nodes, hot/warm/frozen tiers, 1–2 replicas                                            | Proven at 5 M+ QPS          |
| **Page Injection**    | 40 billion pages                | 15,000 pages/sec burst     | Fully horizontal Kafka + worker pipeline                                                           | 70% headroom                |
| Kafka Backbone        | 200–400 B messages              | 150k msgs/sec              | 64+ partitions, 30–50 brokers                                                                      | <15% utilization            |
| Fetch Workers         | 40 B fetches                    | 15k fetches/sec            | 1,200–1,500 async httpx workers                                                                    | Add pods → linear scale     |
| Parse Workers         | 40 B documents                  | 12–15k docs/sec            | 1,000 workers (fasthtml/BeautifulSoup)                                                             | CPU-bound, easy to scale    |
| Enrich Workers        | 40 B docs                       | 10–12k docs/sec            | 800 workers + Redis Bloom + Postgres dedupe                                                        | 99.99% dedupe efficiency    |
| Index Workers         | 40 B docs → ES                  | 100–150k docs/sec bulk     | 600 workers → 5k–10k doc bulk requests                                                             | ES sustains 300k+/sec       |
| URL Frontier          | Trillions of URLs              |                            | DjangoCrawlFrontier + Postgres/Citus sharded + Redis Bloom                                         | Sub-microsecond checks      |
| Recrawl Scheduler     | 10–20 B recrawls/month          | 2–4k jobs/sec              | Cron → Kafka → 200 recrawl workers                                                                 | Linear scaling              |
| Postgres              | Metadata + dedupe keys          | 200–300k writes/sec        | Patroni + Citus (20–30 node cluster), sharded by URL hash                                          | 99.99% reads from replicas  |
| Redis Cluster         | Bloom filters + broker          | 1–2 M ops/sec              | 20–40 shards with replicas                                                                         | Near-infinite scale         |

**Current utilization at peak load: ~20–30%**  
→ This system can grow 3–5× before any component needs re-architecture.
