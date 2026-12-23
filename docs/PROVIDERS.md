# Adding AIs: API keys or accounts, nothing else to change

Every AI is one block in `config/workers.yaml`. Blocks marked `enabled: auto` switch themselves
on as soon as they are set up, and are skipped instantly (with the reason) until then.
`workers_status` shows each one: READY, or what is missing.

## With an API key
Save the key as a **user environment variable** (never in a file, never in chat):

```powershell
[Environment]::SetEnvironmentVariable('OPENAI_API_KEY', 'paste-key-here', 'User')
```

Then restart the lead app. That's all.

| Worker | Variable | Notes |
|---|---|---|
| groq, openrouter, nvidia | GROQ_API_KEY, OPENROUTER_API_KEY, NVIDIA_API_KEY | free tiers |
| cerebras | CEREBRAS_API_KEY | free tier, very fast |
| muse_api | META_API_KEY | Meta Model API (Muse Spark), pay per use, dev.meta.ai |
| openai | OPENAI_API_KEY | GPT, pay per use; newest GPT picked automatically |
| anthropic | ANTHROPIC_API_KEY | Claude API, pay per use |
| google_ai | GEMINI_API_KEY | Gemini via AI Studio key (separate from the AI Pro plan) |
| xai | XAI_API_KEY | Grok, pay per use |
| mistral | MISTRAL_API_KEY | pay per use |
| deepseek | DEEPSEEK_API_KEY | pay per use |

Paid workers sit at the end of every route, after the free and subscription ones.

## With an account (sign in once in a terminal)
| Worker | Install | Sign in |
|---|---|---|
| gemini | Antigravity CLI | `agy` (Google AI Pro) |
| codex | `npm install -g @openai/codex` | `codex login` (ChatGPT account) |
| claude | Claude Code CLI | `claude` (Claude account); used when another app leads |
| muse | `irm https://dev.meta.ai/install.ps1 \| iex` | `muse login` needs Meta's **Muse Code** plan; or set META_API_KEY |
| cursor | Cursor CLI | set `enabled: auto` once installed |

## A new provider
Copy any block. OpenAI-compatible API: `type: openai`, `base_url`, `key_env`, and either a
fixed `model` or `model_pick` (regex list; the newest matching model is used). Command-line
agent: `type: cli`, `command`, `args` (use `{prompt_file_instruction}` and `{task_dir}`),
`signed_in_any` (["file:~/path", "env:VAR"]). Then add its name to the routes it should serve in
`config/routing.yaml`, by rank. `strength` (1-5) decides how hard a job it may get.

## Who leads
Any connected app can lead (`python connect_lead.py muse|claude`); the lead never hands work to
itself. Rules every lead follows: AGENTS.md.
