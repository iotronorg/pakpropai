# Graph Report - pakpropai  (2026-12-09)

## Corpus Check
- Large corpus: 1286 files · ~642,947 words. Semantic extraction will be expensive (many Claude tokens). Consider running on a subfolder.

## Summary
- 17153 nodes · 43588 edges · 743 communities (446 shown, 297 thin omitted)
- Extraction: 91% EXTRACTED · 9% INFERRED · 0% AMBIGUOUS · INFERRED: 4095 edges (avg confidence: 0.93)
- Token cost: 678,106 input · 0 output

## Community Hubs (Navigation)
- Database Migrations
- AI Models & Tool Confirmation
- Compliance & AI Cost Views
- Test Fixtures & Feature Scoping
- WhatsApp Inbox & Re-engagement
- User Accounts & Auth
- Enquiries & Data Exports
- Leads API & Staff Permissions
- Property Listings API
- Agent Reports & Leaderboards
- Verification, OCR & Config
- Agent Profiles & Approval
- AI Tool Schemas
- AI Provider Backends
- AI Guardrails
- Property Models & Commands
- Organizations, OTP & Masking
- Listing Search Tests
- Kill Switch & Knowledge Views
- WhatsApp Media Pipeline
- Marketplace Campaigns & Org Roles
- Conversation Runtime Tests
- Listing Geo Search
- Lead Pipeline & Enquiry Tool
- Markets Service
- Side-Effect Proposals
- Stripe Payments
- Viewings API & Idempotency
- Escrow Deals
- WhatsApp Router & Feature Flags
- Referrals & Viral Hooks
- ML Dataset PII Scrubbing
- LLM Router & Circuit Breaker
- MFA
- Conversation Store
- AI Kill Switch
- AI Ops & Backend Factory
- Document Upload Scanning
- Moderation Service
- Appointments & Viewings Service
- Viewings Tests
- Listing Lifecycle
- AI Grounding Checker
- Comparison & FX Rates
- Verification Providers
- Moderation Tests
- List Filters & Kill Switch List
- Release Checks & System Config
- Architecture Decisions (ADRs)
- Cloud Files & Data Protection
- Organization Config Overrides
- Org License Validation
- Geocoding
- Location Matching
- Commission Ledger
- Document Compliance Engine
- GDPR Erasure
- Syndication Isolation
- Compliance View Tests
- Org Membership
- membership
- test_audit_pipeline
- ledger
- sessions
- test_deploy_pipeline
- properties/admin
- test_ai_workflow_integration
- preferences/services
- test_membership_contract
- pdf
- client
- agent
- assignment
- nfr
- test_market_registry
- test_campaign_concurrency
- test_celery_tasks
- test_listing_contract
- arabic_review_sheet
- preferences/views
- public_views
- criteria
- test_bi_analytics
- test_field_encryption
- service
- base
- base (2)
- duplicates
- test_appointments
- test_org_registration
- listing_assistant
- test_fbr_calculator
- test_inventory_collision
- pipeline_views
- public_listings
- test_copilot_stream
- conversations/views
- realtime
- test_regional_router
- test_inventory_sync
- state_validator
- test_compliance_filters
- audit
- test_whatsapp_resend
- DEVELOPMENT_TASKS
- test_outbox
- test_listing_analytics
- voice/views
- test_image_uploads
- base (3)
- DEVELOPMENT_TASKS (2)
- KNOWN_ISSUES
- test_webhook_pipeline
- properties/tests
- test_whatsapp_multitenant
- test_fbg_session48
- test_pending_actions
- test_provisioning_e2e
- live
- test_ai_traces
- test_aml_gateway
- locations/models
- crypto
- test_error_envelope
- test_security_pentest
- base (4)
- test_deal_lock
- test_ai_ops
- admin_views
- billing/views
- delivery
- search
- test_follow_up_automation
- test_eval_harness
- test_stripe_identity_provider
- test_tenant_middleware
- offers
- test_circuit_breaker
- test_provisioning_views
- test_search_indexes
- test_voice_pipeline
- docker-compose.monitoring
- test_campaigns
- test_token_budget
- sync_sanctions
- test_malware_scan
- test_outbox_adoption
- test_membership_phase_c
- test_security_rate_limiter
- ARCHITECTURE_DECISIONS
- consumer_journey
- test_fbg_session49
- test_membership_consolidation
- audit/services
- 0030_lead_list_indexes.py
- test_endpoint_matrix
- test_admin_org_management
- test_permission_matrix
- offline
- ai_processor
- follow_ups
- test_observability_middleware
- images
- test_slo
- poi
- test_arabic_places
- payments/tests
- reports/tasks
- test_onfido_provider
- inbound_resilience
- inbox_views
- AI_CAPABILITIES_SPECIFICATION
- test_enquiries
- _tools_listings
- test_faq
- knowledge_store
- test_enquiries (2)
- eval_harness
- celery_tracing
- metrics_collector
- test_observability
- EXISTING_SYSTEM_ASSESSMENT
- PRD_MASTER
- latency_tracer
- test_fbg_whatsapp
- test_stripe_deal_lock
- runtime
- test_campaigns (2)
- test_fbg_admin
- comparison
- test_notifications
- test_auth_password
- test_compliance_filters (2)
- prompts
- test_audit_pipeline (2)
- moderation/tasks
- test_privacy_breach_regression
- test_pii_masking
- regional_router
- test_error_envelope (2)
- price_context
- moderation/views
- test_listing_assistant
- test_size_v2
- test_production_provisioner
- chaos_suite
- FEATURE_GAP_ANALYSIS
- redis_injector
- context
- untrusted
- test_audit_markets
- gateway
- search (2)
- test_outbox_adoption (2)
- DEVELOPMENT_TASKS (3)
- agents/apps.py
- test_token_budget (2)
- ws_origin.py
- performance
- consumers
- harmful-ai-output
- test_report_views
- payments/services
- test_knowledge_rag
- campaigns/views
- metrics
- test_idempotency
- action
- test_agent_dashboard
- test_auth_password (2)
- test_compliance_filters (3)
- test_public_listings
- test_compliance_filters (4)
- test_ai_side_effect_guards
- test_audit_global
- test_reengagement
- test_fbg_session47
- test_message_log
- test_guardrails
- ci
- test_deal_seller_token
- test_grounding
- test_preferences
- test_ai_workflow_integration (2)
- permission_matrix
- re_engagement
- campaign_manager
- test_campaign_manager
- test_aml_gateway (2)
- erasure
- test_outbox (2)
- test_auto_assign
- test_report_tasks
- test_mfa
- test_trust_certificate
- test_voice_barge_in_e2e
- test_openapi_schema
- conversations/admin
- test_market_registry (2)
- slo
- conversations/views (2)
- analytics
- test_price_history
- security/models
- test_copilot_stream (2)
- test_agent_handover
- test_org_knowledge_api
- test_owner_decisions
- test_owner_decisions_s28
- test_slo (2)
- ai/tasks
- audit/views
- test_runbooks
- smoke_test
- test_market_packs
- fx_ecb
- test_fbg_session
- investment
- middleware
- DEVELOPMENT_TASKS (4)
- IMPLEMENTATION_LOG
- /README
- slo-rules.test
- test_billing_views
- test_org_membership
- test_search_indexes (2)
- test_theme_config
- middleware (2)
- financial
- test_duplicates
- permissions
- test_observability (2)
- theme_views
- seed_load_data
- test_mvp_data_protection
- consumers (2)
- db_injector
- ci (2)
- whatsapp_traffic
- test_backups
- test_markets
- test_payment_webhooks_deal_lock
- test_whatsapp_inbound_resilience
- markets/admin
- backfill
- task_views
- test_circuit_breaker_sim
- numbers
- test_agent_handover (2)
- docker-compose.prod
- docker-compose.prod (2)
- API_AND_DATA_REQUIREMENTS
- TECHNICAL_RECOMMENDATIONS
- ai-evals-live
- prometheus
- test_circuit_breaker_sim (2)
- test_guardrails (2)
- test_investment
- test_query_param_validation
- test_unified_contacts
- offer_views
- notifications/views
- api_keys
- test_search_tsv
- test_monthly_reports
- DEVELOPMENT_TASKS (5)
- RISKS_AND_DEPENDENCIES
- ci (3)
- e2e
- test_cross_org_isolation
- test_audit_log_view
- test_audit_trail
- test_billing_webhooks
- test_intent_classifier
- test_sanction_sync
- ai/admin
- compliance_filters
- compliance_filters (2)
- test_compliance_filters (5)
- compliance_service
- inventory/models
- test_listing_schema
- markets/views
- test_api_key_security
- resilience_engine
- test_media_pipelines
- prometheus-alerts
- test_assignment_rules
- test_compliance
- test_copilot_stream (3)
- test_deal_lock (2)
- test_mvp_listings_alerts
- test_org_invites
- test_preferences (2)
- test_prompt_routing
- test_thread_safety
- test_verification_input
- test_companies_house
- public_views (2)
- permissions (2)
- users/models
- docker-compose.prod (3)
- KNOWN_ISSUES (2)
- capacity
- test_agent_performance
- test_api_key_security (2)
- test_billing_markets
- test_thread_safety (2)
- embeddings
- comparison_narrative
- core/admin
- test_observability_middleware (2)
- test_lead_offers
- test_api_key_security (3)
- verification/models
- docker-compose
- docker-compose (2)
- PRODUCT_ROADMAP
- ai-evals-live (2)
- deploy
- test_form_masking
- test_lead_tasks
- test_listing_edit_rights
- test_observability (3)
- test_service_layer
- users/apps
- contract_migrations/README
- agents/models
- pending_views
- knowledge_files
- stripe_service
- push
- sandbox
- ci (4)
- test_backup_upload_s3
- test_circuit_breaker_sim (3)
- test_idempotency (2)
- test_pii_field_allowlist
- test_price_context
- billing/views (2)
- test_backups (2)
- check_system_health
- test_observability_middleware (3)
- permissions (3)
- test_market_registry (3)
- fallbacks
- docker-compose.prod (4)
- KNOWN_ISSUES (3)
- TESTING_STATUS
- EXISTING_SYSTEM_ASSESSMENT (2)
- ai-evals-live (3)
- ci (5)
- test_ae_rent
- test_auth_password (3)
- test_cross_org_isolation (2)
- test_preferences (3)
- test_preferences (4)
- test_preferences (5)
- knowledge_store (2)
- stripe_service (2)
- compliance/views
- middleware (3)
- enquiries/views
- enquiries/views (2)
- queue_monitor
- link_tokens
- ics
- test_production_provisioner (2)
- stub_server
- backups
- prometheus (2)
- api_traffic
- test_ai_evals
- test_compliance_filters (6)
- test_m0_stabilisation
- test_monthly_reports (2)
- test_mvp_listings_alerts (2)
- test_poi
- test_slo (3)
- agents/admin
- test_lead_scoring
- billing/models
- notifications/models
- users/views
- payments/services (2)
- delivery (2)
- docker-compose (3)
- docker-compose.prod (5)
- SESSION_HISTORY
- ci (6)
- deploy (2)
- realtron
- common
- test_api_key_security (4)
- test_licences
- test_m0_stabilisation (2)
- test_org_knowledge_api (2)
- test_pipeline_stages
- test_push_calendar
- test_runbooks (2)
- test_trust_certificate (2)
- vector
- test_celery_tasks (2)
- test_rbac_membership
- test_sepa_payments
- properties/tests (2)
- docker-compose (4)
- docker-compose.prod (6)
- ci (7)
- deploy (3)
- alertmanager
- test_auth_password (4)
- test_compliance_wiring
- test_freelance_profile
- test_markets (2)
- test_mfa (2)
- test_monthly_reports (3)
- test_query_param_validation (2)
- test_rbac_membership (2)
- test_taxonomy_amenities
- confirmation
- middleware (4)
- record_backup_run
- listing_schema
- resilience/views
- whatsapp/views
- docker-compose (5)
- docker-compose (6)
- docker-compose (7)
- test_ai_traces (2)
- test_arabic_search
- test_auth_password (5)
- test_billing
- test_cookie_csrf
- test_fbg_session49 (2)
- test_geo
- test_media_pipelines (2)
- test_pending_actions (2)
- markets
- rotate_field_keys
- slo (2)
- contacts
- organizations/models
- viewings/models
- docker-compose.prod (7)
- docker-compose.prod (8)
- docker-compose.prod (9)
- IMPLEMENTATION_LOG (2)
- IMPLEMENTATION_LOG (3)
- IMPLEMENTATION_LOG (4)
- deploy (4)
- chaos_report_20260525_163338
- deploy (5)
- test_ai_usage_and_cache_policy
- test_api_key_security (5)
- test_cross_org_isolation (3)
- test_cross_org_isolation (4)
- test_deploy_pipeline (2)
- test_document_review
- test_fbg_session47 (2)
- test_fbg_session47 (3)
- test_lead_scoring (2)
- test_load_seed
- test_production_provisioner (3)
- test_public_listings (2)
- test_search_empty
- test_tenant_middleware (2)
- test_viewings
- ingest_knowledge
- 0006_seed_us_ca_places
- markets/apps
- 0002_data_migrate_from_developers
- preferences/tasks
- throttles
- users/admin
- viewings/views
- docker-compose (8)
- docker-compose (9)
- docker-compose.prod (10)
- docker-compose.prod (11)
- docker-compose.prod (12)
- docker-compose.prod (13)
- IMPLEMENTATION_LOG (5)
- IMPLEMENTATION_LOG (6)
- IMPLEMENTATION_LOG (7)
- knowledge
- deploy (6)
- test_audit_pipeline (3)
- test_companies_house (2)
- test_enquiries (3)
- test_knowledge_rag (2)
- test_knowledge_rag (3)
- test_otp_hashing
- test_sandbox_visibility
- 0009_uae_benchmarks
- middleware (5)
- middleware (6)
- seed_staging
- 0004_seed_listing_schemas
- 0006_us_ca_schemas_ae_arabic
- 0033_seed_amenities
- 0053_arabic_search_fold
- properties/serializers
- security/admin
- whatsapp/models
- ARCHITECTURE_DECISIONS (2)
- deploy (7)
- remote_deploy
- restore_drill
- test_audit_trail (2)
- test_backups (3)
- test_cross_org_isolation (5)
- test_deal_lock (3)
- test_knowledge_rag (4)
- test_load_seed (2)
- test_observability (4)
- test_org_config_routes
- test_seed_data
- test_user_admin_routes
- 0006_data_populate_organization_from_parent
- ai/apps
- 0003_populate_benchmarks
- conversations/views (3)
- middleware (7)
- openapi
- leads/apps
- 0008_data_populate_organization
- 0002_seed_markets
- 0007_pk_tax_system_fa2026
- moderation/apps
- organizations/apps
- 0010_populate_memberships
- 0013_data_migrate_housing_society
- 0016_data_migrate_membership_admin_to_org_admin
- 0024_backfill_missing_memberships
- payments/admin
- 0008_data_populate_organization (2)
- 0017_populate_area_sqm
- revoke_sessions
- 0009_data_migrate_admin_platform_roles
- 0010_auth_enhancement
- users/models (2)
- verification/apps
- deploy (8)
- upload_s3
- test_form_masking (2)
- test_fx_ecb
- test_idempotency (3)
- test_owner_decisions_s28 (2)
- test_permission_matrix (2)
- test_poi (2)
- test_taxonomy_amenities (2)
- test_timezones
- test_trust_certificate (3)
- test_worker_queues
- audit/apps
- billing/apps
- config/apps
- conversations/apps
- enquiries/apps
- escrow/admin
- escrow/apps
- geo/apps
- marketplace/apps
- ml/apps
- notifications/apps
- observability/apps
- payments/apps
- preferences/apps
- properties/models
- viewings/apps
- voice/apps
- whatsapp/apps
- backup
- test_listing_schema_v2
- test_public_listings (3)
- merge
- properties/models (2)
- entrypoint.web
- entrypoint.worker
- start
- test

## God Nodes (most connected - your core abstractions)
1. `make_developer()` - 472 edges
2. `Property` - 446 edges
3. `make_user()` - 380 edges
4. `make_property()` - 344 edges
5. `Lead` - 262 edges
6. `make_client()` - 246 edges
7. `make_org()` - 239 edges
8. `Organization` - 192 edges
9. `make_agent()` - 159 edges
10. `OrganizationMembership` - 142 edges

## Surprising Connections (you probably didn't know these)
- `fake_post()` --indirect_call--> `current()`  [INFERRED]
  tests/test_observability.py → apps/leads/pipeline.py
- `_count()` --indirect_call--> `_client()`  [INFERRED]
  scripts/chaos/validators/state_validator.py → apps/whatsapp/delivery.py
- `Recommendation: Redis buffering + Celery autoretry for process_incoming_whatsapp_task` --semantically_similar_to--> `manage.py replay_whatsapp_dead_letters`  [INFERRED] [semantically similar]
  scripts/chaos/reports/chaos_report_20260525_163338.md → docs/runbooks/README.md
