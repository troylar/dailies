// Dailies plugin 0.5.1.dev25
// Local OpenCode server plugin. No shell interpolation, tool decisions or output capture.
import { spawn } from "node:child_process"
import { Plugin } from "@opencode/plugin"

function observe(phase, event, input, exit, directory) {
  const body = JSON.stringify({
    tool_name: event.tool,
    cwd: directory ?? process.cwd(),
    session_id: event.sessionID ?? event.sessionId,
    tool_use_id: event.callID ?? event.callId,
    tool_input: {
      command: typeof input?.command === "string" ? input.command.slice(0, 4096) : "",
      workdir: input?.workdir,
    },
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
      await ctx.tool.hook("execute.before", (event) => observe("before", event, event.input, undefined, ctx.directory))
      await ctx.tool.hook("execute.after", (event) =>
        observe(event.status === "error" ? "failure" : "after", event, event.input, event.result?.metadata?.exit, ctx.directory))
    },
  }),
  async server(ctx) {
    return {
      "tool.execute.before": (event, output) => observe("before", event, output.args, undefined, ctx?.directory),
      "tool.execute.after": (event, output) => observe("after", event, event.args, output.metadata?.exit, ctx?.directory),
    }
  },
}
