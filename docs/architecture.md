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

  I --> PG[(Postgres)]
  M --> PG
  M --> FS[(Encrypted files)]
  L --> MO[(MongoDB)]
  L -- events --> N{{NATS}}
  N --> M

  IM -. OIDC .-> I
  NC -. OIDC .-> I
  IM --> IPG[(Immich Postgres)]
  NC --> PG
```

Envoy is the only thing exposed to the internet. The databases have no route in from outside.

## Services

| Service   | Owns                                                                 | Data                      |
|-----------|----------------------------------------------------------------------|---------------------------|
| Identity  | Passkey login, sessions, JWT signing, families, invites, devices, OIDC provider for Immich and Nextcloud | Postgres |
| Messaging | Conversations, encrypted messages and attachments, receipts, typing, MLS delivery (key packages, commits, welcomes), every browser WebSocket | Postgres; files on a volume or bucket |
| Location  | Encrypted location pings, last-known-location cache (in-memory KV store) | MongoDB; publishes to NATS |
| Immich    | Photos and albums (upstream)                                          | Its own Postgres (needs vector extensions) |
| Nextcloud | Files (upstream)                                                      | Its own DB on the Postgres server |
| Web       | The UI, the MLS client, geofence checks                               | IndexedDB in the browser  |

## How requests move

1. **Custom services.** Browser → Envoy → service. Envoy checks a short-lived JWT from identity on every request and passes the user on in headers. Tokens are HS512, so only identity and Envoy hold the key; other services never see it.
2. **Immich and Nextcloud.** Envoy first asks identity (`ext_authz`) whether the request has a family session. No session means no login page, so strangers never reach those apps. Both apps use identity as their OIDC provider with password login turned off.
3. **Live updates.** Each tab holds one WebSocket to messaging. Location pings go to the location service, which stores them and publishes an event on NATS. Messaging picks it up and pushes it down the right sockets.

## Where data lives

Postgres holds anything relational, tied to permissions, or that needs strict ordering: users, passkeys, sessions, OIDC clients and codes, families, memberships, invites, devices, MLS key packages, commits and welcomes, conversations, messages and read markers. A message and its conversation's counter are written in one transaction. Passkey challenges live there briefly too, one row per login attempt, deleted when used.

MongoDB holds location pings: a time series collection with `{family_id, user_id}` as metadata and a 7-day TTL.

Encrypted attachments live on a local volume for now, or an S3-compatible bucket once messaging runs more than one replica. They're encrypted in the browser, so storage only holds ciphertext.

All ids are UUIDv7, so new rows go at the end of each index instead of scattering across it.

Unread counts come from two counters: `threads.message_seq - thread_reads.last_read_seq`. Nothing counts messages at read time.

## What the server can see

The server can read photos and files. It can't read message contents or coordinates.

- Each conversation is its own MLS group (RFC 9420): the family chat, group chats and DMs. Only members' devices hold its keys. Groups run in the browser using OpenMLS compiled to WebAssembly, and each browser is its own MLS client.
- Messaging is the MLS delivery service. It stores commits in order, and the `(group_id, epoch)` primary key rejects a second commit for the same epoch.
- Removing a member or device moves each of their groups to a new epoch they can't decrypt.
- Location pings are MLS messages in the family-wide group. The server stores ciphertext, a user id and a timestamp. Geofences ("Mom got home") are checked in the sender's browser, which already has the coordinates.

See [messaging.md](messaging.md) for receipts, typing, attachments and exactly what the server can see.

**Known limits**

- Web E2EE is only as trustworthy as the JavaScript the server sends. A compromised server could ship a client that leaks keys.
- MLS state lives in IndexedDB. Clearing browser data means that device has to be added to its groups again, and it loses older history.
- The Immich and Nextcloud phone apps can't pass Envoy's session check, so family members use them in the browser or over a VPN.
- Location updates only while the app is open in a tab. Browsers don't report location in the background.
- The server can't run spatial queries on locations. That's the cost of encrypting them.

## Post-quantum

The quantum threat that matters today is "harvest now, decrypt later": record traffic or copy the database now, decrypt it once a large quantum computer exists. So everything that keeps data secret is post-quantum from the start. Signatures are different. Forging one takes a quantum computer at that moment, so they can't be broken after the fact. They move to post-quantum as browsers and authenticators catch up.

| What | How | Post-quantum? |
|---|---|---|
| Browser to Envoy | TLS 1.3 with the X25519MLKEM768 hybrid key exchange | Yes. Browsers without it fall back to X25519 |
| Messages and location | MLS with the X-Wing ciphersuite (X25519 + ML-KEM-768) | Yes for secrecy. Member signatures are still Ed25519 |
| Attachments | AES-256-GCM, key sent inside MLS | Yes |
| Access tokens | HS512 JWTs | Yes |
| Refresh and invite tokens | 256-bit random, stored as SHA-256 | Yes |
| Passkeys | ML-DSA offered first, ES256 or EdDSA as fallback | Only where the authenticator supports it: 1Password and KeePassDX today, not yet Apple, Google or Windows |
| Immich and Nextcloud login | HMAC-signed ID tokens if the apps accept them | Decided in milestone 4 |
| TLS certificates | ECDSA, from Let's Encrypt | No. Browsers don't accept post-quantum certificates yet |
| Backups | restic (AES-256, key from a passphrase) | Yes |

Traffic between containers never leaves the machine, or the cluster network later.

Caveats: X-Wing doesn't have an official MLS code point yet, and libcrux, the library behind it, is pre-1.0 and not fully audited. Whether OpenMLS's X-Wing build works in WebAssembly is the first thing to check in milestone 2. If it doesn't, ts-mls also implements X-Wing. Signal took the same route: post-quantum secrecy first, classical signatures for now.

## Decisions

- **Postgres for relational data.** It gives migrations that roll back cleanly on failure, native UUIDs (and `uuidv7()` from version 18), `RETURNING` for single-use rows like challenges and invites, and partial indexes. Nextcloud can share the server.
- **Messages in Postgres, location in MongoDB.** A message and its conversation's `message_seq` have to change together, which needs one transaction. Location pings are a good fit for a MongoDB time series collection: grouped by person, compact, and expired for free.
- **One MLS group per conversation.** One group per family would give every member the keys to every chat, so a DM would only be private if the server played along. More groups means more commits when devices come and go, using the same mechanism.
- **C++ for location.** It's the hottest write path, and it reuses my existing C++ KV store for the last-known-location cache. On restart the cache is rebuilt from the newest ping per user.
- **NATS.** It's one small binary and easily handles a few families' worth of traffic. Kafka would be overkill.
- **Passkeys only.** No passwords means nothing to phish or reuse. A passkey that syncs to a new device still can't read messages until existing members add it to their MLS groups.
- **Upstream apps for photos and files.** Immich and Nextcloud already solve these problems well. The custom work goes into identity, E2EE and data modeling.

## Repo layout

```
docs/                 design notes (this file, messaging.md)
db/                   Alembic migrations for the shared Postgres database
services/identity/    FastAPI: auth, families, OIDC
services/messaging/   FastAPI: conversations, MLS delivery, attachments, WebSockets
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