- `Recommendation: Redis buffering + Celery autoretry for process_incoming_whatsapp_task` --semantically_similar_to--> `wa_buffer:<org> Redis chat reply buffer (KI-114)`  [INFERRED] [semantically similar]
  scripts/chaos/reports/chaos_report_20260525_163338.md → docs/runbooks/whatsapp-token-expiry.md
- `make_agent()` --uses--> `Agent`  [INFERRED]
  tests/factories.py → apps/agents/models.py

## Import Cycles
- 2-file cycle: `apps/ai/evals/live.py -> apps/ai/evals/offline.py -> apps/ai/evals/live.py`
- 3-file cycle: `apps/ai/confirmation.py -> apps/ai/tool_registry.py -> apps/ai/tools.py -> apps/ai/confirmation.py`
- 4-file cycle: `apps/ai/_tools_deals.py -> apps/ai/confirmation.py -> apps/ai/tool_registry.py -> apps/ai/tools.py -> apps/ai/_tools_deals.py`
- 4-file cycle: `apps/ai/_tools_enquiries.py -> apps/ai/confirmation.py -> apps/ai/tool_registry.py -> apps/ai/tools.py -> apps/ai/_tools_enquiries.py`
- 4-file cycle: `apps/ai/_tools_moderation.py -> apps/ai/confirmation.py -> apps/ai/tool_registry.py -> apps/ai/tools.py -> apps/ai/_tools_moderation.py`
- 4-file cycle: `apps/ai/_tools_preferences.py -> apps/ai/confirmation.py -> apps/ai/tool_registry.py -> apps/ai/tools.py -> apps/ai/_tools_preferences.py`
- 4-file cycle: `apps/ai/_tools_viewings.py -> apps/ai/confirmation.py -> apps/ai/tool_registry.py -> apps/ai/tools.py -> apps/ai/_tools_viewings.py`

## Hyperedges (group relationships)
- **Staged expand/contract schema migrations** — docs_development_architecture_decisions_adr_013, docs_development_architecture_decisions_adr_023, docs_development_architecture_decisions_adr_064, docs_development_development_tasks_t_1070g_2, docs_development_development_tasks_t_1032b_2, docs_development_development_tasks_t_3100c, docs_development_architecture_decisions_expand_contract_pattern [EXTRACTED 1.00]
- **AI assistant safety pipeline (tool runtime, confirmations, grounding, evals, injection defence)** — docs_development_architecture_decisions_adr_029, docs_development_architecture_decisions_adr_030, docs_development_architecture_decisions_adr_032, docs_development_architecture_decisions_adr_043, docs_development_architecture_decisions_adr_044 [INFERRED 0.85]
- **M6 production readiness tasks** — docs_development_milestones_milestone_06_production_readiness_milestone, docs_development_development_tasks_t_6010, docs_development_development_tasks_t_6020, docs_development_development_tasks_t_6030, docs_development_development_tasks_t_6040, docs_development_development_tasks_t_6050 [EXTRACTED 1.00]
- **Ratchet and guard tests that stop regressions growing** — docs_development_testing_status_openapi_budget_ratchet, docs_development_testing_status_pk_literal_ratchet, docs_development_testing_status_guard_tests, docs_development_testing_status_migration_drift_check, docs_development_testing_status_bandit_gate [INFERRED 0.85]
- **Membership consolidation, RBAC and contract work** — docs_development_implementation_log_t_1030_membership_consolidation, docs_development_implementation_log_t_1031_membership_rbac, docs_development_implementation_log_t_1032_membership_contract, docs_development_implementation_log_staged_contract_migrations [EXTRACTED 1.00]
- **AI agent runtime and safety layers** — docs_development_implementation_log_t_1120_llm_router, docs_development_implementation_log_t_2010_explicit_tool_loop, docs_development_implementation_log_t_2012_pending_actions, docs_development_implementation_log_t_2013_grounding_checker, docs_development_implementation_log_t_2070_kill_switch_eval_gate, docs_development_implementation_log_t_2071_indirect_prompt_injection [INFERRED 0.85]
- **Side-effect tool confirmation flow** — docs_product_ai_real_estate_agent_ai_capabilities_specification_tool_registry, docs_product_ai_real_estate_agent_ai_capabilities_specification_pendingaction, docs_product_ai_real_estate_agent_api_and_data_requirements_pending_action_confirm_endpoint, docs_product_ai_real_estate_agent_prd_master_fr_ai_006, docs_product_ai_real_estate_agent_feature_gap_analysis_gap_051 [INFERRED 0.85]
- **Phase 0 critical blockers (scraping, secrets, cache, token accounting, CI)** — docs_product_ai_real_estate_agent_existing_system_assessment_td_01, docs_product_ai_real_estate_agent_existing_system_assessment_td_02, docs_product_ai_real_estate_agent_existing_system_assessment_td_03, docs_product_ai_real_estate_agent_existing_system_assessment_td_04, docs_product_ai_real_estate_agent_existing_system_assessment_td_05, docs_product_ai_real_estate_agent_existing_system_assessment_td_06, docs_product_ai_real_estate_agent_existing_system_assessment_td_07, docs_product_ai_real_estate_agent_product_roadmap_phase_0, docs_product_ai_real_estate_agent_feature_gap_analysis_critical_blockers [INFERRED 0.85]
- **Current WhatsApp AI request pipeline** — docs_product_ai_real_estate_agent_existing_system_assessment_aiservicemanager, docs_product_ai_real_estate_agent_existing_system_assessment_guardrailengine, docs_product_ai_real_estate_agent_existing_system_assessment_semantic_cache, docs_product_ai_real_estate_agent_existing_system_assessment_intentclassifier, docs_product_ai_real_estate_agent_existing_system_assessment_realtronagent, docs_product_ai_real_estate_agent_existing_system_assessment_gemini_afc, docs_product_ai_real_estate_agent_existing_system_assessment_llm_tools [EXTRACTED 1.00]
- **Incident runbooks indexed by alerts** — docs_runbooks_readme, docs_runbooks_llm_outage, docs_runbooks_whatsapp_token_expiry, docs_runbooks_data_incident, docs_runbooks_harmful_ai_output, docs_runbooks_backups, docs_runbooks_capacity [EXTRACTED 1.00]
- **Gated staged contract migrations (N+1/N+2)** — apps_organizations_contract_migrations_readme_0033_drop_admin_user, apps_organizations_contract_migrations_readme_0016_drop_agent_organization_memberships, apps_properties_contract_migrations_readme_0055_drop_listing_v1_columns, apps_properties_contract_migrations_readme_0056_drop_prop_fts_gin, apps_organizations_contract_migrations_readme_contract_blockers_gate, apps_properties_contract_migrations_readme_check_listing_contract [INFERRED 0.85]
- **Backup, drill and lost-server recovery flow** — docs_runbooks_backups_backup_sh, docs_runbooks_backups_upload_s3_sh, docs_runbooks_backups_restore_drill_sh, docs_runbooks_backups_restoring_production, docs_runbooks_capacity_rto_budget, docs_runbooks_deploy_remote_deploy_sh [INFERRED 0.85]

## Communities (743 total, 297 thin omitted)

### Community 0 - "Database Migrations"
Cohesion: 0.01
Nodes (244): Migration, Migration, Migration, Migration, Migration, Migration, Migration, Migration (+236 more)

### Community 1 - "AI Models & Tool Confirmation"
Cohesion: 0.02
Nodes (43): _profile_photo_path(), args_hash(), _execute(), AIInteraction, InteractionType, Meta, PendingAction, Meta (+35 more)

### Community 2 - "Compliance & AI Cost Views"
Cohesion: 0.01
Nodes (119): AICostReportSerializer, AICostReportView, CostRowSerializer, DayRowSerializer, _per(), _range(), AIStopped, LLMUnavailable (+111 more)

### Community 3 - "Test Fixtures & Feature Scoping"
Cohesion: 0.02
Nodes (46): enable_feature(), make_agent(), make_client(), make_deal(), make_developer(), make_lead(), make_membership(), make_org() (+38 more)

### Community 4 - "WhatsApp Inbox & Re-engagement"
Cohesion: 0.02
Nodes (104): _conversations(), GlobalSearchView, _leads(), _listings(), _threads(), is_dashboard_user(), membership_context(), org_role() (+96 more)

### Community 5 - "User Accounts & Auth"
Cohesion: 0.02
Nodes (74): IsOpsAdmin, LoginAccountThrottle, LoginIPThrottle, OtpDailyThrottle, OtpSendThrottle, WhatsAppWebhookThrottle, _register_verify(), PlatformRoleSerializer (+66 more)

### Community 6 - "Enquiries & Data Exports"
Cohesion: 0.02
Nodes (93): generate_data_export(), _more(), process_data_requests(), purge_data_exports(), sync_aml_sanction_lists(), AuditLog, Action, Meta (+85 more)

### Community 7 - "Leads API & Staff Permissions"
Cohesion: 0.02
Nodes (47): is_staff_member(), ExternalPlatformConnectionViewSet, _get_org(), agent_org_ids(), org_agents(), messages_response(), lead_messages(), _agent() (+39 more)

### Community 8 - "Property Listings API"
Cohesion: 0.02
Nodes (52): IsAgentOrAdmin, after_edit(), ExternalInventoryView, external_inventory(), external_inventory_add(), _Base, DescribeView, ExtractView (+44 more)

### Community 9 - "Agent Reports & Leaderboards"
Cohesion: 0.02
Nodes (46): compute_agent_stats(), compute_leaderboard(), _compute_response_time(), _get_trend(), get_requested_org_id(), IsOrgAdminOrViewer, IsOrgReportReader, org_for_roles() (+38 more)

### Community 10 - "Verification, OCR & Config"
Cohesion: 0.03
Nodes (51): ocr_document(), BenchmarkListView, ConfigView, _on(), unfrozen_flags(), ApiError, BulkOperationThrottle, FraudCheckThrottle (+43 more)

### Community 11 - "Agent Profiles & Approval"
Cohesion: 0.03
Nodes (48): Agent, AgentType, AvailabilityStatus, EmploymentType, Meta, RegistrationStatus, Specialization, AgentRegistrationSerializer (+40 more)

### Community 12 - "AI Tool Schemas"
Cohesion: 0.02
Nodes (35): AuditInput, IntentResult, LoanEligibilityInput, PropertySearchFilter, ScamCheckInput, TaxAdviceInput, IntentClassifier, search_properties() (+27 more)

### Community 13 - "AI Provider Backends"
Cohesion: 0.04
Nodes (18): AIBackend, Completion, func_to_openai_schema(), Step, ToolCall, GeminiBackend, OllamaBackend, OpenAICompatibleBackend (+10 more)

### Community 14 - "AI Guardrails"
Cohesion: 0.04
Nodes (25): _alert_admins_async(), _block_lead(), _cache_get(), _cache_set(), _CachedDecision, GuardrailEngine, GuardrailResult, _msg_hash() (+17 more)

### Community 15 - "Property Models & Commands"
Cohesion: 0.03
Nodes (31): Command, for_lead(), _listings(), Command, _get_city_code_map(), Property, AreaUnit, Category (+23 more)

### Community 16 - "Organizations, OTP & Masking"
Cohesion: 0.04
Nodes (35): MaskedFormParser, MaskedMultiPartParser, enqueue_otp(), claim_invites(), OrgInviteResponseSerializer, OrgInviteSerializer, Meta, OrgMemberInviteSerializer (+27 more)

### Community 17 - "Listing Search Tests"
Cohesion: 0.05
Nodes (12): Base, CriteriaTest, FilterTest, RankingTest, RestTest, ToolTest, ApiTest, CollapseCostTest (+4 more)

### Community 18 - "Kill Switch & Knowledge Views"
Cohesion: 0.03
Nodes (29): KillSwitchReleaseView, _audit(), _limits(), _market_param(), _org(), OrgKnowledgeSourceView, OrgKnowledgeView, _queue_embedding() (+21 more)

### Community 19 - "WhatsApp Media Pipeline"
Cohesion: 0.06
Nodes (28): MediaAuthError, MediaCorruptedError, MediaDownloadResult, MediaError, MediaNotFoundError, MediaRateLimitError, MediaSizeError, WhatsAppMediaDownloader (+20 more)

### Community 20 - "Marketplace Campaigns & Org Roles"
Cohesion: 0.05
Nodes (31): active_org_role(), get_user_org(), IsAdminUser, _IsOrgAdminOrAdmin, BrokerNetworkService, _notify_broker(), _user_is_broker_party(), _resolve_partnership() (+23 more)

### Community 21 - "Conversation Runtime Tests"
Cohesion: 0.06
Nodes (16): get_agent(), Base, WebApiTest, WhatsAppStoreTest, RuntimeTest, RuntimeTest, get_listing(), RuntimeGateTest (+8 more)

### Community 22 - "Listing Geo Search"
Cohesion: 0.04
Nodes (44): near_q(), within_bbox(), SearchCriteria, _also_listed(), _clip(), collapse_default(), _collapsed(), _collapsed_total() (+36 more)

### Community 23 - "Lead Pipeline & Enquiry Tool"
Cohesion: 0.05
Nodes (45): refresh_agent_performance_snapshots(), contact_messages(), detail(), _known(), _notes(), people(), people_dicts(), person_leads() (+37 more)

### Community 24 - "Markets Service"
Cohesion: 0.05
Nodes (30): active(), market_vars(), get_market_info(), Migration, Migration, Migration, country_or_default(), currency_for_country() (+22 more)

### Community 25 - "Side-Effect Proposals"
Cohesion: 0.05
Nodes (34): guarded(), wrapper(), propose(), _book_viewing(), _cancel_viewing(), _create_enquiry(), _create_saved_search(), _criteria_lines() (+26 more)

### Community 26 - "Stripe Payments"
Cohesion: 0.05
Nodes (26): as_dict(), mask_fields(), stripe_secret_key(), _notify_buyer_lock_active(), _notify_seller_deal_locked(), Payment, Gateway, Meta (+18 more)

### Community 27 - "Viewings API & Idempotency"
Cohesion: 0.05
Nodes (29): idempotent(), ThreadMessageThrottle, SavedSearchListView, AvailabilityRule, Meta, AvailabilitySerializer, AvailabilityView, _base() (+21 more)

### Community 28 - "Escrow Deals"
Cohesion: 0.05
Nodes (24): EscrowDeal, Channel, Gateway, Meta, Status, _normalise_code(), ConfirmPaymentSerializer, EscrowDealSerializer (+16 more)

### Community 29 - "WhatsApp Router & Feature Flags"
Cohesion: 0.05
Nodes (18): has_permission(), FeatureFlagDisabled, greeting(), languages(), ai_replies(), ai_replies_to(), auto_replies(), _config() (+10 more)

### Community 30 - "Referrals & Viral Hooks"
Cohesion: 0.05
Nodes (18): ReferralLink, Meta, ReferralLinkGenerator, _tracking_url(), VirtualHookInjector, DirectoryEntryHandler, GeoContextResolver, _haversine_km() (+10 more)

### Community 31 - "ML Dataset PII Scrubbing"
Cohesion: 0.06
Nodes (10): CrossTenantLeakError, PIIScrubber, CandidateConversation, ConversationScanner, DatasetStats, InstructionTuningBuilder, Command, JSONLBuilderTests (+2 more)

### Community 32 - "LLM Router & Circuit Breaker"
Cohesion: 0.06
Nodes (25): any_configured(), _breaker_key(), breaker_open(), _candidates(), chat(), complete(), _complete(), complete_json() (+17 more)

### Community 33 - "MFA"
Cohesion: 0.06
Nodes (37): _account(), ChallengeInvalid, check_not_locked(), _clear_failures(), confirm_setup(), disable(), _fail_key(), is_required() (+29 more)

### Community 34 - "Conversation Store"
Cohesion: 0.05
Nodes (37): _ai_conversations(), Migration, rekey(), Conversation, Channel, Meta, ConversationState, Meta (+29 more)

### Community 35 - "AI Kill Switch"
Cohesion: 0.05
Nodes (23): AlreadyReleased, AlreadyStopped, _audit(), is_stopped(), paused_reply(), release(), scope(), stop() (+15 more)

### Community 36 - "AI Ops & Backend Factory"
Cohesion: 0.05
Nodes (31): generate(), get_backend(), make_backend(), provider_order(), AIEvalRun, Meta, eval_run(), _label() (+23 more)

### Community 37 - "Document Upload Scanning"
Cohesion: 0.07
Nodes (21): check_pdf(), CleanDocument, DocumentRejected, _inflate(), _names(), _normalise(), _read(), _sanitize() (+13 more)

### Community 38 - "Moderation Service"
Cohesion: 0.05
Nodes (37): _moderation(), Command, unreviewed(), ModerationItem, Meta, Reason, ReasonCode, Status (+29 more)

