# Architecture

## Overall system

```mermaid
flowchart LR
    UI["Dashboard and playground"] --> API["FastAPI"]
    CLI["CLI and benchmark tools"] --> Engine["Shared engine"]
    API --> Engine
    API --> Router["Routing controller"]
    API --> Eval["Evaluation jobs"]
    Router --> Engine
    Eval --> Engine
    Eval --> Router
    Engine --> Ollama["Local Ollama"]
    Engine --> Groq["Groq with Free-plan gate"]
    Engine --> SQLite["SQLite"]
    Router --> SQLite
    Eval --> SQLite
```

## Inference lifecycle

```mermaid
flowchart TD
    A["POST request"] --> B["Host and body-size checks"]
    B --> C["Validate schema, model, message and credential safety"]
    C --> D["Check provider eligibility, budget and concurrency"]
    D --> E["Reserve Groq capacity when applicable"]
    E --> F["Provider HTTP dispatch"]
    F --> G["Normalize reply and validate runtime constraints"]
    G --> H["Store redacted trace and measured usage"]
    H --> I["Return typed response or sanitized error"]
```

## Adaptive routing decision

```mermaid
flowchart TD
    A["Request, task features and selected policy"] --> B["Filter declared capabilities and eligibility"]
    B --> C{"Candidate fits provider and execution budgets?"}
    C -- No --> D["Record rejection and exit"]
    C -- Yes --> E["Pick policy-ordered model and dispatch"]
    E --> F{"Runtime-valid?"}
    F -- Yes --> G["Store route outcome"]
    F -- No --> H["Classify typed failure"]
    H --> I{"Recovery allowed and budget remains?"}
    I -- No --> G
    I -- Yes --> J["Repair, switch compatible model or use safe independent fallback"]
    J --> E
```

## Failure detection and recovery

```mermaid
flowchart LR
    R["Provider, parser or tool failure"] --> T["Typed failure taxonomy"]
    T --> P{"Retry or recovery allowed?"}
    P -- "Quota, auth, billing or exhausted budget" --> S["Stop or reject affected provider"]
    P -- "Recoverable output issue" --> A["Same-model repair or compatible switch"]
    P -- "Unavailable provider" --> B["Independent provider if eligible"]
    A --> V["Revalidate result and finalize"]
    B --> V
    S --> V
```

Provider-wide filtering is conservative for ambiguous 429 signals. A provider rejection can still leave a different independent provider eligible under adaptive routing.

## Evaluation pipeline

```mermaid
flowchart LR
    M["Pinned cases, split and seed"] --> J["Plan, then queue one bounded job"]
    J --> X["Run with public prompt, tools, schemas and starting state"]
    X --> V["Runtime checks and deterministic simulator"]
    V --> O["Observed calls, final state, outcomes and costs"]
    O --> S["Offline scorer"]
    R["Expected tools, arguments and final state"] --> S
    S --> E["SQLite evaluation rows and sanitized exports"]
```

Only the offline scorer receives benchmark answers, after execution. Runtime validation handles syntax, schemas, registered tools, argument shape, explicit workflow constraints and budgets. A validly shaped but incorrect tool or argument can pass runtime validation and fail offline scoring.

## Storage and observability

```mermaid
flowchart TD
    D["Provider and gateway events"] --> T["Metadata traces"]
    Q["Admission checks"] --> L["Reservations and provider cooldown"]
    R["Policy decisions"] --> H["Routing history"]
    E["Evaluation results"] --> B["Jobs, cases and resumable checkpoints"]
    P["Experiment imports"] --> X["Research cohorts"]
    T & L & H & B & X --> DB["Owner-only SQLite with WAL"]
    DB --> A["Analytics pages and exports"]
```

The research tables keep replay and live-local results identifiable. The request response is visible to the initiating client. Operational history holds metadata and safe failure labels.

## Docker on Linux

```mermaid
flowchart LR
    Client["Browser"] --> Proxy["nginx 127.0.0.1:18080"]
    Proxy --> Files["Read-only Vite assets"]
    Proxy --> API["Uvicorn 127.0.0.1:18000"]
    API --> Ollama["Host Ollama 127.0.0.1:11434"]
    API --> DB["Owner-only bind-mounted SQLite"]
    API -. "Explicit Free-plan overlay" .-> Groq["Groq"]
```

Host networking is used to reach the existing loopback-only Ollama service. It shares the host network namespace. Both listeners still bind solely to IPv4 loopback and enforce loopback hostnames. Rootless processes, a read-only root filesystem, dropped capabilities, and resource limits are configured for both containers. [Docker host networking](https://docs.docker.com/engine/network/drivers/host/) · [Operations](OPERATIONS.md)
