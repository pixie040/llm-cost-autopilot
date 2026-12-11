"""Aggregate persisted observations and calculate explicitly hypothetical costs."""
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from app.analytics_repository import ATTEMPT_SOURCE, FACTS, Snapshot, feedback_counts, validation_counts
from app.escalation import SMALL, STRONG
from app.schemas.analytics import (
    AnalyticsCosts, AnalyticsModels, AnalyticsQuery, AnalyticsSummary, AnalyticsTimeseries,
    CostGroup, FeedbackAnalytics, FeedbackCounts, Latency, ModelMetrics, RequestMetrics, ShadowPricing, SummaryGroup,
    TimeBucket, TimeseriesQuery, ValidationCounts,
)

INPUT_USAGE = "typeof(a.prompt_tokens)='integer' AND a.prompt_tokens>=0"
OUTPUT_USAGE = "typeof(a.completion_tokens)='integer' AND a.completion_tokens>=0"
RETURNED = "status='succeeded' AND completed_at IS NOT NULL AND final_model IS NOT NULL"


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def keyed(rows: list[dict]) -> dict:
    return {bool(row["simulated"]): row for row in rows}


def groups(query: AnalyticsQuery) -> tuple[bool, ...]:
    return (query.simulated,) if query.simulated is not None else (False, True)


def summary(snapshot: Snapshot, query: AnalyticsQuery) -> AnalyticsSummary:
    counts = keyed(snapshot.rows(f"""
        SELECT simulated, count(*) AS total, count(completed_at) AS completed,
        sum(status='succeeded') AS succeeded, sum(status='failed') AS failed,
        sum(status='pending') AS pending, sum(status='interrupted') AS interrupted,
        sum(attempts) AS attempts, sum(attempts>0) AS requests_with_attempts,
        sum(attempts=1) AS single_attempt, sum(attempts=2) AS two_attempts,
        sum(executed) AS requests_with_completed_attempts, sum(escalated) AS escalations,
        sum(CASE WHEN {RETURNED} THEN 1 ELSE 0 END) AS returned_answers,
        sum(CASE WHEN recovery_eligible THEN 1 ELSE 0 END) AS recovery_eligible,
        sum(CASE WHEN recovery_eligible AND second_validation='PASS' AND final_validation='PASS'
                      AND final_model=second_model AND final_model<>selected_model
            THEN 1 ELSE 0 END) AS contract_recoveries,
        sum(eligible_feedback) AS eligible_answers, {feedback_counts()}
        FROM facts GROUP BY simulated
    """, ctes=FACTS))
    validation = {}
    for name, column, population in [
        ("final", "final_validation", RETURNED),
        ("before", "first_validation", "escalated"),
        ("after", "second_validation", "escalated"),
    ]:
        validation[name] = keyed(snapshot.rows(
            f"SELECT simulated, {validation_counts(column, population)} FROM facts GROUP BY simulated",
            ctes=FACTS,
        ))
    validation["attempt"] = keyed(snapshot.rows(
        f"""SELECT c.simulated, {validation_counts("a.validation_status", "a.status='succeeded'")}
        {ATTEMPT_SOURCE} GROUP BY c.simulated"""
    ))
    request_latency = keyed(snapshot.latency("SELECT simulated,total_latency_ms AS ms FROM cohort"))
    attempt_latency = keyed(snapshot.latency(f"SELECT c.simulated,a.latency_ms AS ms {ATTEMPT_SOURCE}"))
    dimensions = {}
    for name, column in [
        ("initial_models", "selected_model"), ("final_models", "final_model"),
        ("predicted_complexity", "predicted_complexity"),
    ]:
        dimensions[name] = snapshot.rows(f"""
            SELECT simulated,{column} AS value,count(*) AS count FROM cohort
            WHERE {column} IS NOT NULL GROUP BY simulated,{column} ORDER BY {column}
        """)
    feedback_breakdowns = {}
    for name, column in [
        ("by_final_model", "final_model"), ("by_complexity", "predicted_complexity"),
        ("by_final_validation", "final_validation"),
    ]:
        feedback_breakdowns[name] = snapshot.rows(
            f"""SELECT simulated,{column} AS value,{feedback_counts()} FROM facts
            WHERE rating IS NOT NULL GROUP BY simulated,{column} ORDER BY {column}""", ctes=FACTS,
        )

    result = []
    for simulated in groups(query):
        raw = counts.get(simulated, {})
        req = RequestMetrics.model_validate(raw)
        req.average_attempts = ratio(req.attempts, req.requests_with_attempts)
        req.escalation_rate = ratio(req.escalations, req.requests_with_completed_attempts)
        returned = raw.get("returned_answers", 0)
        final = ValidationCounts.model_validate(validation["final"].get(simulated, {}))
        eligible = raw.get("recovery_eligible", 0)
        recovered = raw.get("contract_recoveries", 0)
        feedback = FeedbackAnalytics.model_validate({
            **raw, **{name: [row for row in rows if row["simulated"] == simulated]
                      for name, rows in feedback_breakdowns.items()},
        })
        feedback.coverage = ratio(feedback.count, feedback.eligible_answers)
        feedback.helpful_proportion = ratio(feedback.helpful, feedback.count)
        result.append(SummaryGroup(
            simulated=simulated, requests=req, **{
                name: {row["value"]: row["count"] for row in rows if row["simulated"] == simulated}
                for name, rows in dimensions.items()
            },
            request_latency=Latency.model_validate(request_latency.get(simulated, {})),
            attempt_latency=Latency.model_validate(attempt_latency.get(simulated, {})),
            attempt_validation=ValidationCounts.model_validate(validation["attempt"].get(simulated, {})),
            final_validation=final, returned_answers=returned,
            validation_coverage=ratio(returned - final.missing, returned),
            conclusive_pass_rate=ratio(final.passed, final.passed + final.failed),
            before_escalation=ValidationCounts.model_validate(validation["before"].get(simulated, {})),
            after_escalation=ValidationCounts.model_validate(validation["after"].get(simulated, {})),
            recovery_eligible=eligible, contract_recoveries=recovered, recovery_rate=ratio(recovered, eligible),
            feedback=feedback,
        ))
    return AnalyticsSummary(query=query, groups=result)