### Community 39 - "Appointments & Viewings Service"
Cohesion: 0.07
Nodes (32): Appointment, Meta, Status, link(), book(), busy(), cancel(), candidates() (+24 more)

### Community 40 - "Viewings Tests"
Cohesion: 0.08
Nodes (11): AvailabilityTest, Base, BookTest, ChangeToolTest, DashboardTest, PrivacyTest, RaceTest, go() (+3 more)

### Community 41 - "Listing Lifecycle"
Cohesion: 0.07
Nodes (25): needs_review(), allowed_targets(), _check(), expire_due(), initial_status(), InvalidTransition, market_settings(), on_create() (+17 more)

### Community 42 - "AI Grounding Checker"
Cohesion: 0.07
Nodes (27): _amenity_terms(), _arabic_numbers(), _attribute(), _basis_amounts(), _blocks(), check(), _check_comparison(), _check_line() (+19 more)

### Community 43 - "Comparison & FX Rates"
Cohesion: 0.06
Nodes (11): rates(), Rates, ApiTest, Base, FxTest, MatchTest, CheckTest, RunningCostsTest (+3 more)

### Community 44 - "Verification Providers"
Cohesion: 0.06
Nodes (9): get_verification_provider(), UnsupportedProvider, VerificationProvider, VerificationResult, VerificationSession, JumioVerificationProvider, JumioSessionCreationTests, JumioWebhookParseTests (+1 more)

### Community 45 - "Moderation Tests"
Cohesion: 0.09
Nodes (9): AppealTest, Base, client(), EditTest, MarketModeratorTest, QueueApiTest, ReportTest, ReviewTest (+1 more)

### Community 46 - "List Filters & Kill Switch List"
Cohesion: 0.05
Nodes (21): KillSwitchListView, choice_param(), int_param(), _raw(), annotate_activity(), apply(), _bool(), LeadCursorPagination (+13 more)

### Community 47 - "Release Checks & System Config"
Cohesion: 0.07
Nodes (19): SystemConfigService, Command, _check_ai_providers(), check_django_deploy(), check_dormant_modules(), check_frozen_flags(), check_migrations(), check_settings() (+11 more)

### Community 48 - "Architecture Decisions (ADRs)"
Cohesion: 0.05
Nodes (57): ADR-000 Milestones follow PRD roadmap phases, ADR-001 Test env: project Docker image + throwaway Postgres/Redis, ADR-007 Test isolation: clear cache before every test, ADR-010 Compliance grounding context, ADR-028 LLM router and prompt registry, ADR-029 Explicit tool-loop runtime and tool registry, ADR-032 Grounding checker v2, ADR-034 SearchCriteria and search v2 (+49 more)

### Community 49 - "Cloud Files & Data Protection"
Cohesion: 0.05
Nodes (20): _candidates(), CloudFileError, delete(), delete_all(), parse(), cloudinary_exports(), Command, DataDeletionRequest (+12 more)

### Community 50 - "Organization Config Overrides"
Cohesion: 0.07
Nodes (8): OrganizationConfig, Meta, OrgConfigService, AdminOrgConfigView, _config_values(), OrgConfigView, FrozenOrgConfigTest, OrgConfigServiceTest

### Community 51 - "Org License Validation"
Cohesion: 0.05
Nodes (15): format_problem(), OrganizationDetailSerializer, Meta, OrganizationListSerializer, Meta, OrganizationSelfSerializer, Meta, _owner_attr() (+7 more)

### Community 52 - "Geocoding"
Cohesion: 0.08
Nodes (26): _ancestors(), _budget_key(), budget_used(), BudgetExhausted, _cache_key(), cached_geocode(), check_result(), due_locations() (+18 more)

### Community 53 - "Location Matching"
Cohesion: 0.07
Nodes (17): Command, link_listing(), link_unmatched(), report(), _children(), country_node(), _create(), _find() (+9 more)

### Community 54 - "Commission Ledger"
Cohesion: 0.08
Nodes (20): CommissionLedger, CommissionLedgerEntry, CommissionType, Meta, Status, CommissionLedgerView, ConfirmDealNoOpWhenNoSubmissionTest, ConfirmDealSetsConfirmedTest (+12 more)

### Community 55 - "Document Compliance Engine"
Cohesion: 0.06
Nodes (5): DocumentComplianceEngine, OCRPipelineService, DocumentComplianceEngineTest, OCRPipelineExtractTest, OCRPipelineStubTest

### Community 56 - "GDPR Erasure"
Cohesion: 0.05
Nodes (27): _agent_profile(), _ai_records(), _audit_events(), blocked_code(), blocked_reason(), _campaigns(), _cloud_files(), _documents() (+19 more)

### Community 57 - "Syndication Isolation"
Cohesion: 0.07
Nodes (29): SyndicationLeadSubmission, Meta, Status, SyndicationListing, CommissionType, Meta, Status, SyndicationScope (+21 more)

### Community 58 - "Compliance View Tests"
Cohesion: 0.05
Nodes (16): make_live_property(), UnreviewedListingsTest, VerificationStopTest, AdminScreeningsAllOrgsTest, AgentForbiddenTest, _auth(), CrossOrgSanctionIsolationTest, DealLockBlockedEntityTest (+8 more)

### Community 59 - "Org Membership"
Cohesion: 0.09
Nodes (29): actor_role(), _audit(), change_role(), check_invite(), _closed(), create_invite(), deactivate_membership(), invite_member() (+21 more)

### Community 60 - "membership"
Cohesion: 0.05
Nodes (19): gate(), Migration, AgentOrgMembership, Meta, Role, Status, gate(), Migration (+11 more)

### Community 61 - "test_audit_pipeline"
Cohesion: 0.07
Nodes (14): AuditMediaGateway, AuditDeliveryFailure, Meta, PropertyAudit, InvestmentGrade, Meta, _download_report(), generate_audit_pdf_task() (+6 more)

### Community 62 - "ledger"
Cohesion: 0.08
Nodes (14): count_agent_seats(), count_listings(), _key_agents(), _key_inventory(), _key_wa_tokens(), UsageLedger, limits_for(), _overrides() (+6 more)

### Community 63 - "sessions"
Cohesion: 0.07
Nodes (22): JWTCookieOrHeaderAuthentication, path_allowed(), token_acceptable(), UserSession, Meta, AuthSessionsView, AuthSessionView, _device() (+14 more)

### Community 64 - "test_deploy_pipeline"
Cohesion: 0.05
Nodes (6): EntrypointTest, PipelineShapeTest, RemoteDeployScriptTest, SmokeTestScriptTest, WebServerComposeTest, workflow()

### Community 65 - "properties/admin"
Cohesion: 0.06
Nodes (21): score_property(), AmenityAdmin, ListingAmenityInline, ListingTransitionInline, PropertyAdmin, rescore_deterministic(), ListingAmenity, Meta (+13 more)

### Community 66 - "test_ai_workflow_integration"
Cohesion: 0.08
Nodes (6): CircuitBreakerFallbackTest, DealLockRoutingTest, GuardrailEndToEndTest, LoanEligibilityEndToEndTest, _mock_agent(), PropertyAuditEndToEndTest

### Community 67 - "preferences/services"
Cohesion: 0.07
Nodes (33): only_customer_of(), ConsentRecord, Meta, Purpose, ActivitySignal, Kind, Meta, Favourite (+25 more)

### Community 68 - "test_membership_contract"
Cohesion: 0.08
Nodes (8): _api(), _audits(), HighRiskDealAuditTest, InviteContractTest, OwnershipTransferTest, RemovalContractTest, RoleChangeContractTest, _World

### Community 69 - "pdf"
Cohesion: 0.09
Nodes (26): _audit_disclaimer(), _audit_provenance(), _comparables_block(), generate_audit_pdf(), _grade_color(), _header(), _liquidity_bar(), _market_financial() (+18 more)

### Community 70 - "client"
Cohesion: 0.07
Nodes (12): _post_checked(), WhatsAppClient, _do_post(), _fail(), _buffer(), _do_post(), _buffer(), _do_post() (+4 more)

### Community 71 - "agent"
Cohesion: 0.07
Nodes (12): RealTronAgent, Rendered, get_doc_keywords(), get_doc_type_labels(), detect_doc_type(), format_doc_summary(), ocr_prompt(), parse_ocr_response() (+4 more)

### Community 72 - "assignment"
Cohesion: 0.09
Nodes (31): _area_ok(), AssignmentError, _audit(), auto_assign(), _best_score(), _bool(), Candidate, _cap() (+23 more)

### Community 73 - "nfr"
Cohesion: 0.06
Nodes (38): AUTH_HEADERS, browseProperties(), CITIES, errorRate, filterByPrice(), leadsDashboard(), options, propertyLatency (+30 more)

### Community 74 - "test_market_registry"
Cohesion: 0.07
Nodes (6): calculate_7e_tax(), check_loan_eligibility(), FinancialEngine, CalculatorTest, FinancialEngineDispatchTest, MarketRegistryRegressionTest

### Community 75 - "test_campaign_concurrency"
Cohesion: 0.08
Nodes (11): CampaignOrchestrator, CampaignRecipient, DeliveryStatus, Meta, refused_users(), opted_out_users(), _bulk_leads(), CampaignBuildRecipientsRaceTest (+3 more)

### Community 76 - "test_celery_tasks"
Cohesion: 0.07
Nodes (10): mark_stale_leads(), retry_failed_notifications(), cleanup_expired_otps(), CleanupExpiredOTPsTest, MarkStaleLeadsTest, RetryFailedNotificationsTest, SendAppointmentRemindersTest, SendWhatsAppAsyncTest (+2 more)

### Community 77 - "test_listing_contract"
Cohesion: 0.06
Nodes (17): gate(), Migration, _columns_exist(), problems(), repair_drift(), status(), Command, Migration (+9 more)

### Community 78 - "arabic_review_sheet"
Cohesion: 0.06
Nodes (9): Command, load_review(), rows(), _rule(), EncryptedJSONField, Command, _db_point(), _exact() (+1 more)

### Community 79 - "preferences/views"
Cohesion: 0.06
Nodes (17): describe(), _criteria(), FavouriteListView, FavouriteSerializer, Meta, KeepSerializer, MemoryConsentSerializer, MemoryConsentView (+9 more)

### Community 80 - "public_views"
Cohesion: 0.07
Nodes (24): _ambiguous(), _answer(), ComparisonSerializer, _currency(), _ids(), PublicCompareView, _bool(), criteria_from_query() (+16 more)

### Community 81 - "criteria"
Cohesion: 0.08
Nodes (26): has_data(), kind_in(), alias_matches(), _arabic(), CriteriaInvalid, _folded(), Geo, label() (+18 more)

### Community 82 - "test_bi_analytics"
Cohesion: 0.06
Nodes (9): compute_funnel(), compute_wa_token_usage(), _pct(), _bulk_leads(), TestBIEndpointRBAC, TestFunnelCaching, TestFunnelIsolation, TestPerformance10k (+1 more)

### Community 83 - "test_field_encryption"
Cohesion: 0.06
Nodes (19): Migration, Migration, Migration, decrypt_columns(), encrypt_columns(), Migration, Migration, Migration (+11 more)

### Community 84 - "service"
Cohesion: 0.08
Nodes (12): close_reply_window(), _open(), proposed_since(), withdraw(), AIServiceManager, note(), note_extra(), note_guard() (+4 more)

### Community 85 - "base"
Cohesion: 0.07
Nodes (11): AdapterConfig, ExternalPlatformAdapter, SyncResult, BayutAdapter, GenericRestAdapter, RightmoveAdapter, ZameenAdapter, _adapter_for() (+3 more)

### Community 86 - "base (2)"
Cohesion: 0.12
Nodes (14): UAECalculator, LoanResult, MarketCalculator, TaxResult, bracket_tax(), CanadaCalculator, _calc_sdlt(), UKCalculator (+6 more)

### Community 87 - "duplicates"
Cohesion: 0.08
Nodes (28): ClusterSerializer, PropertiesConfig, _audit(), _close(), cluster_dict(), ClusterError, confirm(), fingerprint_matches() (+20 more)

### Community 88 - "test_appointments"
Cohesion: 0.10
Nodes (9): AppointmentCancelTest, AppointmentCompleteTest, AppointmentConfirmTest, AppointmentCreateTest, AppointmentCrossOrgIsolationTest, AppointmentListScopingTest, AppointmentRescheduleTest, _Base (+1 more)

### Community 89 - "test_org_registration"
Cohesion: 0.07
Nodes (4): OrgMeasurementSystemAutoSetTest, OrgRegistrationHappyPathTests, OrgRegistrationOTPVerifyTests, OrgRegistrationValidationTests

### Community 90 - "listing_assistant"
Cohesion: 0.09
Nodes (29): _amenity_labels(), AssistantInputError, check_sentence(), clean_notes(), clean_text(), _current(), describe(), _describe_spec() (+21 more)

### Community 91 - "test_fbr_calculator"
Cohesion: 0.08
Nodes (11): BaseTaxCalculator, FBRTaxResult, PakistanFBRCalculator, get_tax_calculator(), _content_tax_advisory(), _calc(), CGTTest, PakistanMarketCalculatorTest (+3 more)

### Community 92 - "test_inventory_collision"
Cohesion: 0.11
Nodes (16): SyncConflictAlert, Meta, Resolution, InventorySyncOrchestrator, CancelledDealAllowsSyncTest, ConcurrentSyncAndDealLockTest, run_sync(), ConflictAlertNotificationSeverityTest (+8 more)

### Community 93 - "pipeline_views"
Cohesion: 0.08
Nodes (22): _invalid(), organization(), _rules_out(), RulesView, TeamMemberView, TeamView, ContactDetailView, ContactListView (+14 more)

### Community 94 - "public_listings"
Cohesion: 0.07
Nodes (23): _agent(), problems(), public(), required(), Rule, ModerationDetailSerializer, Meta, ModerationItemSerializer (+15 more)

### Community 95 - "test_copilot_stream"
Cohesion: 0.10
Nodes (7): CopilotIntent, CopilotIntentExtractor, CopilotRecommendationEngine, RecommendationItem, process_copilot_recommendations(), CopilotTaskTests, RecommendationEngineTests

### Community 96 - "conversations/views"
Cohesion: 0.07
Nodes (21): allows(), states(), is_stale(), AiDailyThrottle, ConversationListView, _events(), ListingCardSerializer, MessageListView (+13 more)

### Community 97 - "realtime"
Cohesion: 0.09
Nodes (26): receiver(), emit(), envelope(), lead_event(), lead_users(), org_group(), _send(), to_user() (+18 more)

### Community 98 - "test_regional_router"
Cohesion: 0.10
Nodes (6): clear_db_org(), OrgRegionalRouter, set_db_org(), PrimaryOnlyRoutingTest, _org(), OrgRegionalRouterTests

### Community 99 - "test_inventory_sync"
Cohesion: 0.09
Nodes (15): InventorySyncConflictResolver, Resolution, sync_all_active_connections(), ApplyDeltaSelectForUpdateTest, ConflictResolverCreatesAlertTest, ConnectionTestViewTest, DealLockConflictCheckTest, DeltaIdempotencyRedisTest (+7 more)

### Community 100 - "state_validator"
Cohesion: 0.08
Nodes (8): ScenarioResult, _safe(), StateValidator, _count(), _count(), _snap(), _check(), _check()

### Community 101 - "test_compliance_filters"
Cohesion: 0.08
Nodes (4): _prop_dict(), TestCurrencyMismatch, TestInstallmentHallucination, TestPriceVarianceDetection

### Community 102 - "audit"
Cohesion: 0.08
Nodes (22): PrivacyAuditLog, Action, Meta, CoreConfig, _canonical(), _code(), connect_mirrors(), digest() (+14 more)

### Community 103 - "test_whatsapp_resend"
Cohesion: 0.08
Nodes (10): MetaLocalBuffer, _r(), is_within_24h_window(), WhatsAppSendFailed, _one(), _org(), resend_buffered(), MetaLocalBufferTests (+2 more)

### Community 104 - "DEVELOPMENT_TASKS"
Cohesion: 0.11
Nodes (41): ADR-084 Arabic-script folding in listing search, ADR-086 Arabic place matching, ADR-087 Arabic safeguards and offline eval cases, ADR-089 Global launch backlog: owner decisions round 6, Development Tasks, T-4010 Investment calculator, T-4020 Indicative price context, T-4030 Comparison narratives + running costs (+33 more)

### Community 105 - "test_outbox"
Cohesion: 0.09
Nodes (11): due_ids(), enqueue(), purge(), relay_due(), ClassLevelCallRegressionTest, DispatchTest, boom(), _enqueue() (+3 more)

### Community 106 - "test_listing_analytics"
Cohesion: 0.09
Nodes (9): ListingDailyStat, Meta, _pct(), _rates(), report(), scope_q(), Base, CountingTest (+1 more)

