"""Markdown exporter for persisted SENTINEL intelligence reports."""

from app.schemas.investigation import InvestigationReportResponse


def _format_grounded_section(
    title: str,
    items: list,
) -> list[str]:
    if not items:
        return []
    lines = [f"## {title}", ""]
    for item in items:
        refs = ", ".join(f"`{cid}`" for cid in item.claim_ids)
        lines.append(f"- {item.statement} *(Claim Refs: {refs})*")
    lines.append("")
    return lines


def render_report_markdown(report: InvestigationReportResponse) -> str:
    """Render a persisted structured InvestigationReportResponse as Markdown."""
    lines: list[str] = [
        f"# SENTINEL Intelligence Report: {report.company_name}",
        "",
        f"- **Investigation ID:** `{report.investigation_id}`",
        f"- **Report ID:** `{report.id}`",
        f"- **Website:** {report.website_url or 'N/A'}",
        f"- **Report Status:** `{report.report_status}`",
        f"- **Generated At:** `{report.generated_at.isoformat()}`",
        f"- **Overall Confidence:** `{report.overall_confidence_assessment.overall_confidence:.2f}` ({report.overall_confidence_assessment.confidence_label.upper()})",
        "",
    ]

    lines.extend(_format_grounded_section("1. Company Overview", report.company_overview))

    if report.executive_summary:
        lines.extend(["## 2. Executive Summary", "", report.executive_summary, ""])
        if report.executive_summary_statements:
            for item in report.executive_summary_statements:
                refs = ", ".join(f"`{cid}`" for cid in item.claim_ids)
                lines.append(f"- {item.statement} *(Claim Refs: {refs})*")
            lines.append("")

    lines.extend(
        _format_grounded_section(
            "3. Company Identity and Background",
            report.company_identity_and_background,
        )
    )
    lines.extend(
        _format_grounded_section(
            "4. Products and Services",
            report.products_and_services,
        )
    )
    lines.extend(
        _format_grounded_section(
            "5. Business Activities",
            report.business_activities,
        )
    )
    lines.extend(
        _format_grounded_section(
            "Corporate Governance, Audit & Compliance",
            report.corporate_governance_and_audit,
        )
    )
    lines.extend(
        _format_grounded_section(
            "6. Verified Findings",
            report.verified_findings,
        )
    )
    lines.extend(
        _format_grounded_section(
            "7. Contradictions and Conflicting Information",
            report.contradictions,
        )
    )
    lines.extend(
        _format_grounded_section(
            "8. Unverified Claims",
            report.unverified_claims,
        )
    )

    if report.analytical_assessment:
        lines.extend(["## 9. Analytical Assessment (Inferences)", ""])
        for inf in report.analytical_assessment:
            refs = ", ".join(f"`{cid}`" for cid in inf.based_on_claim_ids)
            note = f" — *{inf.confidence_note}*" if inf.confidence_note else ""
            lines.append(f"- **[Inference]** {inf.inference}{note} *(Based on Claims: {refs})*")
        lines.append("")

    lines.extend(["## 10. Information Gaps and Limitations", ""])
    if report.information_gaps_and_limitations:
        for gap in report.information_gaps_and_limitations:
            lines.append(f"- {gap}")
    else:
        lines.append("- No additional information gaps recorded.")
    lines.append("")

    lines.extend(["## 11. Sources and Evidence References", ""])
    if report.sources_and_evidence_references:
        for src in report.sources_and_evidence_references:
            trunc_note = " **[TRUNCATED — partial document only]**" if src.is_truncated or src.retrieval_status == "truncated" else ""
            lines.append(
                f"- **{src.page_title}** (`{src.source_id}`): {src.source_url} "
                f"— status: `{src.retrieval_status}`{trunc_note}"
            )
    else:
        lines.append("- No retrieved sources recorded.")
    lines.append("")

    conf = report.overall_confidence_assessment
    lines.extend(
        [
            "## 12. Overall Confidence Assessment",
            "",
            f"- **Score:** `{conf.overall_confidence:.2f}` (`{conf.confidence_label}`)",
            f"- **Breakdown:** {conf.supported_claims} Supported · {conf.contradicted_claims} Contradicted · {conf.unverified_claims} Unverified",
            f"- **Rationale:** {conf.rationale}",
            "",
        ]
    )

    return "\n".join(lines)
