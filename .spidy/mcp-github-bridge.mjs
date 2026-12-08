// Local bridge for OpenCode's remote GitHub MCP server.
// The token is never stored in config — it must come from the environment.
import { spawn } from "node:child_process";

const token = process.env.GITHUB_MCP_TOKEN || process.env.GITHUB_TOKEN;
if (!token) {
  console.error("GITHUB_MCP_TOKEN (or GITHUB_TOKEN) is required for the GitHub MCP server");
  process.exit(1);
}
const child = spawn(
  "npx",
  [
    "-y", "mcp-remote@latest",
    "https://api.githubcopilot.com/mcp",
    "--header", `Authorization: Bearer ${token}`,
  ],
  { stdio: "inherit", env: process.env },
);
child.on("exit", (code) => process.exit(code ?? 0));