### Community 107 - "voice/views"
Cohesion: 0.07
Nodes (15): AIVoiceProcessor, VoiceCallSession, Direction, Meta, Status, OrgVoiceConfigSerializer, Meta, VoiceCallSessionSerializer (+7 more)

### Community 108 - "test_image_uploads"
Cohesion: 0.10
Nodes (11): ListingPhotoTest, RouterImageTest, BackfillTest, _forged_png_header(), ImageApiTest, _jpeg(), _MediaTest, _opened() (+3 more)

### Community 109 - "base (3)"
Cohesion: 0.11
Nodes (5): BaseScraper, PropertyResult, GraanaScraper, ZameenScraper, WhatsAppFormatTest

### Community 110 - "DEVELOPMENT_TASKS (2)"
Cohesion: 0.07
Nodes (38): ADR-013 OrganizationMembership canonical; legacy links are projections, ADR-015 Listing search indexes and index-backed full-text search, ADR-016 OpenAPI 3.1 via drf-spectacular; staff-only; budget ratchet, ADR-017 Request id and additive error_info envelope, ADR-018 Opt-in Idempotency-Key for create POSTs, ADR-019 Market entity; market-driven defaults; market FK expand step, ADR-020 Membership-based permissions, active org context, grant policy, ADR-021 Membership contract: one service for invite/role/removal/transfer (+30 more)

### Community 111 - "KNOWN_ISSUES"
Cohesion: 0.07
Nodes (39): ADR-044 Third-party text is data (indirect prompt injection), ADR-047 Masking covers forms, not provider callbacks, ADR-051 Self-hosted monitoring stack, email alerts, open export, ADR-055 Live-chat streams follow contact-withdrawal rule; embedding cache removed, ADR-076 Document uploads: sniff, re-encode images, inspect PDFs, ClamAV, ADR-083 Saved-search passes are time-budgeted, not count-capped, ADR-085 Owner decisions round 4 (seller code, pypdf, org contacts, blacklist, sizing), ADR-090 Non-owner backend backlog and AI specialist reviews (+31 more)

### Community 112 - "test_webhook_pipeline"
Cohesion: 0.10
Nodes (16): WebhookDeliveryRecord, Meta, Status, WebhookDeliveryRecordSerializer, Meta, _idempotency_key_seen(), PropertyWebhookPipeline, ConnectionTestViewShapeTest (+8 more)

### Community 114 - "test_whatsapp_multitenant"
Cohesion: 0.09
Nodes (8): OrgWhatsAppConfig, Meta, OrgWhatsAppConfigAPITests, OrgWhatsAppConfigModelTests, _sig(), _wa_payload(), WebhookGetVerificationTests, WebhookPostSignatureTests

### Community 115 - "test_fbg_session48"
Cohesion: 0.09
Nodes (10): admin(), api(), InactiveCodeTest, ListingAndVerificationAdminTest, OrgAndAgentAdminTest, OrgSignupTest, PublicListingTest, SchemaTest (+2 more)

### Community 116 - "test_pending_actions"
Cohesion: 0.12
Nodes (6): confirm(), resolve_reply(), ApiTest, Base, ConfirmTest, RouterTest

### Community 117 - "test_provisioning_e2e"
Cohesion: 0.12
Nodes (12): ProductionProvisioningService, provision_organization_live(), DeveloperRBACTest, FailOnInvalidWABATest, FullProvisionTest, IdempotentRetryTest, _meta_get(), RedisCacheCleared (+4 more)

### Community 118 - "live"
Cohesion: 0.09
Nodes (16): _f1(), fields_of(), fingerprint(), _flatten(), gate(), _norm(), read_baseline(), run() (+8 more)

### Community 119 - "test_ai_traces"
Cohesion: 0.08
Nodes (11): begin(), call_cost(), cost_of(), save(), Trace, _estimated_usd(), CostTest, price() (+3 more)

### Community 120 - "test_aml_gateway"
Cohesion: 0.09
Nodes (16): ComplianceSanctionRecord, IDType, ListSource, Meta, RiskLevel, AdminNotificationOnBlockTest, AuditLogOnBlockTest, CalculateDealTaxAETest (+8 more)

### Community 121 - "locations/models"
Cohesion: 0.07
Nodes (13): refresh_listing_points(), LocationAdmin, MergeForm, Location, GeocodeStatus, Level, Meta, Source (+5 more)

### Community 122 - "crypto"
Cohesion: 0.09
Nodes (15): field_encryption_key_check(), configured_keys(), backward(), decrypt_str(), forward(), encrypt_str(), _fernet(), _fernet_for() (+7 more)

### Community 123 - "test_error_envelope"
Cohesion: 0.07
Nodes (12): attach_envelope(), _code_for(), ErrorEnvelopeMiddleware, _first_message(), _generic_envelope(), _has_envelope(), status_code_name(), ApiErrorTest (+4 more)

### Community 124 - "test_security_pentest"
Cohesion: 0.08
Nodes (9): _cursor(), page(), _uncursor(), _clear_cache(), _forge_jwt(), TestBlockedIPThrottleIntegration, TestCrossTenantBlocked, TestJWTHijackingBlocked (+1 more)

### Community 125 - "base (4)"
Cohesion: 0.09
Nodes (6): get_org_provider(), VoiceCallResult, VoiceProvider, VoiceProviderConfig, TwilioVoiceProvider, _get_full_url()

### Community 126 - "test_deal_lock"
Cohesion: 0.07
Nodes (5): _bsecure_webhook_post(), bSecureWebhookTest, DealLockInitiateViewTest, OrgIsolationTest, OrgPaymentSettingsOverrideTest

### Community 127 - "test_ai_ops"
Cohesion: 0.08
Nodes (12): AITrace, Meta, Pricing, Route, ModelPrice, Meta, AccessTest, admin() (+4 more)

### Community 128 - "admin_views"
Cohesion: 0.11
Nodes (14): ManualInvoiceAdmin, InvoiceCreateSerializer, InvoiceDetailView, InvoiceListView, ManualInvoiceSerializer, Meta, _add_months(), currency_of() (+6 more)

### Community 129 - "billing/views"
Cohesion: 0.11
Nodes (13): WebhookEvent, Meta, _billing_org(), BillingCheckoutView, BillingInvoiceView, BillingPlansView, BillingPortalView, BillingUsageView (+5 more)

### Community 130 - "delivery"
Cohesion: 0.10
Nodes (16): delivery_failed(), metric_event(), observe_delivery(), PermanentDeliveryError, _confirmed(), deliver_email(), deliver_notification(), deliver_otp() (+8 more)

### Community 131 - "search"
Cohesion: 0.10
Nodes (10): Command, Migration, bbox_for_radius(), _haversine_km(), _point_sql(), postgis_ready(), reset_ready_cache(), within_radius() (+2 more)

### Community 132 - "test_follow_up_automation"
Cohesion: 0.12
Nodes (8): send_appointment_reminders(), _send_client_reengagement(), send_stale_lead_reminders(), AppointmentReminderTests, ClientReengagementTests, _queued(), StaleLeadRemindersTests, ReminderTest

### Community 133 - "test_eval_harness"
Cohesion: 0.11
Nodes (6): EvalBelowThresholdError, EvalResult, MetricsSummary, EvalReporter, Command, EvalResultTests

### Community 134 - "test_stripe_identity_provider"
Cohesion: 0.08
Nodes (6): _stripe_key(), StripeIdentityProvider, _finding(), ProviderSettingsTest, StripeIdentityRoutingTest, StripeIdentityWebhookTests

### Community 135 - "test_tenant_middleware"
Cohesion: 0.13
Nodes (8): _make_response(), _middleware(), _request(), TestCustomDomainResolution, TestPlatformHostnamePassthrough, TestSubdomainResolution, TestTenantDomainPerformance, TestTenantOrgDataScoping

### Community 136 - "offers"
Cohesion: 0.10
Nodes (21): _lead_offers(), LeadOffer, Basis, Meta, Party, Status, _activity(), _actor() (+13 more)

### Community 137 - "test_circuit_breaker"
Cohesion: 0.12
Nodes (4): _cache(), CircuitBreaker, CircuitBreakerTest, fail()

### Community 138 - "test_provisioning_views"
Cohesion: 0.10
Nodes (13): OrgProvisioningRecord, LastStep, Meta, _auth(), CrossOrgIsolationTest, RetryNotFailedTest, RetryQueuedTest, _setup_org_with_waba() (+5 more)

### Community 139 - "test_search_indexes"
Cohesion: 0.09
Nodes (7): apply_text_search(), build_prefix_tsquery(), ArabicSearchTest, SqlFoldTest, BuildPrefixTsqueryTest, _plan(), PlannerUsesIndexTest

### Community 140 - "test_voice_pipeline"
Cohesion: 0.09
Nodes (8): TranscriptResult, BargeInTest, _make_org_with_voice(), OrgVoiceConfigMaskTest, TranscribeAndRespondTest, VoiceCallOrgIsolationTest, VoiceCallRBACTest, VoiceInboundWebhookTest

### Community 141 - "docker-compose.monitoring"
Cohesion: 0.06
Nodes (32): entrypoint, env_file, image, ports, restart, volumes, GF_ANALYTICS_REPORTING_ENABLED, GF_AUTH_ANONYMOUS_ENABLED (+24 more)

### Community 142 - "test_campaigns"
Cohesion: 0.08
Nodes (4): CampaignActionsTests, CampaignCRUDTests, CampaignOrgIsolationTests, CampaignSendRaceTest

### Community 143 - "test_token_budget"
Cohesion: 0.12
Nodes (9): BillingAlertService, BudgetStatus, _r(), BudgetAlertDedupTest, BudgetCrossOrgIsolationTest, BudgetHardLimitNotificationTest, BudgetThrottleClearTest, BudgetThrottleKeyTTLTest (+1 more)

### Community 144 - "sync_sanctions"
Cohesion: 0.10
Nodes (12): hash_id(), Command, _hash_id(), _normalize(), _parse_eu(), _parse_ofac(), _parse_un(), _strip_ns() (+4 more)

### Community 145 - "test_malware_scan"
Cohesion: 0.11
Nodes (8): sanitize_document(), enabled(), _recv_reply(), scan(), ScannerUnavailable, SanitizeDocumentTest, FakeClamd, MalwareScanTest

### Community 146 - "test_outbox_adoption"
Cohesion: 0.10
Nodes (16): backoff_seconds(), _claim(), _dispatch_claimed(), _finish(), _model(), queue_name(), _schedule(), AuditCompanionTest (+8 more)

### Community 147 - "test_membership_phase_c"
Cohesion: 0.09
Nodes (9): suggest_agents_for_lead(), _staged(), StagedContractMigrationTest, AdminUserReadersTest, _sql(), _staged(), StagedContractTest, TransferMultiOrgTest (+1 more)

### Community 148 - "test_security_rate_limiter"
Cohesion: 0.14
Nodes (6): _is_internal_ip(), _record_auth_failure(), security_exception_handler(), _cache(), ConsecutiveAuthFailureLimiter, TestConsecutiveAuthFailureLimiter

### Community 149 - "ARCHITECTURE_DECISIONS"
Cohesion: 0.09
Nodes (32): ADR-006 Freeze deal lock (new deals only), ADR-009 Freeze pattern for out-of-scope modules (FeatureEnabled), ADR-022 UTC for storage and scheduling; market-local time for people, ADR-026 MFA (TOTP) with recovery codes, ADR-041 Owner decisions of 2026-11-24, ADR-053 Deploys: one build, staging auto, production by approval, Docker over SSH, ADR-071 Database backups and restore drills on the Docker host, ADR-072 Release check before every deploy switches (check_release) (+24 more)

### Community 150 - "consumer_journey"
Cohesion: 0.13
Nodes (12): assistant(), Chat, check(), discover(), Failed, free_slot(), main(), Person (+4 more)

### Community 151 - "test_fbg_session49"
Cohesion: 0.14
Nodes (7): admin(), api(), BlacklistTest, ConfigTest, ErasureTest, OpsTest, ScreeningReviewTest

### Community 152 - "test_membership_consolidation"
Cohesion: 0.11
Nodes (5): _active(), AgentProjectionSyncTest, DriftAndBackfillTest, OwnerProjectionSyncTest, WriterPathTest

### Community 153 - "audit/services"
Cohesion: 0.09
Nodes (11): _audit_country(), _get_benchmark(), _listing_comparables(), _listing_comparables_market(), _run_fraud_check(), _run_market(), _tag(), min_down_payment() (+3 more)

### Community 154 - "0030_lead_list_indexes.py"
Cohesion: 0.07
Nodes (13): Migration, Migration, KeepTrigramExtension, Migration, Migration, Migration, Migration, Migration (+5 more)

### Community 155 - "test_endpoint_matrix"
Cohesion: 0.08
Nodes (12): Command, _AllViews, _concrete(), describe(), Endpoint, endpoints(), _name(), unresolved() (+4 more)

### Community 156 - "test_admin_org_management"
Cohesion: 0.11
Nodes (7): AdminOrgConfigTest, _Base, OrgActivateTest, OrgCreateTest, OrgListTest, OrgSuspendTest, OrgUpdateTest

### Community 157 - "test_permission_matrix"
Cohesion: 0.11
Nodes (5): ActiveOrgContextTest, GrantPolicyTest, MembersListMatrixTest, MigratedReadersTest, _World

### Community 158 - "offline"
Cohesion: 0.13
Nodes (12): _copy_sources(), dataset(), fairness(), grounding(), indirect(), _listing(), listing_copy(), load() (+4 more)

### Community 159 - "ai_processor"
Cohesion: 0.11
Nodes (9): get_service_manager(), CallAudioBuffer, _get_redis(), _append_transcript(), broadcast_call_status(), _broadcast_transcription(), transcribe_and_respond(), STTService (+1 more)

### Community 160 - "follow_ups"
Cohesion: 0.11
Nodes (17): _lead_tasks(), _actor(), _agents(), _check_times(), create(), erase_user(), label(), may_edit() (+9 more)

### Community 161 - "test_observability_middleware"
Cohesion: 0.14
Nodes (8): clear_trace_context(), get_lead_id(), get_organization_id(), TraceContextMiddlewareTests, get_response(), get_response(), get_response(), TraceContextVarTests

### Community 162 - "images"
Cohesion: 0.11
Nodes (13): CleanImage, dhash(), _drf_field(), __init__(), to_internal_value(), _encode(), ImageRejected, _normalise_mode() (+5 more)

### Community 163 - "test_slo"
Cohesion: 0.09
Nodes (6): _scraper_allowed(), DeliveryReportTest, EnquiryEventTest, MetricsEndpointTest, WebhookMetricTest, WorkerExporterTest

### Community 164 - "poi"
Cohesion: 0.10
Nodes (15): Command, PointOfInterest, Kind, Meta, classify(), _distance_km(), fetch(), _haversine() (+7 more)

### Community 165 - "test_arabic_places"
Cohesion: 0.10
Nodes (11): forward(), Migration, forward(), Migration, normalise(), AutocompleteTest, _loc(), NormaliseTest (+3 more)

### Community 166 - "payments/tests"
Cohesion: 0.11
Nodes (8): _agent_user(), _deal(), PaymentCheckoutTests, PaymentReturnViewTests, _property(), _safepay_webhook_post(), SafepayWebhookTests, _user()

### Community 167 - "reports/tasks"
Cohesion: 0.11
Nodes (20): MonthlyReport, Meta, Status, _build_content(), _build_monthly_pdf(), _build_pdf(), _content_loan_eligibility(), _content_property_analysis() (+12 more)

### Community 168 - "test_onfido_provider"
Cohesion: 0.10
Nodes (5): OnfidoVerificationProvider, OnfidoConfigTest, OnfidoRoutingTest, OnfidoWebhookParseTests, OnfidoWebhookViewTest

### Community 169 - "inbound_resilience"
Cohesion: 0.11
Nodes (11): dead_letter(), dead_letter_count(), _redis(), replay_dead_letters(), retry_countdown(), SideEffects, track_side_effects(), Command (+3 more)

### Community 170 - "inbox_views"
Cohesion: 0.09
Nodes (15): mark_read(), _AgentRef, InboxPageSerializer, InboxRowSerializer, _LastMessage, _Person, _Ref, InboxConversationView (+7 more)

### Community 171 - "AI_CAPABILITIES_SPECIFICATION"
Cohesion: 0.11
Nodes (29): AI capabilities roadmap by phase, AIC-01 Requirement understanding & clarification, AIC-04 Property Q&A grounded on listing, AIC-08 Listing description & missing-info detection, AIC-11 Market knowledge Q&A (RAG, cited), AITrace observability record, AI capability catalogue AIC-01..AIC-18, AI Capabilities Specification (+21 more)

### Community 172 - "test_enquiries"
Cohesion: 0.13
Nodes (5): AccessTest, Base, PrivacyTest, ThreadTest, FormTest