def models(snapshot: Snapshot, query: AnalyticsQuery) -> AnalyticsModels:
    result = {(simulated, model): ModelMetrics(simulated=simulated, model=model)
              for simulated in groups(query) for model in (SMALL, STRONG)}
    for column, attribute in [("selected_model", "initial_routes"), ("final_model", "final_responses")]:
        for row in snapshot.rows(f"""SELECT simulated,{column} AS model,count(*) AS count FROM cohort
                                 WHERE {column} IS NOT NULL GROUP BY simulated,{column}"""):
            key = bool(row["simulated"]), row["model"]
            metrics = result.setdefault(key, ModelMetrics(simulated=key[0], model=key[1]))
            setattr(metrics, attribute, row["count"])
    for row in snapshot.rows(f"""
        SELECT c.simulated,a.model_name AS model,count(*) AS attempts,
        sum(a.status='succeeded') AS succeeded,sum(a.status='failed') AS failed,
        sum(CASE WHEN {INPUT_USAGE} THEN a.prompt_tokens END) AS input_tokens,
        sum(CASE WHEN {OUTPUT_USAGE} THEN a.completion_tokens END) AS output_tokens,
        count(CASE WHEN {INPUT_USAGE} THEN 1 END) AS input_samples,
        count(CASE WHEN {OUTPUT_USAGE} THEN 1 END) AS output_samples,
        {validation_counts("a.validation_status", "a.status='succeeded'")}
        {ATTEMPT_SOURCE} GROUP BY c.simulated,a.model_name
    """):
        key = bool(row["simulated"]), row["model"]
        existing = result.get(key)
        result[key] = ModelMetrics(
            **row, validation=ValidationCounts.model_validate(row),
            initial_routes=existing.initial_routes if existing else 0,
            final_responses=existing.final_responses if existing else 0,
        )
    for row in snapshot.latency(f"SELECT c.simulated,a.model_name AS model,a.latency_ms AS ms {ATTEMPT_SOURCE}",
                                by_model=True):
        result[bool(row["simulated"]),row["model"]].latency = Latency.model_validate(row)
    for row in snapshot.rows(
        f"""SELECT simulated,final_model AS model,{feedback_counts()} FROM facts
        WHERE rating IS NOT NULL GROUP BY simulated,final_model""", ctes=FACTS,
    ):
        result[bool(row["simulated"]),row["model"]].feedback = FeedbackCounts.model_validate(row)
    return AnalyticsModels(query=query, models=[result[key] for key in sorted(result)])


