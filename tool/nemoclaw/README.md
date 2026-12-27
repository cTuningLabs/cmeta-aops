# nemoclaw: NVIDIA NemoClaw, agents in OpenShell sandboxes

[NemoClaw](https://github.com/NVIDIA/NemoClaw) (Apache-2.0, alpha) runs OpenClaw (its default agent), Hermes or
LangChain Deep Agents Code inside [NVIDIA OpenShell](../openshell/README.md) sandboxes. It adds guided onboarding,
managed inference and network policies. Since 0.1.0 (December 2026) its CLI `nemoclaw` is a new program that NVIDIA releases
built; up to 0.0.x it was a Node.js program that needs Node 22.19 or newer.

```sh
cx tool setup nemoclaw                       # detect, else install the pinned release (0.1.2)
cx tool setup nemoclaw --version=0.0.145     # the last Node.js program, built from its tag
cx tool run nemoclaw -- --version
cx tool run nemoclaw -- agents list          # the agent runtimes it can onboard
cx tool run nemoclaw -- profiles list        # the serving profiles and whether this host suits them
cx tool run nemoclaw -- onboard              # in a terminal: an inference provider and a sandbox
```

## How it is installed

**0.1.0 and later:** NVIDIA's archive for this system, `nemoclaw-v<version>-<os>_<arch>.tar.gz` of the release (Linux
amd64 and arm64, macOS arm64, Windows amd64), checked against the release's `SHA256SUMS` and kept whole in the cache
entry: `dist/<os>_<arch>/bin/nemoclaw` with what it runs next to it (OpenTofu, the OpenShell CLI, the providers). It
changes nothing in the system and builds nothing. Its commands are `onboard`, `plan`, `apply`, `export`, `destroy`,
`openshell`; a Mac with an Intel CPU has no archive.

**0.0.x:** npm has no NemoClaw: the npm package `nemoclaw` is a placeholder of 222 bytes, not NVIDIA's. Upstream's installer
(`curl -fsSL https://www.nvidia.com/nemoclaw.sh | bash`) clones the repository and builds it, and also changes the
system: nvm, a global `npm link`, the OpenShell package. cMeta builds it the same way into its cache entry and
changes nothing else:

1. `git clone --depth 1 --branch v<version>` with cMeta's git;
2. the installer's own build steps with cMeta's Node.js (`tool/node-js`) and npm's cache inside the entry:
   `node scripts/lib/openshell-sdk-install.mts prepare`, `npm install --ignore-scripts ...`, `... check`, `npm run
   build:cli`, then `npm ci` and `npm run build` of its OpenClaw plugin;
3. a launcher `content/bin/nemoclaw` that runs `bin/nemoclaw.js` with that Node and sets `NEMOCLAW_OPENSHELL_BIN` to
   cMeta's OpenShell CLI (`tool/openshell`).

0.0.x: Linux and macOS. Windows: set it up in WSL2 (`cx tool setup nemoclaw --on=wsl`), or take 0.1.0 or later.

## Onboarding

`nemoclaw onboard` asks for an inference provider (NVIDIA's endpoints with an API key, or a local model) and creates
its own OpenShell gateway and sandbox. It runs in a terminal. A local OpenShell gateway of cMeta is
[`run-openshell-gateway`](../../task/run-openshell-gateway/README.md).
