import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { spawn } from "node:child_process";
import { parse } from "yaml";

const mode = process.argv[2];
if (mode !== "dev" && mode !== "build" && mode !== "start") {
  throw new Error("Usage: node scripts/run-next.mjs <dev|build|start>");
}

const configPath = resolve(process.cwd(), "..", "config", "application.yml");
const config = parse(readFileSync(configPath, "utf8"));
const frontend = config?.frontend;
if (
  typeof frontend?.host !== "string" ||
  !Number.isInteger(frontend?.port) ||
  typeof frontend?.api_base_url !== "string" ||
  !frontend.api_base_url.trim()
) {
  throw new Error(
    `frontend.host, frontend.port and frontend.api_base_url must be configured in ${configPath}`,
  );
}

const backendBaseUrl =
  process.env.FRONTEND_API_BASE_URL?.trim() || frontend.api_base_url.trim();

const nextCli = resolve(
  process.cwd(),
  "node_modules",
  "next",
  "dist",
  "bin",
  "next",
);
const nextArgs =
  mode === "build"
    ? [nextCli, mode]
    : mode === "dev"
      ? [
          nextCli,
          mode,
          "--webpack",
          "--hostname",
          frontend.host,
          "--port",
          String(frontend.port),
        ]
      : [nextCli, mode, "--hostname", frontend.host, "--port", String(frontend.port)];
const detached = process.env.TECH_SUPPORT_DETACH_FRONTEND === "true";
const childPidFile = process.env.TECH_SUPPORT_FRONTEND_CHILD_PID_FILE?.trim();
const child = spawn(
  process.execPath,
  nextArgs,
  {
    detached,
    stdio: "inherit",
    env: {
      ...process.env,
      FRONTEND_API_BASE_URL: backendBaseUrl,
    },
  },
);

if (detached && childPidFile) {
  writeFileSync(childPidFile, `${child.pid}\n`, { mode: 0o600 });
}

if (detached) {
  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.once(signal, () => {
      child.kill(signal);
    });
  }
}

child.on("exit", (code, signal) => {
  if (signal) {
    process.kill(process.pid, signal);
    return;
  }
  process.exitCode = code ?? 1;
});
