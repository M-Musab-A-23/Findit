"""Judge sealed outputs and build a sanitized display summary."""

from findit.eval.metrics import evaluate, mean, percentile


def summarize(raw, qrels, mode, category=None):
    selected = [question for question in qrels if category is None or question["intent"]==category]
    results = []
    times = []
    for question in selected:
        grades = {item.split(":")[0]:int(item.split(":")[1]) for item in question["grades"].split()}
        item = raw[mode][question["id"]]
        metrics = evaluate(item["ids"],grades,10)
        metrics["p5"] = evaluate(item["ids"],grades,5)["precision"]
        results.append(metrics)
        times.append(item["elapsed_ms"])
    return {
        "mode":mode,"status":"fixture","query_count":len(selected),
        "precision5":mean(row["p5"] for row in results),"recall10":mean(row["recall"] for row in results),
        "mrr10":mean(row["rr"] for row in results),"ndcg10":mean(row["ndcg"] for row in results),
        "p50_ms":percentile(times,50),"p95_ms":percentile(times,95),"p99_ms":percentile(times,99),
        "no_positive_queries":sum(row["ndcg"] is None for row in results),
        "unanswerable_no_hits":sum(row["ndcg"] is None and row["no_hit"] for row in results),
    }
