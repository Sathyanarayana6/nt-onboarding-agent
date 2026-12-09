# Client Onboarding Agent — Architecture Documentation

A portfolio-scale version of the Northern Trust (NT) AI client onboarding agent, announced with Microsoft in November 2026. This package covers two views:

- **MVP view**: what will actually be built and demoed.
- **Production view**: how the same design runs at NT scale on Azure.

## Labels used throughout

| Label | Meaning |
|---|---|
| **[FACT]** | Verified from a public source listed in `01-project-overview.md` |
| **[ASSUMPTION]** | A reasonable assumption, not confirmed. Must be validated before production |
| **[REC]** | An architect recommendation (a decision we are proposing) |
| **[OPEN]** | An unresolved question that needs an owner and an answer |

## Reading order

| # | Document | Audience |
|---|---|---|
| 01 | [Project overview](01-project-overview.md) | Everyone |
| 02 | [Requirements analysis](02-requirements-analysis.md) | Architecture board, product |
| 03 | [Architecture overview](03-architecture-overview.md) | Architecture board, engineering leads |
| 04 | [Technology stack](04-technology-stack.md) | Engineering leads |
| 05 | [System context (C4 L1)](05-system-context.md) | Everyone |
| 06 | [Containers (C4 L2)](06-container-architecture.md) | Engineering, DevOps |
| 07 | [Components (C4 L3)](07-component-architecture.md) | Developers |
| 08 | [Deployment](08-deployment-architecture.md) | DevOps, cloud platform |
| 09 | [Data architecture](09-data-architecture.md) | Data, security, developers |
| 10 | [Integration](10-integration-architecture.md) | Engineering, integration |
| 11 | [Security](11-security-architecture.md) | Security architects |
| 12 | [Scalability and resilience](12-scalability-and-resilience.md) | SRE, architecture board |
| 13 | [DevOps and operations](13-devops-and-operations.md) | DevOps, SRE |
| 14 | [Risk and gap analysis](14-risk-and-gap-analysis.md) | Architecture board |
| 15 | [Architecture decisions](15-architecture-decisions.md) | Everyone |

Diagrams live in [`diagrams/`](diagrams/) as Mermaid source (`.mmd`) and are embedded in the documents. [`architecture-diagrams.html`](architecture-diagrams.html) shows all ten rendered on one page; open it in a browser. ADRs live in [`adr/`](adr/).

## One-paragraph summary

New institutional clients arrive with years of transaction history exported from their previous custodian, each in a different format. Today, analysts map and clean that data by hand. The agent profiles each file and asks an LLM (Claude through Microsoft Foundry, which sees only masked samples) to **propose** a column mapping and transform rules. An analyst approves the mapping on first use. The approved mapping is then applied **deterministically** to every row, the rows are validated, and low-confidence rows are routed to an analyst. A lead approves go-live, and the data is exported in NT's standard format. Every step is written to an append-only audit log. The architecture is a **modular monolith with one async worker**, deployed on **Azure Container Apps**, with no microservices.