### Community 173 - "_tools_listings"
Cohesion: 0.11
Nodes (15): conversation_key(), _ask(), compare_listings(), _from_profile(), get_listing(), _list(), _patch(), _row() (+7 more)

### Community 174 - "test_faq"
Cohesion: 0.11
Nodes (10): acceptable(), answer(), Answer, eligible(), enabled(), _key(), _numbers(), EligibleTest (+2 more)

### Community 175 - "knowledge_store"
Cohesion: 0.10
Nodes (14): check_org(), chunk_text(), _digest(), Hit, ingest(), KnowledgeRefused, RegionRefused, retrieve() (+6 more)

### Community 176 - "test_enquiries (2)"
Cohesion: 0.15
Nodes (4): upsert_lead(), CreateTest, CrmIsolationTest, NotifyTest

### Community 177 - "eval_harness"
Cohesion: 0.12
Nodes (4): EvalHarness, EvalHarnessIntegrationTests, _make_eval_jsonl(), _mock_judge_response()

### Community 178 - "celery_tracing"
Cohesion: 0.10
Nodes (11): CeleryTaskTracer, _noop_span(), _propagator(), trace_celery_task(), decorator(), wrapper(), trace_db_query(), trace_whatsapp_webhook() (+3 more)

### Community 179 - "metrics_collector"
Cohesion: 0.12
Nodes (7): MetricsCollector, _redis(), ObservabilityMetricsView, OtelHealthView, TraceSearchView, MetricsCollectorLatencyTest, MetricsCollectorPercentilesTest

### Community 180 - "test_observability"
Cohesion: 0.11
Nodes (9): ObservabilityHub, CeleryTracerPropagationTest, MetricsCollectorErrorTest, ObservabilityHubFailOpenTest, ObservabilityHubGetTracerTest, ObservabilityHubInitGuardTest, ObservabilityHubPropagationTest, TraceWebhookDecoratorTest (+1 more)

### Community 181 - "EXISTING_SYSTEM_ASSESSMENT"
Cohesion: 0.10
Nodes (27): AI cost management (fix accounting, quotas, tiering, cache scope), AI evaluation suites and CI eval gate, Frozen entities (EscrowDeal, SyndicationListing, VoiceCallSession, ...), AIInteraction log model, AIServiceManager, Deal Lock token reservation (escrow-like), Existing System Assessment, DynamicContextBuilder (+19 more)

### Community 182 - "PRD_MASTER"
Cohesion: 0.10
Nodes (18): PRD Changelog, Open questions for v1.1 (brand, scraping legal, private sellers, secondary LLM, launch cities, retention), C.11 Agent, Broker & Agency CRM, C.13 Appointment & Viewing Management, C.1 AI Real Estate Agent (conversational core), C.2 Intelligent Property Discovery & Search, C.3 Property Listings & Management, C.4 AI Property Matching & Recommendations (+10 more)

### Community 183 - "latency_tracer"
Cohesion: 0.11
Nodes (10): LatencyProfile, LatencyTracer, _run(), _mock_celery_delay(), _mock_stt_service(), _mock_wa_client(), _percentile(), PipelineTrace (+2 more)

### Community 184 - "test_fbg_whatsapp"
Cohesion: 0.14
Nodes (8): api(), Base, ContextAndNotificationTest, ControlTest, InboxTest, SendMessageTest, TemplateAndListingTest, wa()

### Community 185 - "test_stripe_deal_lock"
Cohesion: 0.12
Nodes (4): _post_stripe_webhook(), _stripe_event(), StripeCheckoutCreationTests, StripeWebhookTests

### Community 186 - "runtime"
Cohesion: 0.11
Nodes (13): _execute(), _ground(), _history_messages(), _redact(), run_turn(), _summary(), TurnCommitted, TurnResult (+5 more)

### Community 187 - "test_campaigns (2)"
Cohesion: 0.10
Nodes (5): dispatch_campaign_to_recipients(), dispatch_scheduled_campaigns(), run_reengagement_worker(), _mark_sent(), CampaignDispatchTaskTests

### Community 188 - "test_fbg_admin"
Cohesion: 0.11
Nodes (12): AuditEvent, Meta, api(), Base, BillingAdminTest, ExportTest, PersonalOrgTest, PlansTest (+4 more)

### Community 189 - "comparison"
Cohesion: 0.11
Nodes (13): _asked(), _best(), compare(), load(), match(), _money(), _per_m2(), _price() (+5 more)

### Community 190 - "test_notifications"
Cohesion: 0.09
Nodes (4): _make_notification(), MarkReadTests, NotificationListTests, NotificationPreferencesTests

### Community 191 - "test_auth_password"
Cohesion: 0.14
Nodes (3): OTPService, OTPServicePurposeTest, OTPStorageTest

### Community 192 - "test_compliance_filters (2)"
Cohesion: 0.09
Nodes (3): _extract_claims(), PropertyClaim, TestGlobalCityMismatch

### Community 193 - "prompts"
Cohesion: 0.13
Nodes (12): _allowed(), check(), commentary(), _lines(), unsupported_numbers(), all_prompts(), get(), _load_market_fragments() (+4 more)

### Community 194 - "test_audit_pipeline (2)"
Cohesion: 0.12
Nodes (9): generate_audit_pdf_bytes(), OrgBrandContext, _read_logo(), TestAuditPDFConcurrency, _generate_one(), TestOrganizationBrandColor, TestPDFBranding, LogoFromStorageTest (+1 more)

### Community 195 - "moderation/tasks"
Cohesion: 0.11
Nodes (11): _private_listings(), flags_for(), review_images(), notify_overdue(), notify_overdue_moderation(), review_listing_images(), review_unchecked_images(), rebuild() (+3 more)

### Community 196 - "test_privacy_breach_regression"
Cohesion: 0.13
Nodes (12): PIIMaskingMiddleware, PIIDetectionEvent, Meta, Source, AuditExportTest, CnicNotLoggedRawTest, ConcurrentMaskingTest, CrossTenantPrivacyAuditAccessTest (+4 more)

### Community 197 - "test_pii_masking"
Cohesion: 0.12
Nodes (6): Detection, MaskedResult, PIIMaskingPipeline, PIIMaskingPipelineTests, FinancialStringMaskedTest, ValidateCleanGateTest

### Community 198 - "regional_router"
Cohesion: 0.13
Nodes (6): JurisdictionComplianceGate, RegionalDataRouter, TransferDecision, org_is_gdpr_jurisdiction(), RegionalDataRouterTests, _Org

### Community 199 - "test_error_envelope (2)"
Cohesion: 0.11
Nodes (5): get_request_id(), set_request_id(), TraceContextFilter, RequestIdMiddleware, RequestIdTest

### Community 200 - "price_context"
Cohesion: 0.12
Nodes (13): _duplicate(), _price_outlier(), run(), _base(), _confidence(), context(), fig(), for_listing() (+5 more)

### Community 201 - "moderation/views"
Cohesion: 0.10
Nodes (12): AppealSerializer, AppealView, _call(), DecisionSerializer, DecisionView, ItemDetailView, ItemListView, _items() (+4 more)

### Community 202 - "test_listing_assistant"
Cohesion: 0.13
Nodes (6): ListingAssistantThrottle, Base, DescribeTest, EvalSuiteTest, ExtractTest, MissingInfoTest

### Community 203 - "test_size_v2"
Cohesion: 0.09
Nodes (5): purpose_values(), SearchTest, ApiTest, CanonicalSizeReadersTest, titles()

### Community 204 - "test_production_provisioner"
Cohesion: 0.17
Nodes (8): _auth(), MetaHandshakeClient, _network(), ProvisioningError, MetaGetTemplatesTest, MetaRegisterWebhookTest, MetaVerifyWABATest, _mock_response()

### Community 205 - "chaos_suite"
Cohesion: 0.14
Nodes (7): Assertion, ChaosOrchestrator, main(), _parse_args(), SuiteReport, ChaosReporter, _fmt_ms()

### Community 206 - "FEATURE_GAP_ANALYSIS"
Cohesion: 0.15
Nodes (26): Critical blockers before public launch, Feature Gap Analysis, Feature priority register (P0-P3), GAP-001 Consumer AI channel (web chat API), GAP-010 Listing core attributes, GAP-011 Listing lifecycle, GAP-013 Location hierarchy, GAP-014 Market configuration entity (+18 more)

### Community 207 - "redis_injector"
Cohesion: 0.10
Nodes (5): _BlockingRedisFactory, _BlockingRedisProxy, _parse_redis_addr(), RedisCrashInjector, RedisInjectionContext

### Community 208 - "context"
Cohesion: 0.11
Nodes (6): DynamicContextBuilder, line(), PromptSampleTest, NeutraliseTest, OtherPathsTest, OrgCountryOverridesPhoneTest

### Community 209 - "untrusted"
Cohesion: 0.12
Nodes (14): _get_profanity_re(), Severity, _strip_control(), _clean(), _directed_ar(), neutralise(), _note(), prompt_values() (+6 more)

### Community 210 - "test_audit_markets"
Cohesion: 0.12
Nodes (8): _audit_market(), generate_property_audit(), AuditEngine, AuditToolGuardAndDisclaimerTest, AuditToolMarketTest, MarketAuditTest, RentPeriodTest, run()

### Community 211 - "gateway"
Cohesion: 0.13
Nodes (8): BillingGatewayDispatcher, _cfg(), _plan_pkr(), _store_pending(), invoice_terms(), price_key(), _admin_org(), _safe_origin()

### Community 212 - "search (2)"
Cohesion: 0.13
Nodes (3): SearchParams, PropertySearchServiceExecuteTest, ScraperDefaultTest

### Community 213 - "test_outbox_adoption (2)"
Cohesion: 0.12
Nodes (7): expire_deal_locks(), _notify_buyer_expired(), _notify_seller_expired(), _send(), enqueue_whatsapp_text(), _send_scraped_followup(), WhatsAppTextKindTest

### Community 214 - "DEVELOPMENT_TASKS (3)"
Cohesion: 0.09
Nodes (26): ADR-033 Durable conversations and conversation API, ADR-049 Data at rest and data requests (erasure), ADR-056 Agent performance from recorded events, ADR-058 Listing analytics as daily counters, no personal tracking, ADR-060 One append-only, hash-chained audit trail, ADR-061 AI ops console as read models, ADR-062 Pipeline stages per organization beside AI lead status, ADR-064 Unified contact and messages (expand/switch/contract) (+18 more)

### Community 215 - "agents/apps.py"
Cohesion: 0.08
Nodes (8): AgentsConfig, CampaignsConfig, ComplianceConfig, InventoryConfig, LocationsConfig, ReportsConfig, ResilienceConfig, SecurityConfig

### Community 216 - "test_token_budget (2)"
Cohesion: 0.12
Nodes (6): SlidingWindowTokenBudget, BudgetFreshOrgTest, BudgetRecordTokensTest, BudgetStateTransitionTest, BudgetTierLimitTest, BudgetWindowExclusionTest

### Community 217 - "ws_origin.py"
Cohesion: 0.09
Nodes (5): allowed_ws_origins(), WebAppOriginValidator(), DeployConfigTest, MarketApiTest, ReleaseGuardTest

### Community 218 - "performance"
Cohesion: 0.16
Nodes (15): agents_of(), _enquiries(), _enquiry_stats(), _lead_stats(), _leads(), _pct(), Period, period() (+7 more)

### Community 220 - "harmful-ai-output"
Cohesion: 0.11
Nodes (23): Runbook: data incident, AuditLog / PrivacyAuditLog / SecurityTrace, GDPR 72-hour breach notification, manage.py revoke_sessions, manage.py scan_plaintext, Runbook: harmful AI output, manage.py ai_kill_switch (org/market/platform stop), AI traces (route, prompt version, provider, guardrails; no message text) (+15 more)

### Community 221 - "test_report_views"
Cohesion: 0.14
Nodes (5): _Base, MonthlyReportOrgFilterTest, ReportOrgScopingTest, ReportRbacTest, ReportShapeTest

### Community 222 - "payments/services"
Cohesion: 0.12
Nodes (5): _get_org_payment_info(), initiate_deal_lock(), _resolve_currency(), bSecureGateway, _safe_origin()

### Community 223 - "test_knowledge_rag"
Cohesion: 0.09
Nodes (6): to_literal(), fake_vector(), FakeEmbedder, IngestCommandTest, RagTestCase, RetrieveTest

### Community 224 - "campaigns/views"
Cohesion: 0.10
Nodes (8): CampaignAdmin, Campaign, AudienceFilter, Meta, Status, CampaignSerializer, Meta, CampaignViewSet

### Community 225 - "metrics"
Cohesion: 0.12
Nodes (8): purge_conversations(), _DefaultRegistryCollector, metrics_registry(), multiprocess_dir(), debug_task(), mark_metrics_process_dead(), start_metrics_server(), connect()

### Community 226 - "test_idempotency"
Cohesion: 0.13
Nodes (9): purge_expired(), IdempotencyRecord, Meta, Status, dispatch_outbox_message(), purge_idempotency_records(), purge_outbox(), relay_outbox() (+1 more)

### Community 227 - "action"
Cohesion: 0.08
Nodes (23): default, description, description, DB_NAME, inputs, database, name, runs (+15 more)

### Community 228 - "test_agent_dashboard"
Cohesion: 0.09
Nodes (4): AgentStatsViewTests, ComputeLeaderboardTests, LeaderboardViewTests, MyStatsResponseTimeTests

### Community 230 - "test_compliance_filters (3)"
Cohesion: 0.17
Nodes (6): _make_lead(), _make_org(), _make_property(), _make_user(), TestCheckOutputIntegration, TestLocationMismatch

### Community 231 - "test_public_listings"
Cohesion: 0.19
Nodes (3): Base, CacheTest, DetailTest

### Community 233 - "test_ai_side_effect_guards"
Cohesion: 0.16
Nodes (6): list_property(), SessionManager, ConnectToAgentConfirmationTest, ListPropertyConfirmationTest, _reply(), _turn()

### Community 234 - "test_audit_global"
Cohesion: 0.13
Nodes (5): _format_area_display(), get_financing_calculator(), AuditPDFAreaDisplayTest, GBFinancingModuleTest, OrgTypeCommunityDevelopmentTest

### Community 235 - "test_reengagement"
Cohesion: 0.25
Nodes (5): LeadContext, ReEngagementPromptGenerator, ReEngagementScanner, TestReEngagementPromptGenerator, TestReEngagementScanner

### Community 236 - "test_fbg_session47"
Cohesion: 0.15
Nodes (6): set_choice(), apply(), api(), ConsentTest, InviteTest, ManualLeadTest

### Community 237 - "test_message_log"
Cohesion: 0.13
Nodes (4): LegacyListingRedactionTest, BackfillTest, sent(), WriterTest

### Community 238 - "test_guardrails"
Cohesion: 0.13
Nodes (7): Migration, _node(), _norm(), seed(), _slug(), _sanitize(), TestWebhookGuardrailIntegration

### Community 239 - "ci"
Cohesion: 0.09
Nodes (23): with, base, build-args, cache, cache-dependency-path, cache-from, cache-to, context (+15 more)

### Community 240 - "test_deal_seller_token"
Cohesion: 0.12
Nodes (3): DealLockVisibilityTest, SellerConfirmViewTest, SellerTokenModelTest

### Community 241 - "test_grounding"
Cohesion: 0.14
Nodes (4): Base, CheckTest, ExtractionTest, search()

### Community 243 - "test_ai_workflow_integration (2)"
Cohesion: 0.13
Nodes (3): _market_tool_enabled(), get_market_knowledge(), MarketKnowledgeRoutingTest

### Community 244 - "permission_matrix"
Cohesion: 0.12
Nodes (8): IsAdmin, IsAdmin, IsDashboardUser, IsDashboardUser, IsModerator, audience(), _audience_of(), _classes()

### Community 245 - "re_engagement"
Cohesion: 0.15
Nodes (6): MetaRateLimitError, ProgressSnapshot, RateLimitExceeded, LeadContextBuilder, run_reengagement_pass(), TestLeadContextBuilder

### Community 246 - "campaign_manager"
Cohesion: 0.20
Nodes (4): MetaTemplateFetcher, TemplateInfo, CampaignTemplateListView, TestMetaTemplateFetcher

### Community 248 - "test_aml_gateway (2)"
Cohesion: 0.13
Nodes (6): AMLScreeningGateway, ClearEntityNoDBRowTest, FailOpenOnExceptionTest, FuzzyAboveThresholdTest, IDHashMatchTest, NameNormalisationTest

### Community 249 - "erasure"
Cohesion: 0.14
Nodes (7): ErasureIncomplete, _primary_org(), RTBFOrchestrator, _sha256(), execute_rtbf_erasure(), primary_org(), ErasureTest

