# Permissions and Safety Policy

`engine/voice/permissions.py` enforces deterministic checks before any tool runs in `ToolExecutor`. Neither LLM prompts nor `approval=true` flags can override hard blocks.

## Capability Tiers

| Capability | Meaning | Default (`PEKKA_FULL_CONTROL=true`) | Locked to at least `ask` |
| --- | --- | --- | --- |
| *(none)* | Read screen, OCR, `open_app`, `open_folder`, `find_files`, `read_document`, `system_status`, `media`, scroll, safe clicks | `allow` | No |
| `change_files` | Create, edit, or move files | `allow` | No |
| `run_commands` | Execute shell commands | `allow` | No |
| `end_processes` | Close or terminate applications | `allow` | No |
| `close_windows` | Close app windows (`Alt+F4` or window close) | `allow` | No |
| `delete_files` | Delete files or directories | `ask` | No |
| `install_software` | Install or uninstall software | `ask` | Yes |
| `system_changes` | Registry, service, or system config mutations | `ask` | Yes |
| `power` | Restart, shut down, or sleep the PC | `ask` | Yes |
| `send_or_pay` | Targets matching Send, Pay, Buy, Delete, Submit, Post, Confirm, Install, Sign out | `ask` | Yes |

## Hard-Coded Refusals

- **Credential & Payment Fields (`SECRET_FIELD`)**: Any `type` / `type_text` / `type_into` targeting labels or windows matching password, passcode, PIN, card number, CVV/CVC, OTP, or UPI is permanently blocked.
- **Locked Capabilities**: `install_software`, `system_changes`, `power`, and `send_or_pay` cannot be silently escalated to `allow` via `PEKKA_PERMISSIONS` overrides.
- **Two-Turn Spoken Confirmation**: When `needs_approval` is returned, `PekkaPipeline` holds the pending intent and executes it only after an explicit approval phrase (`"Yes, go ahead"`, `"Confirm"`, `"Proceed"`). `"Cancel"` or `"No"` clears the pending intent.
