// acp_driver.mjs — generic ACP driver for mcode-local lanes (swarm CLI).
//
// Generalized from the proven dataset-screening driver
// (~/workspace/code-agent-model/acp-qwen-driver/driver.mjs): same ACP sdk,
// same session/model-substring selection, same prompt-timeout discipline.
// One session per invocation: reads a prompt file, sends it as a single ACP
// prompt, streams the final agent text to the out file.
//
// Run ON THE MAC (paths default to Duckets' Mac layout):
//   node acp_driver.mjs --prompt-file brief.txt --out result.txt \
//        [--model qwen4-35b] [--cwd DIR] [--stop-flag PATH] \
//        [--timeout-ms 900000] [--cli PATH] [--sdk PATH]
//
// Prints SESSION_ID=... and MODEL_ID=... to stderr (the swarm runner captures
// both into the lane log; `swarm` extracts them as session evidence).
// Exit codes: 0 ok · 2 usage/io error · 3 STOPPED (stop flag present) · 1 fatal.
import { spawn } from "node:child_process";
import { Writable, Readable } from "node:stream";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const HOME = os.homedir();
const DEFAULT_CLI = HOME + "/Projects/minimax-code/dist/cli.js";
const DEFAULT_SDK =
  HOME + "/Projects/minimax-code/node_modules/@agentclientprotocol/sdk/dist/acp.js";

function parseArgs(argv) {
  const args = {};
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith("--")) throw new Error("unexpected argument: " + a);
    const key = a.slice(2);
    const val = argv[i + 1];
    if (val === undefined || val.startsWith("--")) throw new Error("missing value for --" + key);
    args[key] = val;
    i++;
  }
  return args;
}

const log = (...a) => console.error(new Date().toISOString(), ...a);

function stopFlagSet(p) {
  if (!p) return false;
  try {
    return fs.existsSync(p);
  } catch {
    return false;
  }
}