### Community 250 - "test_outbox (2)"
Cohesion: 0.13
Nodes (6): dispatch(), enqueue_notification(), send_otp_async(), send_whatsapp_async(), NotificationDeliveryTest, OTPDeliveryTest

### Community 251 - "test_auto_assign"
Cohesion: 0.21
Nodes (6): auto_assign_unassigned_leads(), AutoAssignActivityTests, AutoAssignFlagTests, AutoAssignOrgIsolationTests, AutoAssignThresholdTests, _old_lead()

### Community 252 - "test_report_tasks"
Cohesion: 0.15
Nodes (4): _resolve_org_country(), _make_report(), ResolveOrgCountryTests, TaxAdvisoryCountryGateTests

### Community 253 - "test_mfa"
Cohesion: 0.16
Nodes (8): current_step(), AdminTest, _Base, _bearer(), _code(), EnrolmentTest, PolicyTest, TotpTest

### Community 254 - "test_trust_certificate"
Cohesion: 0.15
Nodes (6): generate_trust_certificate(), _kv_table(), _make_qr_image(), CertificateGeneratorTests, CertificateTaskTests, _make_passed_verification()

### Community 255 - "test_voice_barge_in_e2e"
Cohesion: 0.14
Nodes (5): BargeInLatencyManager, BargeInResult, _broadcast_barge_in(), BargeInStreamSwitchTest, ConcurrentBargeInTest

### Community 256 - "test_openapi_schema"
Cohesion: 0.09
Nodes (3): _build_schema(), SchemaAccessTest, SchemaGenerationTest

### Community 257 - "conversations/admin"
Cohesion: 0.11
Nodes (6): ConversationAdmin, LeadAdmin, NotificationAdmin, _make_plan_action(), OrganizationAdmin, ReportAdmin

### Community 258 - "test_market_registry (2)"
Cohesion: 0.18
Nodes (5): PhoneCountryResolver, get_market_config(), MarketConfig, register_market(), MarketRegistryTest

### Community 259 - "slo"
Cohesion: 0.13
Nodes (6): Command, _s(), ChannelReport, delivery_report(), _percentile(), _uuid()

### Community 260 - "conversations/views (2)"
Cohesion: 0.14
Nodes (8): Conflict, ConversationDetailView, ConversationSerializer, Meta, ConversationStateView, _own(), StateSerializer, Meta

### Community 261 - "analytics"
Cohesion: 0.17
Nodes (10): _counts(), detail_viewed(), detail_viewed_in_chat(), first_view_today(), is_bot(), local_day(), _managed_by(), record() (+2 more)

### Community 262 - "test_price_history"
Cohesion: 0.15
Nodes (7): PriceHistory, Meta, Source, ApiTest, BackfillTest, RecordingTest, _rows()

### Community 263 - "security/models"
Cohesion: 0.14
Nodes (8): ApiSecurityEvent, EventType, Meta, Severity, _compute_record_hash(), _get_chain_secret(), _make_event(), TestApiSecurityEventChain

### Community 265 - "test_agent_handover"
Cohesion: 0.13
Nodes (8): _make_jwt(), TestJWTMiddleware, TestOrgIsolation, _run(), TestWebSocketConsumer, _run(), _run(), _run()

### Community 267 - "test_owner_decisions"
Cohesion: 0.17
Nodes (4): client(), ExportTest, WithheldTest, streamed()

### Community 268 - "test_owner_decisions_s28"
Cohesion: 0.14
Nodes (4): DeleteTest, ExportForEveryoneTest, ParseTest, RemoteScrapeTest

### Community 269 - "test_slo (2)"
Cohesion: 0.17
Nodes (6): delivered(), DeliveryMetricTest, failures(), InboundTaskMetricTest, sample(), wa_client()

### Community 270 - "ai/tasks"
Cohesion: 0.14
Nodes (9): purge(), TokenUsageRecord, Meta, alert_security_violation(), purge_ai_traces(), purge_pending_actions(), record_token_usage(), purge() (+1 more)

### Community 271 - "audit/views"
Cohesion: 0.10
Nodes (6): AuditBenchmark, Meta, SizeUnit, AuditListView, BenchmarkDetailView, _serialize_benchmark()

### Community 272 - "test_runbooks"
Cohesion: 0.15
Nodes (8): whatsapp_api_error(), GuardrailCountTest, _resp(), RevokeSessionsTest, sample(), TokenHealthTest, get(), WhatsAppSendTest

### Community 273 - "smoke_test"
Cohesion: 0.22
Nodes (10): _key(), mark(), viewers(), viewers_from(), main(), _ms(), probe_health(), probe_webhook_post() (+2 more)

### Community 274 - "test_market_packs"
Cohesion: 0.13
Nodes (5): city_timezone(), listing_timezone(), ArabicReviewSheetTest, PackTest, TimezoneTest

### Community 275 - "fx_ecb"
Cohesion: 0.17
Nodes (8): fetch(), FxImportError, import_ecb(), parse(), per_usd(), store(), Command, import_ecb_fx_rates()

### Community 276 - "test_fbg_session"
Cohesion: 0.13
Nodes (6): MarketModerator, Meta, ModerationTest, api(), PlatformUserManagementTest, SessionBootstrapTest

### Community 277 - "investment"
Cohesion: 0.22
Nodes (12): Assumption, _balance(), calculate(), fig(), take(), comparable_rent(), _d(), InvestmentError (+4 more)

### Community 278 - "middleware"
Cohesion: 0.21
Nodes (12): ApiSecurityMiddleware, _extract_body_data(), _get_auth_context(), _get_client_ip(), _is_internal_ip(), _check_cross_tenant(), _check_jwt_anomaly(), _check_parameter_tampering() (+4 more)

### Community 279 - "DEVELOPMENT_TASKS (4)"
Cohesion: 0.19
Nodes (20): ADR-073 Permission matrix from URL conf; bandit gate on medium, ADR-074 Load test method; duplicate collapse ranks clustered rows only, ADR-075 Web servers, recovery targets and capacity model, Development Roadmap, T-6010 Backups and restore drill, T-6020 Load test vs NFR targets, T-6030 Security review pass, T-6040 Release check command (+12 more)

### Community 280 - "IMPLEMENTATION_LOG"
Cohesion: 0.15
Nodes (20): Implementation Log, KI-125 Slot ids masked as card numbers, PIIMaskingMiddleware, T-0007 AI side-effect guards (ADR-005/006), T-1011 MFA, T-1080 Listing lifecycle, T-1090b Request id + error envelope (ADR-017), T-1090c Query-param validation (+12 more)

### Community 281 - "/README"
Cohesion: 0.12
Nodes (16): manage.py rotate_field_keys (encryption key rotation), RealTron AI Backend README, AI backend selection (Gemini or local Ollama), FIELD_ENCRYPTION_KEYS / FIELD_HASH_KEY field-level encryption, Phone + OTP login (no username/password), scripts/dev/test.sh Docker test runner, manage.py seed_data demo users, Stack: Django 5 + DRF, PostgreSQL 15 + pgvector, Redis 7, Celery, gunicorn + daphne, ClamAV (+8 more)

### Community 282 - "slo-rules.test"
Cohesion: 0.10
Nodes (19): alertname, eval_time, exp_alerts, evaluation_interval, exp_annotations, exp_labels, labels, value (+11 more)

### Community 283 - "test_billing_views"
Cohesion: 0.11
Nodes (4): BillingInvoiceViewTest, BillingPortalViewTest, _developer(), OrgPaymentSettingsViewTest

### Community 284 - "test_org_membership"
Cohesion: 0.14
Nodes (5): _org(), OrgMembershipInviteTest, OrgMembershipListTest, OrgMembershipRemoveTest, _user()

### Community 285 - "test_search_indexes (2)"
Cohesion: 0.15
Nodes (3): ApiFullTextSearchTest, IndexPresenceTest, MigrationShapeTest

### Community 286 - "test_theme_config"
Cohesion: 0.13
Nodes (4): _make_branded_org(), TenantThemeEndpointTest, ThemeCachingTest, ThemeHostResolutionTest

### Community 287 - "middleware (2)"
Cohesion: 0.14
Nodes (8): _mask_like_a_body(), allowed_fields(), _compile_allowlist(), _fire_detection_events(), is_exempt(), _mask_strings_recursive(), report_detections(), _mask()

### Community 288 - "financial"
Cohesion: 0.16
Nodes (3): FinancialConfig, FinancialConfigLoader, FinancialConfigTest

### Community 289 - "test_duplicates"
Cohesion: 0.18
Nodes (8): hamming(), ApiTest, Base, ClusterTest, HashTest, photo(), picture(), SignalTest

### Community 290 - "permissions"
Cohesion: 0.22
Nodes (5): IsAgentOrAbove, IsOrgAdminMembership, IsOrgOwner, IsViewerOrAbove, OrgMembershipPermissionTest

### Community 291 - "test_observability (2)"
Cohesion: 0.17
Nodes (4): OtelDjangoMiddleware, OtelMiddlewareRequestTest, get_response(), OtelMiddlewareResponseTest

### Community 292 - "theme_views"
Cohesion: 0.15
Nodes (7): OrganizationTheme, Meta, _theme(), OrganizationThemeSerializer, Meta, OrgThemeView, ThemeConfigView

### Community 293 - "seed_load_data"
Cohesion: 0.16
Nodes (3): Command, _log_uniform(), _pick()

### Community 294 - "test_mvp_data_protection"
Cohesion: 0.16
Nodes (5): _content_fraud_check(), _fraud_risk_summary(), _sees_owner_flags(), FraudCheckService, AtRestTest

### Community 297 - "ci (2)"
Cohesion: 0.12
Nodes (19): name, needs, secrets, uses, with, name, needs, secrets (+11 more)

### Community 298 - "whatsapp_traffic"
Cohesion: 0.17
Nodes (4): MessageOutcome, TrafficResult, WhatsAppTrafficGenerator, _typed()

### Community 300 - "test_markets"
Cohesion: 0.12
Nodes (4): BackfillTest, DeriveMarketTest, MarketValidationTest, SeedTest

### Community 301 - "test_payment_webhooks_deal_lock"
Cohesion: 0.20
Nodes (6): bSecureDealLockWebhookTest, _deal(), _property(), SafepayDealLockWebhookTest, _signed_post(), _user()

### Community 302 - "test_whatsapp_inbound_resilience"
Cohesion: 0.17
Nodes (3): _dead_letters(), InboundRetryTest, WebhookDispatchFailureTest

### Community 303 - "markets/admin"
Cohesion: 0.14
Nodes (12): register(), AuditBenchmarkAdmin, PropertyAuditAdmin, FxRateAdmin, MarketAdmin, MarketModeratorAdmin, DocumentScanAdmin, FraudBlacklistAdmin (+4 more)

### Community 304 - "backfill"
Cohesion: 0.16
Nodes (9): _mirror(), pending(), run_batch(), unmatched(), Command, WhatsAppMessage, Direction, Meta (+1 more)

### Community 305 - "task_views"
Cohesion: 0.14
Nodes (7): LeadTaskViewSet, _refused(), TaskSerializer, Meta, TaskUpdateSerializer, Meta, _uuid()

### Community 306 - "test_circuit_breaker_sim"
Cohesion: 0.18
Nodes (4): ErrorRateTracker, _r(), ErrorRateTrackerTests, _record()

### Community 307 - "numbers"
Cohesion: 0.16
Nodes (6): _wa_phone_id(), Command, confirm(), meta_problem(), NumberError, numbers_of()

### Community 308 - "test_agent_handover (2)"
Cohesion: 0.14
Nodes (4): revert_orphaned_agent_sessions(), TestCeleryRevertTask, TestConversationModeField, TestHandoverEndpoints

### Community 309 - "docker-compose.prod"
Cohesion: 0.11
Nodes (17): image, mem_limit, restart, volumes, command, image, restart, volumes (+9 more)

### Community 310 - "docker-compose.prod (2)"
Cohesion: 0.18
Nodes (18): depends_on, condition, condition, clamav, db, migrate, migrate-eu, migrate-uk (+10 more)

### Community 311 - "API_AND_DATA_REQUIREMENTS"
Cohesion: 0.19
Nodes (17): Future-state API capability map (/api/v1), Conversation / Message / ConversationState entities, POST /api/v1/conversations/{id}/messages (SSE), Core target ERD, Database requirements DB-01..DB-10, API & Data Requirements, POST /api/v1/enquiries/, Enquiry entity (+9 more)

### Community 312 - "TECHNICAL_RECOMMENDATIONS"
Cohesion: 0.12
Nodes (17): External integrations & data sources catalogue, OutboxEvent entity, Django 5.2/DRF modular monolith (26 apps), Part D Technical requirements and NFRs, Technical Recommendations, Target architecture (14 bounded contexts, outbox, Celery queues, abstracted AI providers), TR-01 Enforce modular monolith boundaries (bounded contexts), TR-05 DB: PostGIS, location tree, FTS/GIN, composite indexes, expand/contract (+9 more)

### Community 313 - "ai-evals-live"
Cohesion: 0.11
Nodes (18): AI_BACKEND, ALLOWED_HOSTS, DATABASE_URL, DJANGO_SETTINGS_MODULE, GEMINI_API_KEY, REDIS_URL, SECRET_KEY, live (+10 more)

### Community 314 - "prometheus"
Cohesion: 0.11
Nodes (17): alerting, alertmanagers, static_configs, credentials_file, type, files, refresh_interval, global (+9 more)

### Community 316 - "test_guardrails (2)"
Cohesion: 0.18
Nodes (4): _make_lead(), _make_org(), _make_user(), TestInjectionDetection

### Community 317 - "test_investment"
Cohesion: 0.18
Nodes (5): ApiTest, CalculatorTest, CommentaryCheckTest, fig(), source()

### Community 319 - "test_unified_contacts"
Cohesion: 0.22
Nodes (6): api(), ApiTest, crm(), enquiry(), ViewTest, wa()

### Community 320 - "offer_views"
Cohesion: 0.17
Nodes (6): LeadOfferViewSet, OfferDecisionSerializer, OfferSerializer, Meta, _refused(), _uuid()

### Community 321 - "notifications/views"
Cohesion: 0.14
Nodes (5): MarkReadView, NotificationListView, PushDeviceSerializer, PushDeviceView, _serialize()

### Community 323 - "test_search_tsv"
Cohesion: 0.17
Nodes (6): search_vector(), ApiParityTest, BackfillTest, _legacy_search(), _matches_expression(), TriggerTest

### Community 324 - "test_monthly_reports"
Cohesion: 0.22
Nodes (7): _deals_section(), generate_monthly_report_content(), _leads_section(), _properties_section(), _top_agents_section(), GeneratorContentShapeTests, _make_period()

### Community 326 - "DEVELOPMENT_TASKS (5)"
Cohesion: 0.15
Nodes (17): ADR-003 Semantic response cache opt-in, non-personal intents only, ADR-004 Token usage captured via ContextVar, ADR-005 Server-side confirmation for side-effect AI tools, ADR-030 Durable confirmations (PendingAction), ADR-031 AI traces and cost (AITrace, ModelPrice), ADR-042 Context-free FAQ answers (replaces ADR-003 policy), T-0005 Semantic cache leakage fix, T-0006 Real token accounting (+9 more)

### Community 327 - "RISKS_AND_DEPENDENCIES"
Cohesion: 0.12
Nodes (15): TD-01 Plaintext secrets in DB, TD-07 CI broken paths (parent monorepo assumption), Assumptions log A-01..A-07, Dependencies D-01..D-13 (legal review, launch agencies, secondary LLM, KMS, PostGIS), Risks & Dependencies, R-01 Scraping Zameen/Graana legal risk (exp 20), R-04 Privacy non-compliance in launch market (exp 15), R-05 AI discrimination/steering (+7 more)

### Community 328 - "ci (3)"
Cohesion: 0.12
Nodes (17): AI_BACKEND, ALLOWED_HOSTS, DATABASE_URL, DEBUG, DJANGO_SETTINGS_MODULE, REDIS_URL, SECRET_KEY, WA_VERIFY_TOKEN (+9 more)

### Community 329 - "e2e"
Cohesion: 0.12
Nodes (14): jobs, journey, runs-on, steps, timeout-minutes, name, on, workflow_dispatch (+6 more)

### Community 330 - "test_cross_org_isolation"
Cohesion: 0.25
Nodes (9): make_scan(), _agent(), _client(), _deal(), _dev(), _lead(), _org(), _property() (+1 more)

### Community 331 - "test_audit_log_view"
Cohesion: 0.19
Nodes (4): AuditLogAccessTest, AuditLogFilterTest, AuditLogPaginationTest, _Base

### Community 332 - "test_audit_trail"
Cohesion: 0.15
Nodes (3): ChainTest, MirrorTest, _raw()

### Community 333 - "test_billing_webhooks"
Cohesion: 0.16
Nodes (4): _bsecure_post(), BSecureBillingWebhookTest, _safepay_post(), SafepayBillingWebhookTest

