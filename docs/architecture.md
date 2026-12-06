# System Architecture

This showcase demonstrates a personal mobile-first **Home Dashboard** built and operated by a coordinated **Grok Bot fleet** alongside coding agents and a curated shared memory repository.

## High-Level Flow

```mermaid
flowchart LR
    Owner["Owner"] --> Jarvis["Jarvis (Chief of Staff)"]

    subgraph Fleet["Specialist Grok Bots"]
        Engineer["Engineer Bot\n(Plans & Verifies)"]
        Cast["Cast Bot\n(Audio Briefs)"]
        BabyBot["Baby Bot\n(Baby Care Ops)"]
        Scout["Scout Bot\n(Research & Digests)"]
    end

    Jarvis --> Engineer
    Jarvis --> Cast
    Jarvis --> BabyBot
    Jarvis --> Scout

    subgraph Agents["Execution & Build Layer"]
        T3["T3 Code / Cloud Agents\n(Gemini & Coding Harness)"]
    end

    Engineer --> T3
    T3 --> Dashboard["Home Dashboard\n(Baby · Podcasts)"]
    Cast --> Dashboard
    BabyBot --> Dashboard
    Scout --> Dashboard

    subgraph Memory["shared-brain (Shared Memory Repo)"]
        Staging["1. Staging Proposals\n(Rules, Facts, Flags)"]
        Collector["2. Collector\n(Validate & Normalize)"]
        Approval["3. Owner Approval\n(Review Gate)"]
        Guard["4. Guard Checks\n(Schema, Secret & Policy Lint)"]
        Main["5. Merged Canonical Memory\n(Shared Fleet Rules)"]
        Staging --> Collector --> Approval --> Guard --> Main
    end

    Fleet <--> Memory
    T3 <--> Main
```

## Components

### 1. Command & Delegation Layer
- **Owner** sets priorities, reviews deliverables, and approves memory updates.
- **Jarvis (Chief of Staff)** triages incoming requests, routes tasks to the right specialist bot, and tracks completion across workstreams.
- **Specialist Grok Bots**:
  - **Engineer** designs implementation plans, coordinates **T3 Code / cloud agents** (powered by Gemini and coding tools), and runs verification suites before handoff.
  - **Cast** and **Scout** produce scheduled audio briefings and research digests delivered straight to the Podcasts tab.
  - **Baby Bot** monitors baby-care telemetry and wake-window sweet spots, surfacing timely mobile alerts.

### 2. Shared Memory Repository (`shared-brain`)
All fleet-wide conventions, playbooks, and domain facts live in a versioned Git repository (`shared-brain`) updated through a gated promotion pipeline:
1. **Staging**: Bots and agents propose new rules, corrections, or flagged observations into a staging queue rather than mutating canonical files directly.
2. **Collector**: Automated collection normalizes staged items and checks for conflicts or duplicates.
3. **Approval**: The owner reviews and approves promoted changes.
4. **Guard Checks**: Automated checks validate markdown/YAML structure, verify no secrets or disallowed data are introduced, and confirm cross-references before merge.
5. **Merge**: Approved rules land on the canonical branch so every bot and coding agent reads the same source of truth.

### 3. Home Dashboard Demo (`server.py`)
In this sanitized demo repository:
- **Zero external dependencies**: Runs locally on Python's standard library HTTP server (`127.0.0.1` by default).
- **Seeded relative-to-now sample data** (`sample_data.py`): Generates 14 days of synthetic baby activity for fictional baby **Luna**, plus synthetic WAV audio clips and PNG cover artwork relative to the current wall-clock time.
- **One-episode share links (`/s/<token>`)**: Generates scoped, revocable playback pages with byte-range (`HTTP 206`) audio streaming.
- **Web Push (`push_service.py`)**: Reads VAPID keys from environment variables (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`) or generates a throwaway in-memory keypair at startup, degrading gracefully when running locally without HTTPS push subscriptions.
