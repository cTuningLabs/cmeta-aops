# Project status and goals

## Project status

**An experimental plugin repository and prototyping playground for reusable cMeta
automations and artifacts — supporting open science, collaborative research,
experimentation and portable AI-agent workflows.**

This repository is where we encode our R&D as **executable, composable workflows**
rather than as prose, scripts and half-remembered command lines. Each artifact is a
small piece of accumulated practice — how to detect and install a toolchain, how to
build and benchmark a program on a given target, how to fetch a model — written once
in a portable form and then reused, composed and driven by humans or AI agents through
the same `cx` / `access()` interface.

The longer-term intent is deliberately ambitious: to grow this into the substrate
for an **AI-driven research assistant** — an "open scientist" in a modest, literal
sense. Not a system that invents science, but a growing body of
machine-readable, self-describing automations that an agent can discover, compose and
extend on its own, so that experiments, builds and benchmarks can be set up, varied
and repeated without re-deriving the same work each time. The artifacts are the
memory; the agent is the operator.

The framework's [history page](https://github.com/cTuningLabs/cmeta/blob/main/docs/history.md)
tells the story from Collective Knowledge to cMeta and lists the publications (see also
[`CITATION.cff`](../../CITATION.cff)).

**What that means in practice — please read before relying on anything here:**

- **Maturity varies a lot.** A few paths have CI coverage across
  `{Linux, Windows, macOS} × Python {3.9, 3.14, 3.15}` — the core, and a handful of
  clang/C++, NumPy and PyTorch task recipes. Note these workflows are
  **manually triggered** (`workflow_dispatch`), not run on every push, so a green
  badge reflects the last deliberate run rather than the current commit. Everything
  outside [`.github/workflows/`](../../.github/workflows/) is unverified by CI, and some
  artifacts are exploratory probes kept because they encode something worth not
  losing.
- **Expect to adapt things.** Recipes reach out to real toolchains, package managers,
  compilers and hardware. A recipe that works on one machine may need a version pin, a
  flag or a path adjusted on another. That is the normal case, not a defect.
- **Interfaces here are less stable than the engine's.** The cMeta framework aims for
  a small, stable core; this repository is deliberately freer to move.
- **Contributions and issue reports are welcome** — see [`CONTRIBUTING.md`](../../CONTRIBUTING.md) —
  but this is a research and prototyping project, not a supported product.

## Goals

- **One interface for everything** — set up a compiler, build PyTorch, run a matmul on
  CPU or CUDA, or fetch a model — all through the same `cx` surface.
- **Portable by construction** — the same artifact adapts to the host OS, package
  manager and compute target, so a recipe written once runs in many places.
- **Reusable and composable** — tools, libraries, builds and downloads are cached and
  shared across runs and across artifacts, so work isn't repeated.
- **Scalable sideways** — more capability means more artifacts, not a bigger engine. A
  new domain is a new category; the core stays the size it is.
- **Sustainable** — work outlives the people who did it. What was run, what it depended
  on and where a number came from are recorded beside the result, so whoever picks it up
  next *resumes* instead of reconstructing.
- **Abstractions you can operate** — every tool, library, program, model, dataset and
  workflow here is one artifact: simple (a folder and a metadata file), reusable (it
  states what it is, not where it fits), live (you run it, rather than read about
  running it) and interconnected by `alias,UID`. Each stays inspectable down to its
  inputs, versions and provenance, so a result can be taken back to first principles —
  and the content is [FAIR](https://www.go-fair.org/fair-principles/) (findable,
  accessible, interoperable, reusable) by construction rather than by extra effort.
- **Automation- and agent-friendly** — artifacts are plain metadata + small hooks that
  humans and AI agents can read, extend and compose (see the [skills](../../.claude/skills/)).
  This is where the effort repays itself fastest: an agent is only as useful as the
  context it can assemble, and here that context is **already recorded and already
  machine-readable**, so it never has to be reconstructed first.

This repository is **content**, not the engine: everything here runs on the
[cMeta framework](https://github.com/cTuningLabs/cmeta) (Apache-2.0), whose README and
[documentation](https://github.com/cTuningLabs/cmeta/blob/main/docs/README.md) explain the
engine itself. Homepage: [cTuning.ai](https://cTuning.ai).
