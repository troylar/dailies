// Local OpenCode server plugin. No shell interpolation, tool decisions or output capture.
import { spawn } from "node:child_process"
import { Plugin } from "@opencode/plugin"

function observe(phase, event, input, exit) {
  if (!process.env.DAILIES_SESSION?.startsWith("opencode-")) return
  const body = JSON.stringify({
    tool_name: event.tool,
    session_id: event.sessionID ?? event.sessionId,
    tool_use_id: event.callID ?? event.callId,
    tool_input: { command: typeof input?.command === "string" ? input.command.slice(0, 4096) : "" },
    exit_code: typeof exit === "number" ? exit : undefined,
  })
  return new Promise((resolve) => {
    const done = () => resolve(undefined)
    const child = spawn("dailies", ["observe", "opencode", phase], {
      stdio: ["pipe", "ignore", "ignore"], timeout: 2500,
    })
    child.on("error", done).on("close", done)
    child.stdin.on("error", done).end(body)
  })
}

export default {
  ...Plugin.define({
    id: "dailies",
    async setup(ctx) {
      await ctx.tool.hook("execute.before", (event) => observe("before", event, event.input))
      await ctx.tool.hook("execute.after", (event) =>
        observe(event.status === "error" ? "failure" : "after", event, event.input, event.result?.metadata?.exit))
    },
  }),
  async server() {
    return {
      "tool.execute.before": (event, output) => observe("before", event, output.args),
      "tool.execute.after": (event, output) => observe("after", event, event.args, output.metadata?.exit),
    }
  },
}
