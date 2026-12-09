# 05 — System Context (C4 Level 1)

<!-- mermaid:system-context.mmd -->
```mermaid
%% C4 Level 1 - System Context: NT-style Client Onboarding Agent
flowchart LR
    classDef person fill:#08427b,stroke:#052e56,color:#fff
    classDef system fill:#1168bd,stroke:#0b4884,color:#fff
    classDef ext fill:#999999,stroke:#6b6b6b,color:#fff

    analyst["Onboarding Analyst<br/>[Person]<br/>Reviews exceptions, fixes mappings"]:::person
    lead["Onboarding Lead<br/>[Person]<br/>Approves go-live"]:::person
    clientops["Client Operations Contact<br/>[Person]<br/>Uploads custodian files"]:::person
    auditor["Auditor<br/>[Person]<br/>Read-only audit access"]:::person
    admin["Platform Admin<br/>[Person]<br/>Config, roles, target schema"]:::person

    system["Client Onboarding Agent<br/>[Software System]<br/>Profiles, maps, transforms, validates<br/>and exports historical transaction data"]:::system

    idp["Microsoft Entra ID<br/>[External System]<br/>Identity provider, OIDC"]:::ext
    llm["Claude via Microsoft Foundry<br/>[External System]<br/>LLM - Anthropic as independent processor"]:::ext
    custodian["Prior Custodian Files<br/>[External Source]<br/>CSV / XLSX exports, varied formats"]:::ext
    reporting["NT Reporting Platform<br/>[External System]<br/>Front Office Solutions - consumes standard format"]:::ext
    m365["Microsoft 365<br/>[External System]<br/>Excel / SharePoint hand-off - optional"]:::ext

    clientops -- "Uploads files via HTTPS" --> system
    analyst -- "Reviews and corrects rows" --> system
    lead -- "Approves go-live" --> system
    auditor -- "Reads audit trail" --> system
    admin -- "Manages config and roles" --> system
    custodian -. "Files delivered by client" .-> clientops

    system -- "Authenticates users - OIDC" --> idp
    system -- "Mapping proposals - masked samples only" --> llm
    system -- "Exports approved standard-format data" --> reporting
    system -. "Optional review workbook" .-> m365
```
<!-- /mermaid -->

## Actors

| Actor | Type | Interaction |
|---|---|---|
| Client Operations Contact | Person | Uploads custodian export files |
| Onboarding Analyst | Person | Reviews the mapping and exceptions, corrects rows |
| Onboarding Lead | Person | Approves go-live (cannot be the same person as the reviewer) |
| Platform Admin | Person | Target schema, reference data, role assignment |
| Auditor | Person | Read-only audit and approval history |

## External systems

| System | Direction | Protocol | Notes |
|---|---|---|---|
| Microsoft Entra ID | Outbound | OIDC / OAuth 2.0 | Corporate identity, MFA, app roles |
| Claude via Microsoft Foundry | Outbound | HTTPS (private endpoint) | Receives only masked samples and column metadata |
| Prior custodian files | Inbound (via user) | File upload | CSV/XLSX; no direct custodian integration in scope |
| NT Reporting Platform (Front Office Solutions) | Outbound | File drop / API [OPEN Q-6] | Consumes the approved standard-format export |
| Microsoft 365 (Excel/SharePoint) | Outbound, optional | Graph API | Review workbook hand-off; [FACT] the real NT agent integrates with Excel and SharePoint |

## System responsibility (one sentence)

Turn heterogeneous historical transaction files into validated, standard-format data with the smallest possible amount of human effort and a complete audit trail.
