# 01 — Project Overview

## 1. Discovery report

**Repository state [FACT]:** This is a new project. No source code, infrastructure-as-code, Dockerfiles, CI/CD pipelines or existing services exist yet. So there is no technical debt, and no existing patterns to keep. Everything in this package is a target design. Nothing here describes something already implemented.

**Source of the problem statement [FACT]:** On 9 November 2026, Northern Trust and Microsoft announced an AI agent for client onboarding on NT's Front Office Solutions platform. Public facts:

- It converts clients' historical transaction records into a format that NT's reporting systems accept.
- Data preparation time dropped by about **83%** (about 2.5 weeks to about 3 days, per one secondary source).
- First-pass quality was a **96.5% F1 score**.
- Analysts still review outputs, resolve exceptions and validate data before go-live.
- It is built on **Microsoft Azure** and works with Excel and SharePoint.
- Client data stays within NT and is **not used to train external models**.

Sources:
- Microsoft Source, 9 Nov 2026: https://news.microsoft.com/source/2026/11/09/northern-trust-and-microsoft-frontier-company-collaborate-to-transform-client-onboarding-through-ai/
- NT Front Office Solutions: https://www.northerntrust.com/what-we-do/asset-servicing/front-office-solutions
- NT technology careers: https://northerntrust.com/about-us/careers/technology-careers

**What is NOT known [OPEN]:** NT's internal standard reporting schema, its actual volumes, its internal systems, and how the real agent is built internally. This design does not claim to reproduce NT's implementation. It is an independent design for the same business problem.

## 2. Business problem

When an institutional client (a pension fund, endowment or asset manager) moves its assets to NT, NT must load years of that client's **historical transactions** so that performance, accounting and reporting are continuous from day one. The data arrives as exports from the **previous custodian**. Every custodian uses different column names, date formats, sign conventions, transaction codes and security identifiers. Mapping and cleaning this is slow, manual and error-prone.

## 3. Business value for NT

| Value | Mechanism |
|---|---|
| **Faster time-to-revenue** | Custody and servicing fees start when the client goes live. Weeks become days. |
| **Analyst capacity** | Analysts review exceptions instead of mapping every column, so the same team onboards more clients. |
| **Lower operational risk** | Deterministic transforms plus validation rules catch errors that manual mapping misses. A full audit trail exists. |
| **Better client experience** | Fewer rounds of "please resend this file" before go-live. |
| **Reusable knowledge** | An approved mapping for a custodian is reused, so the next client from the same custodian is faster still. |

## 4. Personas

| Persona | Goal | Key actions |
|---|---|---|
| **Client Operations Contact** | Get the client's data in | Uploads custodian files, answers data questions |
| **Onboarding Analyst** | Clean, correct data | Reviews proposed mapping, fixes flagged rows |
| **Onboarding Lead** | Safe go-live | Approves go-live (maker-checker) |
| **Platform Admin** | Keep the platform configured | Manages the target schema, roles and reference data |
| **Auditor** | Prove control | Reads the audit trail and approvals (read-only) |

## 5. Scope

**In scope:** file upload (CSV, XLSX); profiling; LLM-proposed mapping; deterministic transformation; validation; confidence scoring; analyst review; lead approval; export in a standard format; audit log; evaluation harness (F1 score).

**Out of scope (MVP):** direct custodian API or SWIFT feeds; PDF or scanned statements; positions and corporate-action reconstruction; multi-region active-active; billing.

## 6. Two views

| | MVP | Production |
|---|---|---|
| Purpose | Build, demo, interview talking point | Show the design holds at NT scale |
| Hosting | Docker Compose on a laptop | Azure Container Apps, private networking |
| Queue | Postgres table (`SKIP LOCKED`) | Azure Service Bus with DLQ |
| Auth | Entra ID dev tenant, or a local stub | Entra ID with MFA and Conditional Access |
| LLM | Anthropic API (dev) or Foundry | Claude in Microsoft Foundry (Azure-hosted option), masked samples only; data boundary to confirm (Q-7) |
| Data | Synthetic custodian files + a golden set | Real client data, CMK encryption |
