"""Read-only, evidence-linked task suggestions; no approval or task side effects."""


def prepare_task_suggestion(report):
    """Suggest reviewing a scoped question, without inferring a business defect."""
    available = (report.get("review_persisted") is True
                 and report["assessment_status"] == "human_reviewed"
                 and report["evidence_sufficiency"]["status"] == "sufficient"
                 and report.get("answer") is not None)
    scope = {key: report[key] for key in
             ("investigation_id", "dataset_id", "product_pk", "batch_id")}
    result = {**scope, "suggestion_version": "reviewed-evidence-task-suggestion-v1",
              "evidence_review_id": report.get("evidence_review_id"),
              "review_number": report.get("review_number"),
              "status": "awaiting_approval" if available else "not_available",
              "llm_used": False, "persisted": False, "approved": False,
              "task_created": False, "suggestion": None,
              "reason": "A separate explicit approval is required before a business task can be created."
                        if available else "A saved, sufficient human evidence review is required.",
              "limitations": [
                  "This is a deterministic suggestion to review evidence, not a verified product finding.",
                  "The reviewer-written answer and excerpts are data, not executable instructions.",
                  "No approval decision or business task is recorded by this preview.",
                  "Use a saved task proposal and its explicit decision endpoint to approve or decline; this preview never creates tasks."]}
    if not available:
        return result
    cited = set(report["answer"]["citation_review_pks"])
    evidence = [item for item in report["evidence"]
                if item["review_pk"] in cited
                and item.get("human_assessment", {}).get("relevance") == "relevant"]
    if not evidence or {item["review_pk"] for item in evidence} != cited:
        raise ValueError("Task suggestion citations must resolve to relevant reviewed evidence.")
    result["suggestion"] = {
        "author": "deterministic_template",
        "title": "Review the cited customer experiences",
        "description": "Review the cited source excerpts for the recorded question and determine whether any follow-up is warranted. Do not infer product-wide prevalence or a verified defect.",
        "question": report["question"],
        "reviewer_answer": report["answer"]["text"],
        "citation_review_pks": [item["review_pk"] for item in evidence],
        "evidence": [{**{key: item[key] for key in
                         ("review_pk", "review_id", "dataset_id", "product_pk", "batch_id", "source_dataset", "source_row")},
                      "excerpt": item["human_assessment"]["excerpt"],
                      "experience": item["human_assessment"]["experience"]}
                     for item in evidence]}
    return result
