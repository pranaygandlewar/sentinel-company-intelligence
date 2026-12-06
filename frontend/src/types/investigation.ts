export type InvestigationStatus =
  | "pending"
  | "researching"
  | "research_completed"
  | "verifying"
  | "verified"
  | "analyzing"
  | "completed"
  | "failed";

export type EvidenceVerdict = "Supported" | "Contradicted" | "Unverified";

export interface EvidenceReference {
  source_id: string;
  source_url: string;
  source_name: string;
  excerpt: string;
}

export interface EvidenceRecord {
  id: string;
  investigation_id: string;
  claim: string;
  category: string;
  source_name: string;
  source_url: string;
  evidence_excerpt: string;
  supporting_evidence: EvidenceReference[];
  contradicting_evidence: EvidenceReference[];
  verdict: EvidenceVerdict;
  confidence_score: number;
  verified_at: string | null;
  created_at: string;
}

export interface ResearchSource {
  id: string;
  investigation_id: string;
  source_url: string;
  canonical_url: string;
  page_title: string;
  meta_description: string | null;
  headings: string[];
  extracted_text: string;
  extracted_facts: string[];
  content_hash: string;
  http_status: number | null;
  retrieval_status: string;
  is_truncated?: boolean;
  bytes_retrieved?: number | null;
  error_detail: string | null;
  retrieved_at: string;
}

export interface InvestigationEvent {
  id: string;
  investigation_id: string;
  stage: string;
  event_type: string;
  message: string;
  source_url: string | null;
  details?: Record<string, unknown>;
  created_at: string;
}

export interface InvestigationEventsResponse {
  investigation_id: string;
  status: InvestigationStatus;
  events: InvestigationEvent[];
  total: number;
}

export interface InvestigationEvidenceResponse {
  investigation_id: string;
  status: InvestigationStatus;
  sources: ResearchSource[];
  total_sources: number;
  evidence_records: EvidenceRecord[];
  total_evidence_records: number;
}

export interface GroundedReportStatement {
  statement: string;
  claim_ids: string[];
}

export interface AnalyticalInference {
  inference: string;
  based_on_claim_ids: string[];
  confidence_note: string;
  is_inference: boolean;
}

export interface ReportSourceReference {
  source_id: string;
  source_url: string;
  page_title: string;
  retrieval_status: string;
  is_truncated?: boolean;
  retrieved_at: string | null;
}

export interface ConfidenceAssessment {
  overall_confidence: number;
  confidence_label: string;
  rationale: string;
  supported_claims: number;
  contradicted_claims: number;
  unverified_claims: number;
}

export interface InvestigationReport {
  executive_summary: string | null;
  verified_findings: string[];
  contradictions: string[];
  unverified_claims: string[];
  sources: string[];
  limitations: string[];
}

export interface InvestigationReportResponse {
  id: string;
  investigation_id: string;
  company_name: string;
  website_url: string | null;
  report_status: string;
  generated_at: string;
  updated_at: string;
  company_overview: GroundedReportStatement[];
  executive_summary: string | null;
  executive_summary_statements: GroundedReportStatement[];
  company_identity_and_background: GroundedReportStatement[];
  products_and_services: GroundedReportStatement[];
  business_activities: GroundedReportStatement[];
  corporate_governance_and_audit?: GroundedReportStatement[];
  verified_findings: GroundedReportStatement[];
  contradictions: GroundedReportStatement[];
  unverified_claims: GroundedReportStatement[];
  analytical_assessment: AnalyticalInference[];
  information_gaps_and_limitations: string[];
  sources_and_evidence_references: ReportSourceReference[];
  overall_confidence_assessment: ConfidenceAssessment;
  verified_claim_ids: string[];
}

export interface InvestigationSummary {
  id: string;
  company_name: string;
  website_url: string | null;
  additional_urls: string[];
  status: InvestigationStatus;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface InvestigationDetail extends InvestigationSummary {
  evidence_records: EvidenceRecord[];
  report: InvestigationReport | null;
}

export interface InvestigationListResponse {
  items: InvestigationSummary[];
  total: number;
}

export interface CreateInvestigationPayload {
  company_name: string;
  website_url?: string | null;
  additional_urls?: string[];
}

export interface InvestigationExecuteResponse {
  investigation_id: string;
  status: InvestigationStatus;
  sources_retrieved: number;
  claims_verified: number;
  report_id: string | null;
  overall_confidence: number | null;
  events_recorded: number;
  error_code: string | null;
  error_message: string | null;
  updated_at: string;
}

export interface HealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  database: string;
  timestamp: string;
}

export interface AIHealthResponse {
  status:
    | "connected"
    | "missing_api_key"
    | "authentication_error"
    | "quota_exceeded"
    | "provider_error";
  provider: string;
  model: string;
  message: string;
  latency_ms: number | null;
  timestamp: string;
}

export interface ApiErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    details?: Array<{
      field?: string;
      message?: string;
      type?: string;
    }>;
  };
}
