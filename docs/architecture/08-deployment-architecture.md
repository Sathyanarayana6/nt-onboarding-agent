# 08 — Deployment Architecture

Cloud: **Microsoft Azure** (confirmed decision, in line with NT's own agent [FACT]).

## Production (one region, zone-redundant)

<!-- mermaid:deployment-diagram.mmd -->
```mermaid
%% Deployment - Azure production (one region, zone-redundant). Dev = Docker Compose; Staging = same topology, smaller SKUs.
flowchart TB
    classDef edge fill:#5c2d91,stroke:#3b1d5e,color:#fff
    classDef compute fill:#0078d4,stroke:#005a9e,color:#fff
    classDef data fill:#2f6f9f,stroke:#1f4b6b,color:#fff
    classDef sec fill:#107c10,stroke:#0b5a0b,color:#fff
    classDef ext fill:#999999,stroke:#6b6b6b,color:#fff

    user["NT users - corporate network / VPN"]:::ext
    dns["Azure DNS"]:::edge
    afd["Azure Front Door + WAF<br/>TLS 1.2+, OWASP rules, geo/IP allow-list"]:::edge

    subgraph sub["Azure Subscription: onboarding-prod"]
        subgraph vnet["VNet 10.40.0.0/16"]
            subgraph snet_apim["snet-apim - private"]
                apim["API Management<br/>internal mode<br/>JWT validation, rate limits, versioning"]:::edge
            end
            subgraph snet_app["snet-apps - Container Apps environment, internal"]
                web["web: static SPA<br/>min 2 replicas"]:::compute
                api["api: FastAPI<br/>min 2, HTTP autoscale"]:::compute
                wrk["worker: pipeline<br/>0..N, KEDA scale on queue depth"]:::compute
            end
            subgraph snet_pe["snet-private-endpoints"]
                pg[("PostgreSQL Flexible Server<br/>zone-redundant HA, PITR 35d")]:::data
                sb[("Service Bus Premium<br/>queues + DLQ")]:::data
                st[("Storage Account<br/>Blob, GRS, immutability policy")]:::data
                kv["Key Vault<br/>CMK, secrets"]:::sec
                fdype["Foundry private endpoint<br/>network path only"]:::sec
            end
        end
        mon["Log Analytics + App Insights"]:::sec
        acr["Container Registry<br/>private, signed images"]:::sec
    end

    entra["Microsoft Entra ID"]:::ext
    fdy["Claude via Microsoft Foundry<br/>Azure-hosted option, US data zone<br/>processing location: OPEN Q-7"]:::ext
    rep["NT Reporting Platform<br/>private link"]:::ext

    user --> dns --> afd -- "Private Link origin" --> apim
    apim --> web
    apim --> api
    user -. "OIDC" .-> entra
    api -- "private endpoint" --> pg
    api -- "private endpoint" --> sb
    api -- "private endpoint" --> st
    wrk -- "private endpoint" --> sb
    wrk -- "private endpoint" --> pg
    wrk -- "private endpoint" --> st
    wrk -- "masked samples" --> fdype -.-> fdy
    wrk -- "private link" --> rep
    api -- "managed identity" --> kv
    wrk -- "managed identity" --> kv
    acr -. "image pull" .-> snet_app
    api -. "telemetry" .-> mon
    wrk -. "telemetry" .-> mon
```
<!-- /mermaid -->

| Resource | SKU / setting [REC] | Notes |
|---|---|---|
| Azure Front Door Premium + WAF | OWASP CRS, bot rules, IP allow-list to NT egress ranges | Private Link to the APIM origin |
| API Management | Premium, internal VNet mode | `validate-jwt`, rate limit 100 req/min/user, 500 MB body limit on upload route |
| Container Apps environment | Internal, workload profiles, VNet-integrated | Zone-redundant |
| `web` app | 2 replicas min | Static SPA (nginx) |
| `api` app | 2–10 replicas, HTTP scaling | Managed identity `id-onb-api` |
| `worker` app | 0–20 replicas, KEDA Service Bus scaler | Managed identity `id-onb-worker`; 4 vCPU / 8 GiB [ASSUMPTION] for 5M-row files |
| PostgreSQL Flexible Server | General Purpose D4ds, zone-redundant HA, PITR 35 days, CMK | Private endpoint only |
| Service Bus | Premium, 1 messaging unit | Queues `jobs`, `exports`; max delivery 5 → DLQ |
| Storage account | GRS, versioning, soft delete 30 d, time-based immutability on `raw/` | Containers `raw`, `exports` |
| Key Vault | Premium (HSM keys), purge protection | CMK for Postgres and Storage |
| Microsoft Foundry | Claude model deployment, private endpoint | Data not used for training [ASSUMPTION — confirm contract terms] |
| Log Analytics + App Insights | 90-day hot retention, archive to storage | |
| Container Registry | Premium, private endpoint, content trust | |

### Network

- VNet `10.40.0.0/16`, with subnets `snet-apim`, `snet-apps`, `snet-private-endpoints`.
- No public IPs on data services; public network access is disabled on PostgreSQL, Storage, Key Vault, Service Bus, ACR and Foundry.
- NSGs: `snet-apps` accepts only APIM; `snet-private-endpoints` accepts only `snet-apps`.
- Egress through Azure Firewall [ASSUMPTION — NT hub-spoke landing zone]. Only Entra ID endpoints are allowed outbound.
- DNS: Private DNS zones for every private-link service, linked to the hub.

## Environments

| Environment | Hosting | Data | Differences |
|---|---|---|---|
| **Local / Dev** | Docker Compose: `web`, `api`, `worker`, `postgres`, `azurite` | Synthetic only | Postgres queue; Anthropic API or Foundry dev; auth stub or Entra dev tenant |
| **Staging** | Same Bicep as production, separate subscription | Synthetic + masked copies | Smaller SKUs, no zone redundancy, worker max 3 |
| **Production** | As above | Real client data | Full HA, CMK, change approval |

Each environment gets its own subscription, Key Vault and managed identities. There is no shared credential across environments.

## Infrastructure as Code

- Bicep modules (`network`, `data`, `compute`, `security`, `observability`), with parameter files per environment.
- `az deployment what-if` output is posted on every PR; apply happens only from the pipeline. No manual portal changes (Azure Policy denies them, and drift is detected weekly).