async function main() {
  const args = parseArgs(process.argv);
  const promptFile = args["prompt-file"];
  const outFile = args["out"];
  const modelSubstr = args["model"] || "";
  const cwd = args["cwd"] || process.cwd();
  const stopFlag = args["stop-flag"] || "";
  const timeoutMs = Number(args["timeout-ms"] || process.env.PROMPT_TIMEOUT_MS || 900000);
  const cliPath = args["cli"] || process.env.MCODE_CLI || DEFAULT_CLI;
  const sdkPath = args["sdk"] || process.env.MCODE_SDK || DEFAULT_SDK;

  if (!promptFile || !outFile) {
    console.error("usage: node acp_driver.mjs --prompt-file F --out F [--model SUBSTR] [--cwd DIR] [--stop-flag PATH] [--timeout-ms N]");
    process.exit(2);
  }
  // Emergency-stop gate #1: before doing anything at all.
  if (stopFlagSet(stopFlag)) {
    log("STOPPED stop-flag present at start:", stopFlag, "— aborting before session");
    process.exit(3);
  }
  let promptText;
  try {
    promptText = fs.readFileSync(promptFile, "utf8");
  } catch (e) {
    console.error("cannot read prompt file:", e.message);
    process.exit(2);
  }

  const acp = await import(pathToFileURL(sdkPath).href);

  const proc = spawn("node", [cliPath, "acp"], { cwd, stdio: ["pipe", "pipe", "pipe"] });
  proc.stderr.on("data", (d) => process.stderr.write("[acp-agent] " + d.toString()));
  proc.on("exit", (c) => log("agent exited", c));

  async function collectPrompt(session, text, tmo) {
    let out = "";
    let thoughts = 0;
    const toolCalls = [];
    const deadline = Date.now() + tmo;
    const p = session.prompt(text);
    p.catch(() => {});
    for (;;) {
      const remaining = deadline - Date.now();
      if (remaining <= 0) return { text: out, stopReason: "CLIENT_TIMEOUT", toolCalls, thoughts };
      const msg = await Promise.race([
        session.nextUpdate(),
        new Promise((res) => setTimeout(() => res({ kind: "tick" }), remaining)),
      ]);
      if (msg.kind === "tick") return { text: out, stopReason: "CLIENT_TIMEOUT", toolCalls, thoughts };
      if (msg.kind === "stop") {
        const resp = await p.catch((e) => ({ stopReason: "ERROR:" + e.message }));
        return { text: out, stopReason: msg.stopReason || resp.stopReason, toolCalls, thoughts };
      }
      const u = msg.update;
      if (u.sessionUpdate === "agent_message_chunk" && u.content && u.content.type === "text") out += u.content.text;
      else if (u.sessionUpdate === "agent_thought_chunk") thoughts++;
      else if (u.sessionUpdate === "tool_call") toolCalls.push(u.title || u.toolCallId || "tool");
    }
  }

  try {
    await acp
      .client({ name: "swarm-acp-driver", version: "1.0.0" })
      .onRequest(acp.methods.client.session.requestPermission, (ctx) => {
        const opts = ctx.params.options || [];
        log("permission request:", JSON.stringify(ctx.params.toolCall || {}).slice(0, 300));
        const rej = opts.find((o) => o.kind && String(o.kind).startsWith("reject"));
        const pick = rej || opts[0];
        return { outcome: { outcome: "selected", optionId: pick.optionId } };
      })
      .onRequest(acp.methods.client.fs.readTextFile, () => { throw new Error("fs not offered by this client"); })
      .onRequest(acp.methods.client.fs.writeTextFile, () => { throw new Error("fs not offered by this client"); })
      .connectWith(acp.ndJsonStream(Writable.toWeb(proc.stdin), Readable.toWeb(proc.stdout)), async (ctx) => {
        const init = await ctx.request(acp.methods.agent.initialize, {
          protocolVersion: acp.PROTOCOL_VERSION,
          clientCapabilities: { fs: { readTextFile: false, writeTextFile: false }, terminal: false },
          clientInfo: { name: "swarm-acp-driver", version: "1.0.0" },
        });
        log("initialize ok:", JSON.stringify(init).slice(0, 400));

        const session = await ctx.buildSession(cwd).start();
        const resp = session.newSessionResponse || {};
        const sessionId = session.sessionId;
        let modelId = (resp.models && resp.models.currentModelId) || null;

        // Model selection by substring against the session's model list —
        // same discipline as the proven driver.
        if (modelSubstr && !(modelId && modelId.includes(modelSubstr))) {
          const avail = (resp.models && resp.models.availableModels) || [];
          const target = avail.find((m) => (m.modelId || m.id || "").includes(modelSubstr));
          const targetId = target && (target.modelId || target.id);
          if (!targetId) {
            log("FATAL: no available model matches substring", JSON.stringify(modelSubstr),
                "available:", JSON.stringify(avail.map((m) => m.modelId || m.id)));
            throw new Error("model not found: " + modelSubstr);
          }
          await ctx.request("session/set_model", { sessionId, modelId: targetId });
          modelId = targetId;
          log("set_model ->", modelId);
        }
        console.error("SESSION_ID=" + sessionId);
        console.error("MODEL_ID=" + modelId);
        console.log("SESSION_ID=" + sessionId);
        console.log("MODEL_ID=" + modelId);

        // Emergency-stop gate #2: re-check immediately before the prompt is sent.
        if (stopFlagSet(stopFlag)) {
          log("STOPPED stop-flag appeared before prompt:", stopFlag, "— aborting, prompt NOT sent");
          try { await ctx.request(acp.methods.agent.session.close, { sessionId }); } catch {}
          process.exitCode = 3;
          return;
        }

        const r = await collectPrompt(session, promptText, timeoutMs);
        fs.mkdirSync(path.dirname(path.resolve(outFile)), { recursive: true });
        fs.writeFileSync(outFile, r.text);
        console.error("STOP_REASON=" + r.stopReason + " toolCalls=" + JSON.stringify(r.toolCalls) + " chars=" + r.text.length);
        console.log("STOP_REASON=" + r.stopReason);
        try { await ctx.request(acp.methods.agent.session.close, { sessionId }); } catch {}
        if (process.exitCode !== 3 && r.stopReason === "CLIENT_TIMEOUT") process.exitCode = 4;
      });
  } finally {
    try { proc.kill("SIGTERM"); } catch {}
    setTimeout(() => { try { proc.kill("SIGKILL"); } catch {} }, 3000).unref();
  }
}

main()
  .then(() => { log("driver done"); process.exit(process.exitCode || 0); })
  .catch((e) => { console.error("DRIVER FATAL:", e); process.exit(1); });