def timeseries(snapshot: Snapshot, query: TimeseriesQuery) -> AnalyticsTimeseries:
    bucket = "substr(created_at,1,13)||':00:00Z'" if query.interval == "hour" else "substr(created_at,1,10)||'T00:00:00Z'"
    rows = snapshot.rows(f"""
        SELECT {bucket} AS bucket_start, simulated, selected_model, count(*) AS requests,
        sum(status='succeeded') AS succeeded, sum(status='failed') AS failed,
        sum(attempts) AS attempts, sum(escalated) AS escalations, count(rating) AS feedback
        FROM facts GROUP BY bucket_start,simulated,selected_model ORDER BY bucket_start,simulated
    """, ctes=FACTS)
    combined = {}
    for row in rows:
        key = row["bucket_start"], bool(row["simulated"])
        if key not in combined:
            combined[key] = TimeBucket(bucket_start=key[0], simulated=key[1], **{
                name: 0 for name in ("requests","succeeded","failed","attempts","escalations","feedback")
            }, initial_models={})
        point = combined[key]
        for name in ("requests","succeeded","failed","attempts","escalations","feedback"):
            setattr(point, name, getattr(point, name) + row[name])
        if row["selected_model"] is not None:
            point.initial_models[row["selected_model"]] = row["requests"]
    return AnalyticsTimeseries(query=query, buckets=list(combined.values()))


def costs(snapshot: Snapshot, query: AnalyticsQuery, pricing: ShadowPricing | None) -> AnalyticsCosts:
    rates = pricing.rates if pricing else {}
    placeholders = ",".join("?" for _ in rates) or "NULL"
    eligibility = f"""
        , usage AS (
            SELECT c.simulated,a.request_id,a.model_name,a.prompt_tokens,a.completion_tokens,
                   a.completed_at IS NOT NULL AND a.status IN ('succeeded','failed') AS executed,
                   ({INPUT_USAGE}) AND ({OUTPUT_USAGE}) AS has_usage,
                   coalesce(a.model_name IN ({placeholders}),0) AS has_rate
            {ATTEMPT_SOURCE}
        ), eligible AS (SELECT *, executed AND has_usage AND has_rate AS estimated FROM usage)
    """
    totals = keyed(snapshot.rows("""
        SELECT simulated,count(*) AS attempts,sum(executed) AS completed_attempts,
            sum(estimated) AS estimated_attempts,
            sum(executed AND NOT has_usage) AS missing_usage_attempts,
            sum(executed AND NOT has_rate) AS missing_rate_attempts
        FROM eligible GROUP BY simulated
    """, ctes=eligibility, parameters=tuple(rates)))
    requests = keyed(snapshot.rows("""
        SELECT simulated,count(*) AS requests_with_attempts,sum(complete) AS fully_estimated_requests
        FROM (SELECT simulated,request_id,min(estimated) AS complete FROM eligible GROUP BY simulated,request_id)
        GROUP BY simulated
    """, ctes=eligibility, parameters=tuple(rates)))
    priced = snapshot.rows("""
        SELECT simulated,model_name,sum(prompt_tokens) AS input_tokens,sum(completion_tokens) AS output_tokens
        FROM eligible WHERE estimated GROUP BY simulated,model_name
    """, ctes=eligibility, parameters=tuple(rates))
    with localcontext() as ctx:
        ctx.prec = 50
        subtotals = {}
        for row in priced:
            rate = rates[row["model_name"]]
            value = (row["input_tokens"] * rate.input_per_million +
                     row["output_tokens"] * rate.output_per_million) / Decimal(1_000_000)
            key = bool(row["simulated"])
            subtotals[key] = subtotals.get(key, Decimal(0)) + value
        result = []
        for simulated in groups(query):
            raw = totals.get(simulated, {})
            attempts = raw.get("attempts", 0)
            estimated = raw.get("estimated_attempts", 0)
            subtotal = subtotals.get(simulated)
            if subtotal is not None:
                subtotal = subtotal.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_EVEN)
            status = "unavailable" if not estimated else "complete" if estimated == attempts else "partial"
            result.append(CostGroup(
                simulated=simulated,status=status,attempts=attempts,
                completed_attempts=raw.get("completed_attempts", 0),estimated_attempts=estimated,
                excluded_attempts=attempts-estimated,attempt_coverage=ratio(estimated,attempts),
                missing_usage_attempts=raw.get("missing_usage_attempts",0),
                missing_rate_attempts=raw.get("missing_rate_attempts",0),
                requests_with_attempts=requests.get(simulated,{}).get("requests_with_attempts",0),
                fully_estimated_requests=requests.get(simulated,{}).get("fully_estimated_requests",0),
                estimated_subtotal=subtotal,complete_total=subtotal if status == "complete" else None,
            ))
    return AnalyticsCosts(query=query,currency=pricing.currency if pricing else None,
                          pricing_version=pricing.version if pricing else None,groups=result)
