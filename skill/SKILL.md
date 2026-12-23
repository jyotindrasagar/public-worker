---
name: worker-module
description: The user's own worker module (also called "my worker module" or "my setup module"). Use it in any project to hand routine, bulk, reading-heavy, vision or parallel work to other AIs (local Ollama model, Gemini via Antigravity, a free-model swarm, and later DeepSeek, Cursor and others) while Claude stays the lead; to set up or update a project's rule system (.brain/: rules, state, decisions); or when the user states a rule ("always…", "never…", "from now on…", "make that a rule"). Also use it when the user asks to pull up, open, work on or improve the worker module or setup module itself.
---

# Worker module

1. Read the playbook: `{{ROOT}}\PLAYBOOK.md`. It is the single source of
   truth and changes over time, so read it fresh rather than from memory.
2. Use the `worker` MCP tools it describes: `workers_status`, `delegate`, `swarm`,
   `task_close`, `brain_init`, `rule_add`, `brain_status`, `worker_stats`.
3. If those tools are missing, the MCP server isn't registered in this session. Tell the user
   and point to `{{ROOT}}\README.md` → "Install".

## When the user asks to pull up / open / work on the module itself
If the user keeps a chat for the module (for example "My Worker Module"), find it with the app's session tools and
offer to open it. Otherwise work on the files in `{{ROOT}}` directly (README.md explains the layout).
