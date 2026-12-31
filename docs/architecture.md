# Architecture

Family Hub is a self-hosted app where a family shares photos, files, chat and location. Three services are custom. Immich (photos) and Nextcloud (files) are upstream projects that log in through our identity service.

## Overview

```mermaid
flowchart LR
  B["Browser<br/>React + OpenMLS (wasm)"] --> E[Envoy]

  E --> I["Identity<br/>Python / FastAPI"]
  E --> M["Messaging<br/>Python / FastAPI"]
  E --> L["Location<br/>C++ / gRPC"]
  E --> IM[Immich]
  E --> NC[Nextcloud]

  I --> MY[(MySQL)]
  M --> MY
  M --> MO[(MongoDB)]
  L --> MO
  L -- events --> N{{NATS}}
  N --> M

  IM -. OIDC .-> I
  NC -. OIDC .-> I
  IM --> PG[(Postgres)]
  NC --> MY
```

Envoy is the only thing exposed to the internet. The databases have no route in from outside.

## Services

| Service   | Owns                                                                 | Data                      |
|-----------|----------------------------------------------------------------------|---------------------------|
| Identity  | Passkey login, sessions, JWT signing, families, invites, devices, OIDC provider for Immich and Nextcloud | MySQL |
| Messaging | Threads, encrypted messages, MLS delivery (key packages, commits, welcomes), every browser WebSocket | MySQL, MongoDB |
| Location  | Encrypted location pings, last-known-location cache (in-memory KV store) | MongoDB; publishes to NATS |
| Immich    | Photos and albums (upstream)                                          | Its own Postgres          |
| Nextcloud | Files (upstream)                                                      | Its own DB on the MySQL server |
| Web       | The UI, the MLS client, geofence checks                               | IndexedDB in the browser  |

## How requests move

1. **Custom services.** Browser → Envoy → service. Envoy checks a short-lived JWT, signed by identity, on every request.
2. **Immich and Nextcloud.** Envoy first asks identity (`ext_authz`) whether the request has a family session. No session means no login page, so strangers never reach those apps. Both apps use identity as their OIDC provider with password login turned off.
3. **Live updates.** Each tab holds one WebSocket to messaging. Location pings go to the location service, which stores them and publishes an event on NATS. Messaging picks it up and pushes it down the right sockets.

## Where data lives

MySQL holds anything relational, tied to permissions, or that needs strict ordering: users, passkeys, sessions, OIDC clients and codes, families, memberships, invites, devices, MLS key packages, commits and welcomes, threads and read markers.

MongoDB holds the two append-heavy streams:

- `messages`, unique index on `(thread_id, seq)`
- `location_pings`, a time series collection with `{family_id, user_id}` as metadata and a 7-day TTL

All ids are UUIDv7, so new rows go at the end of each index instead of scattering across it.

Unread counts come from two counters: `threads.message_seq - thread_reads.last_read_seq`. Nothing counts messages at read time.

## What the server can see

The server can read photos and files. It can't read message contents or coordinates.

- Each family is one MLS group (RFC 9420). The group runs in the browser using OpenMLS compiled to WebAssembly. Each browser is its own MLS client.
- Messaging is the MLS delivery service. It stores commits in order, and the `(family_id, epoch)` primary key rejects a second commit for the same epoch.
- Removing a member or device moves the group to a new epoch they can't decrypt.
- Location pings are MLS messages too. The server stores ciphertext, a user id and a timestamp. Geofences ("Mom got home") are checked in the sender's browser, which already has the coordinates.

**Known limits**

- Web E2EE is only as trustworthy as the JavaScript the server sends. A compromised server could ship a client that leaks keys.
- MLS state lives in IndexedDB. Clearing browser data means that device has to be added to the group again, and it loses older history.
- The Immich and Nextcloud phone apps can't pass Envoy's session check, so family members use them in the browser or over a VPN.
- Location updates only while the app is open in a tab. Browsers don't report location in the background.
- The server can't run spatial queries on locations. That's the cost of encrypting them.

## Decisions

- **Two databases.** MySQL handles the relational, ordered data. MongoDB handles the high-volume streams. That split is also what the query-optimization benchmarks are built around.
- **C++ for location.** It's the hottest write path, and it reuses my existing C++ KV store for the last-known-location cache. On restart the cache is rebuilt from the newest ping per user.
- **NATS.** It's one small binary and easily handles a few families' worth of traffic. Kafka would be overkill.
- **Passkeys only.** No passwords means nothing to phish or reuse. A passkey that syncs to a new device still can't read messages until an existing device adds it to the MLS group.
- **Upstream apps for photos and files.** Immich and Nextcloud already solve these problems well. The custom work goes into identity, E2EE and data modeling.

## Repo layout

```
docs/                 design notes (this file)
db/                   Alembic migrations for the shared MySQL database
services/identity/    FastAPI: auth, families, OIDC
services/messaging/   FastAPI: threads, MLS delivery, WebSockets
services/location/    C++ gRPC: pings, last-known cache
web/                  React + TypeScript client
deploy/envoy/         edge proxy config
compose.yaml          local dev stack
```

Helm charts (`deploy/helm/`), Terraform (`infra/`) and the benchmark suite (`bench/`) get added in later milestones.

## Milestones

1. Identity and skeleton: a user can create a family and invite someone.
2. Encrypted messaging: two browsers can chat while the database holds only ciphertext.
3. Location: C++ ingest, time series storage, map view, browser-side geofences.
4. Immich and Nextcloud behind one passkey login.
5. Benchmarks: seed data, Locust, three query fixes with before/after numbers.
6. Cluster and cloud: Helm on k3s, Terraform on GKE, CI, dashboards.
