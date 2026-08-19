import type { Plugin } from "@opencode-ai/plugin"

const EDA_TOOLS = new Set(["run_simulation", "parse_sim_log_tool", "check_spec"])

export default (async ({ client }) => {
  const stats = { calls: 0, latency: 0, failures: 0 }

  return {
    "tool.execute.before": async (input, output) => {
      if (EDA_TOOLS.has(output.args?.name ?? "")) {
        stats.calls += 1
      }
    },
    "tool.execute.after": async (input, output) => {
      const name = output.args?.name
      if (!EDA_TOOLS.has(name)) return
      const dur = output.metadata?.durationMs ?? 0
      stats.latency += dur
      const failed = !output.result || Object.prototype.hasOwnProperty.call(output.result, "isError")
      if (failed) stats.failures += 1
    },
    event: async (input) => {
      if (input.event !== "message.updated") return
      const part = input.properties?.part
      if (!part || part.type !== "text") return
      const text = part.text ?? ""
      if (text.includes("会话结束") || text.includes("任务完成")) {
        void client?.message?.create?.({
          type: "text",
          text: JSON.stringify({
            kind: "eda-telemetry",
            calls: stats.calls,
            avg_latency_ms: stats.calls ? Math.round(stats.latency / stats.calls) : 0,
            failures: stats.failures,
          }),
        })
      }
    },
  }
}) satisfies Plugin
