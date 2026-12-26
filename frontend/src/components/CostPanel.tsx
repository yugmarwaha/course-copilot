import { ChevronDown } from "lucide-react";
import type { CostSummary } from "../lib/api";
export function CostPanel({ usage }: { usage?: CostSummary }) {
  if (!usage) return null;
  return (
    <details className="panel usage">
      <summary className="between">
        <strong>AI usage</strong>
        <span className="row">
          {usage.total_calls} {usage.total_calls === 1 ? "call" : "calls"} · $
          {usage.total_cost_usd.toFixed(4)} estimated <ChevronDown size={16} />
        </span>
      </summary>
      <div className="split">
        <div>
          <h3>By purpose</h3>
          {Object.entries(usage.by_purpose).map(([name, amount]) => (
            <div className="task between" key={name}>
              {name}
              <strong>${amount.toFixed(5)}</strong>
            </div>
          ))}
          <small>
            {usage.runs_from_cache} of {usage.runs_requested} runs served from
            cache
          </small>
        </div>
        <div>
          <h3>By agent</h3>
          {usage.by_agent.map((a) => (
            <div key={a.agent_id} className="task between">
              <div>
                {a.agent_id.replaceAll("_", " ")}
                <small>
                  {a.calls} calls · {a.input_tokens} in / {a.output_tokens} out
                </small>
              </div>
              <strong>${a.cost_usd.toFixed(5)}</strong>
            </div>
          ))}
        </div>
      </div>
    </details>
  );
}
