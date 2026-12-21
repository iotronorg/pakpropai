# Development Roadmap

Milestones follow the PRD roadmap phases (ADR‑000). Source: [PRODUCT_ROADMAP](../product/ai-real-estate-agent/PRODUCT_ROADMAP.md).

| Milestone | Phase | Status | Exit criteria (summary) |
|---|---|---|---|
| [M0 Stabilisation](milestones/MILESTONE_00_STABILIZATION.md) | Phase 0 | **Code complete** — awaiting first CI run on Actions | CI green; no plaintext secrets; scrapers off; sandbox exclusion tested; real token accounting; frozen modules off |
| [M1 Core foundation](milestones/MILESTONE_01_CORE_FOUNDATION.md) | Phase 1 | **In progress** (16/18 + T‑1032b‑1 + T‑1092; the rest are release‑gated contracts + subtasks T‑1032a, T‑1032c, T‑1070a–f, T‑1070g‑1; T‑1060 done) | Market/location model, listing v2, RBAC consolidation, API standards |
| [M2 AI agent MVP](milestones/MILESTONE_02_AI_AGENT_MVP.md) | Phase 2 | **In progress** (16/17: all but T‑2072) | Explicit tool runtime, AITrace, durable confirmations, enquiries, viewings |
| [M3 Professional workspace](milestones/MILESTONE_03_PROFESSIONAL_WORKSPACE.md) | Phase 3 | **In progress** (8/11 + T‑3100a/b: T‑3010, T‑3020, T‑3060, T‑3050, T‑3070, T‑3090, T‑3030, T‑3040; T‑3100c waits for the production backfill; owner-blocked T‑3080, T‑3110) | Agency workspace, listing assistant, plans |
| [M4 AI intelligence](milestones/MILESTONE_04_AI_INTELLIGENCE.md) | Phase 4 | **In progress** (6/10: T‑4010, T‑4020, T‑4030, T‑4060, T‑4050, T‑4040; + follow-ups T‑4051, T‑4040d, both done) | RAG, price context, investment, documents |
| [M5 Expansion](milestones/MILESTONE_05_EXPANSION.md) | Phase 5 | **Global launch backlog implemented** (session 44: T‑5101…T‑5108, T‑5014, T‑5016, T‑4070, T‑4080, T‑4100; session 45: non-owner backlog done, packs and Arabic sheet AI-reviewed, ADR‑090). Next: T‑5109 owner inputs and staging per market (PK, AE, GB, US, CA). UAE track first; owner: launch go-ahead, legal review, licence rules, Arabic copy review | Second market (UAE) live by configuration; partners, monetisation |
| [M6 Production readiness](milestones/MILESTONE_06_PRODUCTION_READINESS.md) | cross‑phase | **Code complete** (5/5: T‑6010, T‑6040, T‑6030, T‑6020, T‑6050; hardening KI‑058 + ClamAV in session 40); owner items remain: off-host backups and first drill, pentest, `ENVIRONMENT` + `check_release` per server, proxy `/ws/` rule, ClamAV sizing | Proven restore, load vs NFRs, security review, release flag audit |


## M6 — Production readiness ([MILESTONE_06](milestones/MILESTONE_06_PRODUCTION_READINESS.md))
| ID | Status | P | Task | Notes |
|---|---|---|---|---|
| T‑6010 | [x] | P1 | Backups and restore drill | ADR‑071; owner: off-host storage, install timers, first drill (§71) |
| T‑6020 | [x] | P1 | Load test vs NFR targets | ADR‑074, `docs/runbooks/load-test.md`; KI‑131 fixed; owner: web server choice (KI‑132) |
| T‑6030 | [x] | P1 | Security review pass | ADR‑073, SECURITY_REVIEW.md; owner: external pentest vendor |
| T‑6040 | [x] | P2 | Release check command | ADR‑072; deploy runs it; owner: set `ENVIRONMENT`, run it once per server (§72) |
| T‑6050 | [x] | P2 | Capacity and recovery notes | ADR‑075, `docs/runbooks/capacity.md`; RPO 24 h / RTO 4 h (owner) |