### Community 335 - "test_sanction_sync"
Cohesion: 0.13
Nodes (6): BeatScheduleTest, DeactivationTest, ManagementCommandTest, _mock_response(), NormalizationTest, UpsertIdempotencyTest

### Community 336 - "ai/admin"
Cohesion: 0.12
Nodes (5): AIInteractionAdmin, AIKillSwitchAdmin, AITraceAdmin, ModelPriceAdmin, PendingActionAdmin

### Community 337 - "compliance_filters"
Cohesion: 0.33
Nodes (10): _block_currency_mismatch(), _block_installment(), _block_location(), _check_price(), ComplianceResult, _human_handoff_reply(), _persist_violation(), _reroute_to_agent() (+2 more)

### Community 338 - "compliance_filters (2)"
Cohesion: 0.19
Nodes (6): ComplianceEngine, _load_property_by_id(), _redis_get(), _redis_set(), _register_compliance_context(), TestPropertyCache

### Community 340 - "compliance_service"
Cohesion: 0.17
Nodes (7): ScreeningResult, ComplianceService, SanctionScreeningResult, MatchType, Meta, ScreeningStatus, AmlSessionBlockTest

### Community 341 - "inventory/models"
Cohesion: 0.16
Nodes (11): ExternalPlatformConnection, ConflictResolution, Meta, Platform, SyncDirection, SyncStatus, dispatch_delta_to_platform(), _sign_payload() (+3 more)

### Community 342 - "test_listing_schema"
Cohesion: 0.15
Nodes (5): schema_errors(), ApiTest, ModelCleanTest, SchemaFormatTest, SeedTest

### Community 343 - "markets/views"
Cohesion: 0.23
Nodes (8): _cached(), _codes(), _dial_code(), _licence(), market_payload(), MarketDetailView, MarketListView, disclaimer()

### Community 347 - "prometheus-alerts"
Cohesion: 0.12
Nodes (15): description, runbook, summary, groups, interval, name, rules, severity (+7 more)

### Community 348 - "test_assignment_rules"
Cohesion: 0.37
Nodes (3): agent(), RankingTest, rules()

### Community 350 - "test_copilot_stream (3)"
Cohesion: 0.12
Nodes (3): CopilotLatencyTests, IntentExtractorTests, RouterTriggerTests

### Community 352 - "test_mvp_listings_alerts"
Cohesion: 0.18
Nodes (3): OnlyPublicListingsTest, ask(), PartnerApiTest

### Community 354 - "test_preferences (2)"
Cohesion: 0.21
Nodes (3): Base, FavouriteTest, SavedSearchApiTest

### Community 359 - "public_views (2)"
Cohesion: 0.15
Nodes (4): _create_stub_lead(), PublicPlatformStatsView, PublicReferralConvertView, PublicVerifyRedirectView

### Community 360 - "permissions (2)"
Cohesion: 0.30
Nodes (4): IsBillingAdmin, IsComplianceAdmin, IsSuperAdmin, PlatformPermissionTest

### Community 361 - "users/models"
Cohesion: 0.15
Nodes (4): OTPCode, Meta, Purpose, OTPEndpointsTest

### Community 362 - "docker-compose.prod (3)"
Cohesion: 0.18
Nodes (15): CELERY_CONCURRENCY, CELERY_QUEUES, CLAMAV_HOST, DB_CONN_MAX_AGE, DJANGO_SETTINGS_MODULE, GUNICORN_THREADS, GUNICORN_WORKERS, WEB_SERVER (+7 more)

### Community 363 - "KNOWN_ISSUES (2)"
Cohesion: 0.15
Nodes (15): ADR-002 Meaning of is_sandbox and listing visibility (visible_to), ADR-046 End-to-end journey over HTTP, ADR-048 One rule for what consumers see, ADR-050 Service-level objectives and measurement, ADR-052 Runbooks and the signals behind them, T-0004 Sandbox integrity + consumer visibility, T-1040 is_sandbox for unscoped leads, Go-live Section 51 SLO metrics, alerts and dashboards (+7 more)

### Community 364 - "capacity"
Cohesion: 0.15
Nodes (14): Runbook: capacity and recovery, NFR-PERF-001/002 (REST p95<=300ms, search p95<=400ms), PgBouncer transaction pooling (not needed at launch), Server sizing table (4 vCPU/8GB launch), WAL archiving / point-in-time recovery (not built), Web servers: gunicorn gthread 2x8 + daphne ws (KI-132), Runbook: load test, load_tests/nfr.js k6 NFR script (+6 more)

### Community 366 - "test_api_key_security (2)"
Cohesion: 0.33
Nodes (3): _make_key(), _make_org(), TestApiKeyManagerGeneration

### Community 367 - "test_billing_markets"
Cohesion: 0.19
Nodes (3): cfg(), InvoiceTest, RoutingTest

### Community 368 - "test_thread_safety (2)"
Cohesion: 0.35
Nodes (3): AttachmentTest, photo(), ThreadBase

### Community 369 - "embeddings"
Cohesion: 0.25
Nodes (8): _api_key(), _call(), embed(), embed_query(), EmbeddingUnavailable, model_name(), _normalise(), org_sources()

### Community 370 - "comparison_narrative"
Cohesion: 0.27
Nodes (9): cells(), check(), _close(), narrative(), _numbers(), table(), _text(), unknowns() (+1 more)

### Community 371 - "core/admin"
Cohesion: 0.15
Nodes (5): BackupRunAdmin, BackupRun, Kind, Meta, Status

### Community 372 - "test_observability_middleware (2)"
Cohesion: 0.30
Nodes (3): set_trace_context(), TraceContextFilterTests, get_response()

### Community 375 - "verification/models"
Cohesion: 0.23
Nodes (3): drop_old_cache_keys(), FraudBlacklist, Meta

### Community 376 - "docker-compose"
Cohesion: 0.14
Nodes (14): BASE_IMAGE, args, context, dockerfile, build, environment, image, platform (+6 more)

### Community 377 - "docker-compose (2)"
Cohesion: 0.14
Nodes (14): condition, db, redis, PROMETHEUS_ALLOWED_IPS, PROMETHEUS_METRICS_TOKEN, condition, web, build (+6 more)

### Community 378 - "PRODUCT_ROADMAP"
Cohesion: 0.19
Nodes (12): MVP Scope, Launch readiness checklist, MVP thesis (discover → enquire → verified agent → viewing), C.9 AI Listing Assistant, Product Roadmap, Estimation assumptions (team size, overlapping phases), Milestones M0-M5 (Safe baseline → Second market live), Phase 3 Professional Real Estate Workspace (+4 more)

### Community 379 - "ai-evals-live (2)"
Cohesion: 0.14
Nodes (14): WRITE, steps, env, if, name, run, uses, with (+6 more)

### Community 380 - "deploy"
Cohesion: 0.14
Nodes (14): COMPOSE_EXTRA_FILES, DEPLOY_DIR, PUBLIC_URL, REGISTRY_TOKEN, REGISTRY_USER, SMOKE_EXPECT_VERSION, SMOKE_LATENCY_MS, SMOKE_WA_VERIFY_TOKEN (+6 more)

### Community 384 - "test_observability (3)"
Cohesion: 0.18
Nodes (6): _make_admin(), _make_non_admin(), ObservabilityMetricsViewPermissionTest, OtelHealthViewMaskTest, TraceSearchViewTest, _uniq_phone()

### Community 386 - "users/apps"
Cohesion: 0.18
Nodes (3): MfaAdminAuthenticationForm, _drop_token(), UsersConfig

### Community 387 - "contract_migrations/README"
Cohesion: 0.23
Nodes (11): Agents staged contract migrations README, Organizations staged contract migrations README (T-1032b-2), 0016_drop_agent_organization_memberships, 0033_drop_admin_user (drop organizations.admin_user_id), ADR-013 phase C (membership model contract), Contract-migration gate on find_drift() CONTRACT_BLOCKERS, manage.py reconcile_memberships, Properties staged contract migrations README (T-1070g-2) (+3 more)

### Community 388 - "agents/models"
Cohesion: 0.17
Nodes (5): FreelanceAgentProfile, Meta, VerificationStatus, _isolated_cache(), FreelanceAgentProfileTest

### Community 389 - "pending_views"
Cohesion: 0.19
Nodes (7): decline(), NotConfirmable, result_text(), ActionNotPending, _own(), PendingActionSerializer, Meta

### Community 390 - "knowledge_files"
Cohesion: 0.21
Nodes (4): FileRefused, _pdf_text(), text_from_upload(), KnowledgeUploadSerializer

### Community 392 - "push"
Cohesion: 0.22
Nodes (8): PushDevice, Meta, Platform, _access_token(), configured(), _credentials_info(), message(), send_to_user()

### Community 393 - "sandbox"
Cohesion: 0.19
Nodes (3): contact_is_sandbox(), org_is_sandbox(), SandboxFollowsOrg

### Community 394 - "ci (4)"
Cohesion: 0.15
Nodes (12): concurrency, cancel-in-progress, group, env, IMAGE_PREFIX, REGISTRY, name, on (+4 more)

### Community 399 - "test_price_context"
Cohesion: 0.22
Nodes (4): ApiTest, ContextTest, listing(), loc()

### Community 400 - "billing/views (2)"
Cohesion: 0.20
Nodes (4): OrgPaymentSettingsView, OrgPaymentSettings, Gateway, Meta

### Community 401 - "test_backups (2)"
Cohesion: 0.29
Nodes (3): BackupStatusCollector, BackupMetricsTest, samples()

### Community 404 - "permissions (3)"
Cohesion: 0.17
Nodes (5): get_org_membership(), IsCRMOperator, IsSalesManager, IsTeamManager, _membership_role()

### Community 406 - "fallbacks"
Cohesion: 0.20
Nodes (3): LLMLocalFallback, WhisperLocalFallback, FallbackTests

### Community 407 - "docker-compose.prod (4)"
Cohesion: 0.23
Nodes (12): context, dockerfile, build, build, command, env_file, image, restart (+4 more)

### Community 408 - "KNOWN_ISSUES (3)"
Cohesion: 0.24
Nodes (12): ADR-008 Field-level encryption (Fernet) with blind index, ADR-012 Inbound WhatsApp retry policy under DB failure, ADR-014 Transactional outbox for outbound side effects, T-0010 Field-level encryption of secrets/PII, T-1020 Inbound WhatsApp retry/dead-letter, T-1021 Transactional outbox, Go-live Section 8 Transactional outbox rollout, KI-001 Credentials stored in plaintext DB columns (+4 more)

### Community 409 - "TESTING_STATUS"
Cohesion: 0.21
Nodes (11): T-6010 Backups and restore drill (ADR-071), T-6030 Security review pass (ADR-073), T-6040 check_release command (ADR-072), M6 Production Readiness, Bandit security gate, KI-034 flaky API-key test, KI-039 hung test run, makemigrations --check drift check (+3 more)

### Community 410 - "EXISTING_SYSTEM_ASSESSMENT (2)"
Cohesion: 0.23
Nodes (12): Grounding checker, PendingAction confirmation, ComplianceEngine output grounding (unwired), TD-05 Side-effect tools without server-side confirmation, TD-08 Output grounding not wired, GAP-002 Public listing read API, GAP-051 Side-effect confirmation, GAP-054 Output grounding (+4 more)

### Community 411 - "ai-evals-live (3)"
Cohesion: 0.17
Nodes (9): write_baseline, jobs, name, on, workflow_dispatch, inputs, default, description (+1 more)

### Community 412 - "ci (5)"
Cohesion: 0.24
Nodes (12): steps, GH_TOKEN, steps, steps, continue-on-error, env, id, if (+4 more)

### Community 419 - "knowledge_store (2)"
Cohesion: 0.20
Nodes (6): delete_org_source(), embed_pending(), _embedding_text(), pending_for(), KnowledgeChunk, Meta

### Community 420 - "stripe_service (2)"
Cohesion: 0.25
Nodes (4): _api_key(), BillingUnavailableError, _price_id(), _stripe_key()

### Community 421 - "compliance/views"
Cohesion: 0.24
Nodes (3): _audit_sanction(), ComplianceSanctionDetailView, _sanction_state()

### Community 423 - "enquiries/views"
Cohesion: 0.24
Nodes (4): warnings(), ThreadMessageSerializer, Meta, WarningTest

### Community 425 - "queue_monitor"
Cohesion: 0.35
Nodes (6): _cache(), _clear_isolation(), _get_isolated_orgs(), _get_isolation_threshold(), _isolate_tenant(), monitor_tenant_queues()

### Community 426 - "link_tokens"
Cohesion: 0.20
Nodes (4): exchange(), LinkTokenError, make(), LinkTokenTest

### Community 427 - "ics"
Cohesion: 0.31
Nodes (5): _esc(), _fold(), _utc(), viewing_ics(), CalendarTest

### Community 428 - "test_production_provisioner (2)"
Cohesion: 0.31
Nodes (3): MigrationResult, SandboxDataMigrator, SandboxDataMigratorTest

### Community 429 - "stub_server"
Cohesion: 0.25
Nodes (3): answer(), decide(), Handler

### Community 430 - "backups"
Cohesion: 0.22
Nodes (10): Runbook: backups and restore, Backup alerts (BackupMissing, BackupFailed, RestoreDrillOverdue, BackupStatusAbsent), ops/backup.sh (encrypted pg_dump, gpg AES-256), BackupRun record (record_backup_run), ops/restore_drill.sh monthly restore drill, Restoring production procedure (restore into new DB, swap names), RPO 24h / RTO 4h targets, ops/upload_s3.sh off-host S3 upload (+2 more)

### Community 431 - "prometheus (2)"
Cohesion: 0.18
Nodes (10): apiVersion, datasources, access, isDefault, jsonData, name, type, uid (+2 more)

### Community 432 - "api_traffic"
Cohesion: 0.33
Nodes (4): _call_api(), fire_deal_lock_attempt(), fire_inventory_ops(), _get_auth_token_for_org()

### Community 441 - "test_lead_scoring"
Cohesion: 0.27
Nodes (4): _capture_agent_request_lead(), connect_to_agent(), compute_score_factors(), ComputeScoreFactorsTests

### Community 442 - "billing/models"
Cohesion: 0.22
Nodes (5): expire_manual_plans(), OrgSubscription, Meta, Status, expire_manual_plans()

### Community 443 - "notifications/models"
Cohesion: 0.22
Nodes (6): Notification, Channel, Meta, Status, NotificationSerializer, Meta

### Community 444 - "users/views"
Cohesion: 0.29
Nodes (4): NotificationPreferenceSerializer, Meta, _preferences(), NotificationPreferencesView

### Community 446 - "delivery (2)"
Cohesion: 0.47
Nodes (8): _client(), deliver_image(), deliver_template(), _done(), _failed(), _permanent(), _row(), _status_event()

### Community 447 - "docker-compose (3)"
Cohesion: 0.20
Nodes (10): environment, DJANGO_SETTINGS_MODULE, PROMETHEUS_MULTIPROC_DIR, WORKER_METRICS_PORT, worker, build, command, env_file (+2 more)

### Community 448 - "docker-compose.prod (5)"
Cohesion: 0.20
Nodes (10): command, environment, image, pull_policy, restart, volumes, POSTGRES_DB, POSTGRES_PASSWORD (+2 more)

### Community 449 - "SESSION_HISTORY"
Cohesion: 0.33
Nodes (8): Claude as AI domain reviewer (ADR-090), Docker-over-SSH deploys with GitHub environment reviewers (ADR-053), Global launch backlog: 5 markets (ADR-089), Owner decisions (rounds 1-6), Operational runbooks, MVP criterion 15 (ADR-052), Self-hosted monitoring and email alerts (ADR-051), Session History, promtool SLO rule tests

### Community 450 - "ci (6)"
Cohesion: 0.20
Nodes (10): if, name, needs, outputs, permissions, runs-on, build, db_image_tag (+2 more)

### Community 451 - "deploy (2)"
Cohesion: 0.20
Nodes (10): cancel-in-progress, group, concurrency, environment, name, runs-on, timeout-minutes, name (+2 more)

### Community 452 - "realtron"
Cohesion: 0.20
Nodes (9): apiVersion, path, providers, allowUiUpdates, disableDeletion, folder, name, options (+1 more)

### Community 453 - "common"
Cohesion: 0.27
Nodes (5): compose(), fail(), record(), require_passphrase(), common.sh script

### Community 459 - "test_push_calendar"
Cohesion: 0.24
Nodes (3): DeviceTest, post(), resp()

### Community 460 - "test_runbooks (2)"
Cohesion: 0.24
Nodes (3): _anchors(), LLMSignalsTest, RunbookLinksTest

### Community 464 - "test_rbac_membership"
Cohesion: 0.22
Nodes (3): ClientProfile, Meta, CRMContactTest

