## Summary
<!-- Briefly describe what this PR changes and why. -->

## PR Type
- [ ] Protocol / SDK (`protocol.py`, `jieli_auth.py`, `state.py`, `eq.py`)
- [ ] New Device / Chipset Quirk
- [ ] Transport (`RFCOMM` / `L2CAP` / `BLE`)
- [ ] Bug Fix
- [ ] Docs / Tests / Golden Vectors

## Hardware Tested
- [ ] Unit tests / golden vectors only (no hardware)
- [ ] Real device tested (model + chipset: `...`)

## Guardrail Checklist
- [ ] Followed [AGENTS.md](../../AGENTS.md) boundaries and hardware invariants
- [ ] Added/updated deterministic hex vectors in `spec/test_vectors.json` (if protocol/parser changed)
- [ ] `python3 -m unittest discover -s openrcsp_sdk/tests -t . -v` passes
- [ ] No personal MAC addresses, `.btsnoop` traces, or vendor binaries included
