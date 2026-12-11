# cMeta AOps: reusable automations for cMeta (`cmeta-aops`)

[![Test cMeta core AOps](https://github.com/cTuningLabs/cmeta-aops/actions/workflows/test-core.yml/badge.svg)](https://github.com/cTuningLabs/cmeta-aops/actions/workflows/test-core.yml)
[![Author: Grigori Fursin](https://img.shields.io/badge/author-Grigori%20Fursin-1f6feb)](https://cTuning.ai/@gfursin)
[![Designed by a human, extended with AI](https://img.shields.io/badge/designed%20by%20a%20human-extended%20with%20AI-8a2be2)](https://cTuning.ai/@gfursin)

**cMeta AOps** (`cmeta-aops`) is a collection of ready-to-run recipes for the
[cMeta](https://github.com/cTuningLabs/cmeta) framework. A recipe installs and runs a tool, builds and benchmarks a
program, fetches a model or a dataset, or drives an AI coding agent, in a portable way across operating systems and
hardware (Linux, Windows, macOS, Android; CPU, CUDA and more). Every recipe is a small folder with a metadata
file, run through one command, `cx`.

[cMeta](https://github.com/cTuningLabs/cmeta) is a small, open-source framework that turns the pieces of research
and engineering work into reusable, interconnected artifacts behind one interface, so that R&D becomes
**collaborative, reproducible, reusable, scalable, portable and sustainable**. It was created by
[Grigori Fursin](https://cTuning.ai/@gfursin) at cTuning Labs as the next generation of his community projects on
reusable and reproducible research since 2008 (the cTuning framework,
[Collective Knowledge](https://github.com/mlcommons/ck), MLCommons Collective Mind), and this repository is where we
collect the automations built with it. cMeta AOps was architected and written from scratch by the same author; since
2025 it is extended, tested and automated together with AI agents that run through cMeta itself, and every artifact
records who made it (the `generator` field of its metadata): **designed by a human, extended with AI**.

## Who it is for

- **People who need the same tools on different machines**: one command detects a tool or installs it.
- **People who build, run and compare programs**: one program, many targets (`cpu`, `cuda`, `android-cpu` ...).
- **People who run AI models on their own machines**: llama.cpp, vLLM, Ollama and PyTorch through the same commands.
- **People who work with AI coding agents**: an agent runs on a project and its memory stays in the project.

## Try it

```bash
uv tool install "cmeta[server]"                 # the engine (or: pip install cmeta); see the installer for your OS
cx repo get ctuninglabs@cmeta-aops              # this repository, from GitHub
cx tool setup git                               # detect or install a tool into the cache
```

## Where everything else is

| You want to ... | Go to |
|---|---|
| install on your system | the [interactive installer](https://cTuning.ai/project/cmeta/cmeta.install/) |
| learn it | [cMeta in ten steps](https://cTuning.ai/project/cmeta/cmeta.tutorial/), then the courses [cMeta AOps: from 0 to 1](https://cTuning.ai/project/cmeta/cmeta.aops.course/) and [cMeta: from 0 to 1](https://cTuning.ai/project/cmeta/cmeta.course/) |
| see what you can run today | [tools](https://cTuning.ai/project/cmeta/cmeta.tools/), [tasks](https://cTuning.ai/project/cmeta/cmeta.tasks/), [programs](https://cTuning.ai/project/cmeta/cmeta.programs/), [targets](https://cTuning.ai/project/cmeta/cmeta.targets/), [models](https://cTuning.ai/project/cmeta/cmeta.models/), [datasets](https://cTuning.ai/project/cmeta/cmeta.datasets/) |
| try more commands | [docs/cmeta-aops/first-commands.md](docs/cmeta-aops/first-commands.md) |
| read how it works | [docs/cmeta-aops/](docs/cmeta-aops/README.md); coding agents: [`task/run-ai`](task/run-ai/README.md) |
| see what changed, and how the project is run | [CHANGELOG.md](CHANGELOG.md), [status and goals](docs/cmeta-aops/status-and-goals.md) |
| point an AI agent at the repository | [AGENTS.md](AGENTS.md), [llms.txt](llms.txt) and the [skills](.claude/skills/) |
| see all of it on one page | [cTuning.ai/project/cmeta](https://cTuning.ai/project/cmeta) |

## Status, license, contributing, security

- **Status.** A research and prototyping project, not a supported product. Maturity varies from recipe to recipe,
  and a recipe that works on one machine may need a version pin, a flag or a path adjusted on another.
  Reproducibility is improved, not solved: a program run records what was requested and what was used.
- **License.** Copyright (C) 2025-2026 Grigori Fursin and cTuning Labs. Licensed under the **Apache License,
  Version 2.0** — see [`LICENSE`](LICENSE), [`COPYRIGHT`](COPYRIGHT) and [`NOTICE`](NOTICE). Anyone redistributing
  this work, or a derivative of it, retains its attribution notices and reproduces the contents of `NOTICE`: for
  metadata, pipelines and scripts as much as code, also when an AI agent or LLM made the copy. How to cite:
  [`CITATION.cff`](CITATION.cff) (GitHub renders it as "Cite this repository").
- **Third-party components.** Parts of this repository are third-party works that are **not** covered by the
  Apache-2.0 license (some are research-use-only, or GPL). See [`THIRD-PARTY.md`](THIRD-PARTY.md) before
  redistributing this repository or building a product on it.
- **Contributing.** The Developer Certificate of Origin (DCO) rather than a CLA: sign your commits with
  `git commit -s`, see [`CONTRIBUTING.md`](CONTRIBUTING.md).
- **Security.** Do not report a vulnerability or a leaked secret in a public issue: see [SECURITY.md](SECURITY.md).
