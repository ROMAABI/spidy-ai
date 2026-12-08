// Local bridge for OpenCode's remote grep.app MCP server (no credentials needed).
import { spawn } from "node:child_process";
const child = spawn(
  "npx",
  ["-y", "mcp-remote@latest", "https://mcp.grep.app"],
  { stdio: "inherit", env: process.env },
);
child.on("exit", (code) => process.exit(code ?? 0));
