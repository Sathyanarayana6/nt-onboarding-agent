# Azure demo deploy plan (not deployed)

Goal: a low-cost, short-lived public demo of the MVP for the interview, not the production
design (that is [08-deployment-architecture.md](architecture/08-deployment-architecture.md)).
**Nothing here has been run. Deploying creates billable resources and needs an explicit go-ahead.**

## Shape

| Piece | Azure service | Demo setting | Why |
|---|---|---|---|
| Images | Azure Container Registry | Basic | Holds the api/worker and web images |
| API + worker | Azure Container Apps (Consumption) | api min 0 to max 1; worker exactly 1 | api scales to zero when idle; the worker polls the Postgres queue, so it cannot wake from zero on an event and stays at 1 |
| Web | Container App (nginx image) or Static Web Apps Free | 1 replica / free tier | The SPA is static files |
| Database | Azure Database for PostgreSQL Flexible Server | Burstable B1ms, 32 GB, no HA | Smallest SKU that runs the queue and audit chain |
| Files | Storage account, Blob | LRS, Hot, containers `raw` and `exports` | Replaces Azurite; same connection-string port |
| Secrets | Key Vault | Standard | Database URL, storage string, Anthropic key |
| Logs | Log Analytics | Pay as you go, low daily ingestion cap | Container Apps needs a workspace |
| LLM | Fake by default | `ONB_LLM_PROVIDER=fake` | No model spend unless switched on |

Auth stays the dev token stub (`ONB_AUTH_MODE=dev_stub`), so the demo must not hold real data and
should sit behind an IP allow-list on the ingress, or be torn down after the interview. Entra ID
sign-in is the production design and is out of scope for the demo.

## Cost (estimate to confirm in the Azure pricing calculator before deploying)

The fixed cost is mostly the Postgres server and the registry; Container Apps on Consumption cost
close to nothing while scaled to zero. Expect roughly the price of a B1ms server plus a Basic
registry per month, a few dollars more for storage and logs. These are not quoted prices: check
the calculator for the chosen region on the day. Stopping the Postgres server when not in use
(it can be stopped for up to 7 days) and deleting the resource group afterwards keeps the total
to the days it actually runs. A budget alert on the resource group is step 1 of the deploy.

## Steps (when approved)

1. `az group create -n rg-onb-demo -l <region>`; add a budget with an email alert.
2. Create ACR, build and push `api` and `web` images (`az acr build`).
3. Create Postgres Flexible Server (B1ms, public access limited to the Container Apps outbound
   IPs) and the database; create the storage account and the two containers; create Key Vault and
   store the three secrets.
4. Create the Container Apps environment with Log Analytics; deploy `api` (runs
   `alembic upgrade head` on start, as in Compose), `worker` and `web`, with secrets from Key Vault
   through a managed identity.
5. Restrict `web` and `api` ingress to an IP allow-list; smoke-test the demo script with the fake
   LLM.
6. Tear down: `az group delete -n rg-onb-demo` after the interview.

Bicep would replace the `az` commands for a repeatable deploy; for a one-off demo the CLI steps
are enough and easier to review.

## Open points before deploying

- Region, budget ceiling and how long it stays up.
- Whether to switch on the real model for the demo (needs the key in Key Vault and a spend cap).
- Whether a public URL is wanted at all, or a recorded walkthrough of the local stack is enough.
