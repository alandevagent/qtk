---
name: e2e
description: Run qtk's end-to-end tests against the real QNX 8.0 QEMU target inside WSL and summarise the result. Use when asked to run e2e, verify against QNX, or prove a command works on the target.
---

1. Read the `qnx-target` skill for how to reach the VM and source the SDK.
2. Check the VM answers: `wsl -d Ubuntu-24.04 -- ssh -o BatchMode=yes -o ConnectTimeout=5 qnxvm uname -a`.
   If it doesn't, say so and stop; do not try to fix licensing or sign-in yourself.
3. Run from the repo inside WSL (separate venv from Windows' `.venv`). Write this to a script and pipe it
   in with `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-24.04 -u root -- bash -s < script.sh`:
   ```
   cd /mnt/d/Projects/QNX
   export UV_PROJECT_ENVIRONMENT=/root/.venvs/qtk UV_LINK_MODE=copy QTK_CONFIG=/root/.config/qtk/targets.toml
   source /root/qnx800/qnxsdp-env.sh >/dev/null
   ~/.local/bin/uv run -q pytest -m e2e -v -p no:cacheprovider
   ```
   If the VM is down, `bash scripts/qnxvm.sh start` boots it (about 30 s).
4. Report each test as pass/fail with the one-line reason for failures. Keep full logs out of the reply.
5. Never report performance figures about QNX itself (licence 4.6(i)); our own coverage % and test counts are fine.
