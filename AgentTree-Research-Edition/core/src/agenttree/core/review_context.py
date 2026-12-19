"""Review evidence projections; complete history stays in the local journal."""
from copy import deepcopy
import json
from agenttree.core.candidates import selected_executions


def compact_review_evidence(context):
    """Keep a full copy of every distinct output and preserve its provenance."""
    result = deepcopy(context)
    references = {}
    known = {}
    manager_results = result.get("manager_review_result", {}).get("manager_results", [])
    execution_groups = [("/specialist_executions", result.get("specialist_executions", []))]
    for manager_pos, manager in enumerate(manager_results):
        for task_pos, outcome in enumerate(manager["subtask_outcomes"]):
            path = f"/manager_review_result/manager_results/{manager_pos}/subtask_outcomes/{task_pos}/executions"
            execution_groups.append((path, outcome["executions"]))
    for path, executions in execution_groups:
        for pos, execution in enumerate(executions):
            agent_result = execution.get("agent_result")
            if not agent_result or not agent_result.get("success"):
                continue
            try:
                identity = json.dumps(agent_result["output"], ensure_ascii=False, sort_keys=True, allow_nan=False)
            except (ValueError, TypeError, RecursionError):
                continue
            if len(identity) < 512:
                continue
            pointer = f"{path}/{pos}/agent_result/output"
            if identity in known:
                references[pointer] = known[identity]
                agent_result["output"] = None
            else:
                known[identity] = pointer
    if not references:
        return context
    result["agenttree_review_evidence"] = {"identical_output_at": references}
    return result

def execution_evidence(execution):
    result = execution.agent_result
    return {"subtask_id": execution.subtask_id, "specialist_id": execution.specialist_id,
            "status": execution.status.value, "agent_result": None if result is None else {
                "agent_id": result.agent_id, "success": result.success,
                "output": deepcopy(result.output), "error": result.error}}

def manager_evidence(manager):
    outcomes = []
    for outcome in manager.subtask_outcomes:
        latest = selected_executions(outcome)
        outcomes.append({"subtask_id": outcome.subtask_id, "manager_id": outcome.manager_id,
            "status": outcome.status.value, "decision": outcome.decision.value,
            "feedback": outcome.feedback, "revision_count": outcome.revision_count,
            "executions": [execution_evidence(item) for item in latest],
            "reviews": [{"decision": item.decision.value, "feedback": item.feedback,
                         "reviewer_id": item.reviewer_id} for item in outcome.reviews[-1:]]})
    return {"manager_id": manager.manager_id, "status": manager.status.value,
            "subtask_outcomes": outcomes,
            **{key: manager.metadata[key] for key in ("manager_output", "synthesis_error") if key in manager.metadata}}
