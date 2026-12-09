# Contributing to OpenRCSP-SDK

Thank you for helping improve JieLi RCSP protocol support!

Before opening a PR, read:
- **[AGENTS.md](AGENTS.md)** — Repo boundaries, hardware invariants, golden-vector contract, and verification commands.
- **[skills/openrcsp-sdk/SKILL.md](skills/openrcsp-sdk/SKILL.md)** — Module map and Rust porting playbook.
- **[PROTOCOL.md](PROTOCOL.md)** — Wire-level RCSP specification.

For adding new earbud models or Linux desktop integrations, also see **[Adding a Device](https://github.com/JonyBepary/OpenRCSP/blob/main/docs/ADDING_A_DEVICE.md)** and **[Adding a Platform](https://github.com/JonyBepary/OpenRCSP/blob/main/docs/ADDING_A_PLATFORM.md)**.

## Local Verification

```bash
python3 -m unittest discover -s openrcsp_sdk/tests -t . -v
python3 -m openrcsp_sdk.cli --help
```