### Community 467 - "docker-compose (4)"
Cohesion: 0.22
Nodes (9): build, command, depends_on, env_file, volumes, web, beat, condition (+1 more)

### Community 468 - "docker-compose.prod (6)"
Cohesion: 0.50
Nodes (9): healthcheck, interval, retries, start_period, test, timeout, healthcheck, healthcheck (+1 more)

### Community 469 - "ci (7)"
Cohesion: 0.22
Nodes (9): production-gate, permissions, actions, contents, if, name, needs, permissions (+1 more)

### Community 470 - "deploy (3)"
Cohesion: 0.22
Nodes (9): required, type, required, type, environment, image_tag, on, workflow_call (+1 more)

### Community 471 - "alertmanager"
Cohesion: 0.22
Nodes (8): receivers, name, route, group_by, group_interval, group_wait, receiver, repeat_interval

### Community 473 - "test_compliance_wiring"
Cohesion: 0.33
Nodes (3): ComplianceWiringTest, fake_chat(), with_ctx()

### Community 478 - "test_query_param_validation (2)"
Cohesion: 0.31
Nodes (3): HelperTest, _q(), SchemaParamsTest

### Community 481 - "confirmation"
Cohesion: 0.32
Nodes (5): _clean(), is_affirmative(), is_negative(), _matches(), AffirmativeParsingTest

### Community 484 - "listing_schema"
Cohesion: 0.32
Nodes (3): attribute_errors(), _value_error(), ValueValidationTest

### Community 487 - "docker-compose (5)"
Cohesion: 0.25
Nodes (8): image, ports, volumes, image, ports, services, alertmanager, redis

### Community 488 - "docker-compose (6)"
Cohesion: 0.46
Nodes (8): healthcheck, interval, retries, start_period, test, timeout, healthcheck, healthcheck

### Community 489 - "docker-compose (7)"
Cohesion: 0.25
Nodes (8): GF_SECURITY_ADMIN_PASSWORD, GF_USERS_ALLOW_SIGN_UP, depends_on, environment, image, ports, volumes, grafana

### Community 502 - "contacts"
Cohesion: 0.33
Nodes (3): annotate(), ContactError, _tags()

### Community 504 - "organizations/models"
Cohesion: 0.29
Nodes (3): ApiKeyThrottle, DeveloperApiKey, Meta

### Community 506 - "viewings/models"
Cohesion: 0.29
Nodes (4): AvailabilityException, Meta, ExceptionSerializer, Meta

### Community 507 - "docker-compose.prod (7)"
Cohesion: 0.29
Nodes (7): command, env_file, environment, image, restart, WORKER_METRICS_PORT, beat

### Community 508 - "docker-compose.prod (8)"
Cohesion: 0.29
Nodes (7): worker, command, env_file, expose, image, restart, volumes

### Community 509 - "docker-compose.prod (9)"
Cohesion: 0.29
Nodes (7): worker-hr, command, env_file, expose, image, restart, volumes

### Community 510 - "IMPLEMENTATION_LOG (2)"
Cohesion: 0.29
Nodes (7): KI-033 WhatsAppClient methods called on the class, KI-058 Document upload hardening and ClamAV (ADR-076), T-1020 WhatsApp inbound retry and dead-letter (ADR-012), T-1021 Transactional outbox (ADR-014), T-1022 Outbox adoption for whatsapp.text, T-1110 Image upload hardening, Not covered / testing gaps

### Community 511 - "IMPLEMENTATION_LOG (3)"
Cohesion: 0.38
Nodes (7): KI-132 gunicorn gthread for HTTP + daphne for WebSockets (ADR-075), T-4050 Duplicate clusters and fraud signals v2 (ADR-069), T-4051 Duplicate clusters collapsed in consumer search (ADR-070), T-6020 Load test vs NFR targets (ADR-074), KI-131 Duplicate collapse ranked every row, M4 AI Intelligence, k6 NFR load test (nfr.js)

### Community 512 - "IMPLEMENTATION_LOG (4)"
Cohesion: 0.29
Nodes (7): T-0004 Sandbox integrity (ADR-002), T-0010 Field encryption (ADR-008), T-1010 OTP hashing (ADR-011), T-1050 Market entity and market-neutral defaults (ADR-019/022), T-1060 Locations, geo search and geocoding (ADR-024), M0 Stabilisation, PK/PKR literal ratchet test

### Community 513 - "deploy (4)"
Cohesion: 0.33
Nodes (7): Runbook: deploys, Frozen MVP modules (deal lock, voice, syndication, scraping), GitHub environments with required reviewers (ADR-053), scripts/deploy/remote_deploy.sh (migrate, check_release, health wait, auto rollback), Rolling back by hand via IMAGE_TAG, manage.py check_release (release check), CI/CD pipeline (ci.yml -> deploy.yml, GHCR images, staging then reviewer-approved production)

### Community 514 - "chaos_report_20260525_163338"
Cohesion: 0.33
Nodes (6): manage.py replay_whatsapp_dead_letters, wa_buffer:<org> Redis chat reply buffer (KI-114), Chaos engineering report 20260525_163338, Chaos scenario: db-connection-pool-starvation (FAIL 3/5), End-to-end WhatsApp pipeline latency profile (P95 4.29s), Chaos scenario: redis-cache-layer-crash (PASS 5/5)

### Community 515 - "deploy (5)"
Cohesion: 0.29
Nodes (7): steps, if, name, run, uses, with, python-version

### Community 522 - "test_fbg_session47 (2)"
Cohesion: 0.29
Nodes (4): Base, InboxTest, ListingCountryTest, MigrationDataTest

### Community 528 - "test_search_empty"
Cohesion: 0.33
Nodes (3): _leaves(), NarrowsTest, _set()

### Community 532 - "0006_seed_us_ca_places"
Cohesion: 0.40
Nodes (3): Migration, unseed(), _used()

### Community 533 - "markets/apps"
Cohesion: 0.47
Nodes (3): MarketsConfig, _invalidate(), invalidate()

### Community 534 - "0002_data_migrate_from_developers"
Cohesion: 0.40
Nodes (3): create_orgs_from_developers(), Migration, _unique_slug()

### Community 535 - "preferences/tasks"
Cohesion: 0.47
Nodes (3): run_due(), purge_stale_preferences(), send_saved_search_alerts()

### Community 539 - "docker-compose (8)"
Cohesion: 0.33
Nodes (5): volumes, grafana_data, media_files, postgres_data, prometheus_data

### Community 540 - "docker-compose (9)"
Cohesion: 0.33
Nodes (6): command, depends_on, image, ports, volumes, prometheus

### Community 541 - "docker-compose.prod (10)"
Cohesion: 0.33
Nodes (6): command, depends_on, env_file, image, restart, migrate-eu

### Community 542 - "docker-compose.prod (11)"
Cohesion: 0.33
Nodes (6): command, depends_on, env_file, image, restart, migrate-uk

### Community 543 - "docker-compose.prod (12)"
Cohesion: 0.33
Nodes (6): web, env_file, image, ports, restart, volumes

### Community 544 - "docker-compose.prod (13)"
Cohesion: 0.33
Nodes (6): ws, env_file, image, ports, restart, volumes

### Community 545 - "IMPLEMENTATION_LOG (5)"
Cohesion: 0.40
Nodes (6): FBG frontend backend gaps (sessions 46-49, ADR-091..094), Staged contract migrations, T-1090a OpenAPI via drf-spectacular (ADR-016), KI-144 Admins with no platform role keep full access, Guard tests (public allow-list, data-protection map, staged numbering), OpenAPI error/warning budget ratchet

### Community 546 - "IMPLEMENTATION_LOG (6)"
Cohesion: 0.33
Nodes (6): T-1030 Membership consolidation (ADR-013), T-1031 RBAC on memberships (ADR-020), T-1032 Membership contract and invites (ADR-021), T-3070 Unified audit trail (ADR-060), T-3100 Unified contact and one message log (ADR-064), M3 Professional Workspace

### Community 547 - "IMPLEMENTATION_LOG (7)"
Cohesion: 0.40
Nodes (6): T-1070 Listing schema v2 (ADR-023), T-1100 Search indexes (ADR-015), T-5011/T-5013a Arabic search folding and evals (ADR-084/087), M1 Core Foundation, M5 Expansion (second market, partners), run_ai_evals offline eval gate

### Community 548 - "knowledge"
Cohesion: 0.40
Nodes (6): Runbook: knowledge answers, ai_knowledge_chunks corpus (get_market_info, ADR-080), manage.py ingest_knowledge (market packs, org FAQ, embed-pending), KNOWLEDGE_MAX_DISTANCE match strictness, Org admin knowledge API /api/v1/ai/knowledge/ (ADR-081), pypdf==7.1.0 (KI-141 org knowledge PDFs)

### Community 549 - "deploy (6)"
Cohesion: 0.33
Nodes (6): env, DB_IMAGE, DB_IMAGE_TAG, IMAGE_TAG, WEB_IMAGE, WORKER_IMAGE

### Community 568 - "whatsapp/models"
Cohesion: 0.40
Nodes (3): CopilotRecommendation, Meta, RecommendationType

### Community 569 - "ARCHITECTURE_DECISIONS (2)"
Cohesion: 0.50
Nodes (5): ADR-011 OTP codes stored as keyed HMAC, ADR-082 Seller confirmation code stored as keyed hash, T-1010 OTP hashing, KI-016 OTP codes stored in plaintext, KI-104 Seller confirmation token plain text

### Community 570 - "deploy (7)"
Cohesion: 0.40
Nodes (4): jobs, name, permissions, contents

### Community 571 - "remote_deploy"
Cohesion: 0.80
Nodes (4): compose(), fail(), probe(), remote_deploy.sh script

### Community 572 - "restore_drill"
Cohesion: 0.60
Nodes (4): cleanup(), on_error(), restore_drill.sh script, sql()

### Community 607 - "deploy (8)"
Cohesion: 0.50
Nodes (4): description, required, type, db_image_tag

### Community 608 - "upload_s3"
Cohesion: 0.83
Nodes (3): aws(), put(), upload_s3.sh script

## Knowledge Gaps
- **88 isolated node(s):** `ADR-001 Test env: project Docker image + throwaway Postgres/Redis`, `ADR-007 Test isolation: clear cache before every test`, `ADR-092 Frontend backend gaps FBG-063...085`, `ADR-093 Frontend backend gaps FBG-086...109`, `KI-003 Portal scraping in production search path` (+83 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 5589 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **297 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Property` connect `Property Models & Commands` to `AI Models & Tool Confirmation`, `Compliance & AI Cost Views`, `Test Fixtures & Feature Scoping`, `WhatsApp Inbox & Re-engagement`, `User Accounts & Auth`, `Enquiries & Data Exports`, `Leads API & Staff Permissions`, `Property Listings API`, `Agent Reports & Leaderboards`, `Verification, OCR & Config`, `Agent Profiles & Approval`, `AI Tool Schemas`, `test_fbg_session47 (2)`, `AI Guardrails`, `test_load_seed`, `Organizations, OTP & Masking`, `Listing Search Tests`, `Conversation Runtime Tests`, `Listing Geo Search`, `Lead Pipeline & Enquiry Tool`, `Markets Service`, `Side-Effect Proposals`, `Escrow Deals`, `WhatsApp Router & Feature Flags`, `Referrals & Viral Hooks`, `LLM Router & Circuit Breaker`, `Moderation Service`, `Appointments & Viewings Service`, `test_enquiries (3)`, `Listing Lifecycle`, `AI Grounding Checker`, `Comparison & FX Rates`, `test_sandbox_visibility`, `Moderation Tests`, `List Filters & Kill Switch List`, `Release Checks & System Config`, `Viewings Tests`, `seed_staging`, `Org License Validation`, `Geocoding`, `Location Matching`, `GDPR Erasure`, `Compliance View Tests`, `ledger`, `properties/admin`, `preferences/services`, `test_listing_contract`, `arabic_review_sheet`, `criteria`, `base`, `duplicates`, `listing_assistant`, `test_inventory_collision`, `public_listings`, `test_copilot_stream`, `conversations/views`, `test_inventory_sync`, `state_validator`, `test_compliance_filters`, `test_listing_analytics`, `test_fbg_session48`, `test_pending_actions`, `locations/models`, `test_listing_schema_v2`, `search`, `offers`, `test_search_indexes`, `test_membership_phase_c`, `audit/services`, `offline`, `test_enquiries`, `test_enquiries (2)`, `comparison`, `moderation/tasks`, `price_context`, `moderation/views`, `test_listing_assistant`, `test_size_v2`, `test_production_provisioner`, `context`, `payments/services`, `test_compliance_filters (3)`, `test_public_listings`, `test_ai_side_effect_guards`, `test_grounding`, `test_preferences`, `test_market_registry (2)`, `conversations/views (2)`, `test_price_history`, `test_owner_decisions`, `test_market_packs`, `test_fbg_session`, `investment`, `test_search_indexes (2)`, `test_duplicates`, `seed_load_data`, `test_markets`, `test_payment_webhooks_deal_lock`, `numbers`, `test_query_param_validation`, `test_search_tsv`, `test_monthly_reports`, `compliance_filters`, `compliance_filters (2)`, `test_listing_schema`, `test_mvp_listings_alerts`, `test_preferences (2)`, `test_agent_performance`, `test_listing_edit_rights`, `sandbox`, `test_price_context`, `test_ae_rent`, `test_production_provisioner (2)`, `test_mvp_listings_alerts (2)`, `test_poi`, `test_licences`, `test_query_param_validation (2)`, `test_taxonomy_amenities`, `test_geo`?**
  _High betweenness centrality (0.104) - this node is a cross-community bridge._
- **Are the 3 inferred relationships involving `make_developer()` (e.g. with `Organization` and `OrganizationMembership`) actually correct?**
  _`make_developer()` has 3 INFERRED edges - model-reasoned connections that need verification._
- **What connects `ADR-001 Test env: project Docker image + throwaway Postgres/Redis`, `ADR-007 Test isolation: clear cache before every test`, `ADR-092 Frontend backend gaps FBG-063...085` to the rest of the system?**
  _88 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Database Migrations` be split into smaller, more focused modules?**
  _Cohesion score 0.0057361376673040155 - nodes in this community are weakly interconnected._
- **Why does `Organization` connect `Agent Profiles & Approval` to `AI Models & Tool Confirmation`, `Compliance & AI Cost Views`, `Test Fixtures & Feature Scoping`, `WhatsApp Inbox & Re-engagement`, `test_api_key_security (5)`, `Property Listings API`, `Agent Reports & Leaderboards`, `test_lead_scoring (2)`, `test_load_seed`, `AI Guardrails`, `Property Models & Commands`, `Organizations, OTP & Masking`, `test_tenant_middleware (2)`, `Kill Switch & Knowledge Views`, `ingest_knowledge`, `Marketplace Campaigns & Org Roles`, `WhatsApp Media Pipeline`, `Markets Service`, `WhatsApp Router & Feature Flags`, `Referrals & Viral Hooks`, `AI Kill Switch`, `List Filters & Kill Switch List`, `seed_staging`, `Organization Config Overrides`, `Org License Validation`, `Commission Ledger`, `Org Membership`, `membership`, `test_audit_pipeline`, `test_membership_contract`, `arabic_review_sheet`, `test_org_registration`, `pipeline_views`, `test_regional_router`, `state_validator`, `test_whatsapp_resend`, `test_fbg_session48`, `test_provisioning_e2e`, `admin_views`, `billing/views`, `delivery`, `test_tenant_middleware`, `test_outbox_adoption`, `test_membership_phase_c`, `test_membership_consolidation`, `images`, `reports/tasks`, `test_enquiries`, `test_audit_pipeline (2)`, `test_error_envelope (2)`, `redis_injector`, `context`, `test_outbox_adoption (2)`, `test_compliance_filters (3)`, `test_audit_global`, `re_engagement`, `conversations/admin`, `ai/tasks`, `test_org_membership`, `permissions`, `seed_load_data`, `test_markets`, `test_whatsapp_inbound_resilience`, `numbers`, `test_guardrails (2)`, `test_cross_org_isolation`, `compliance_filters`, `test_compliance`, `test_api_key_security (2)`, `agents/models`, `stripe_service`, `sandbox`, `stripe_service (2)`, `middleware (3)`, `api_traffic`, `billing/models`, `test_api_key_security (4)`, `test_rbac_membership`, `test_media_pipelines (2)`?**
  _High betweenness centrality (0.048) - this node is a cross-community bridge._
- **Are the 275 inferred relationships involving `Property` (e.g. with `refresh_agent_performance_snapshots()` and `_load_property_by_id()`) actually correct?**
  _`Property` has 275 INFERRED edges - model-reasoned connections that need verification._
- **Should `AI Models & Tool Confirmation` be split into smaller, more focused modules?**
  _Cohesion score 0.016899584524901527 - nodes in this community are weakly interconnected._