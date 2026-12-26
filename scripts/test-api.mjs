import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const result = spawnSync(
  "uv",
  [
    "run",
    "--directory",
    "api",
    "python",
    "-m",
    "pytest",
    ...process.argv.slice(2),
  ],
  {
    cwd: root,
    stdio: "inherit",
    shell: false,
    env: {
      ...process.env,
      UV_CACHE_DIR: path.join(root, "api/.local/uv-cache"),
    },
  },
);
process.exit(result.status ?? 1);
