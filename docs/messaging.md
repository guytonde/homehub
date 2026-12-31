# Messaging

How chat works: conversations, encryption, receipts, typing and attachments. Built in milestone 2.

## Conversations are MLS groups

Every conversation is its own MLS group: the family-wide chat, smaller group chats and 1:1 messages. Only members' devices hold a group's keys, so a DM between two people is private from the rest of the family, not just hidden by the server.

The family-wide group also carries location pings, so location is shared with exactly the family.

Groups use the X-Wing ciphersuite: key exchange is X25519 combined with ML-KEM-768, so recorded traffic stays secret even against a future quantum computer. See the post-quantum section in [architecture.md](architecture.md).

- **New device.** It uploads key packages. Any member of each of the user's groups commits an Add for it, and the device joins from the Welcome.
- **Member or device removed.** A Remove commit in every group they're in moves each group to an epoch they can't decrypt.
- **Ordering.** Messaging stores commits keyed by `(group_id, epoch)`. A second commit for the same epoch is rejected, so members never disagree about the group's state.

## Header and body

Each message has a small plaintext header that the server needs, and an MLS-encrypted body that it can't read.

**Header:** conversation id, epoch, client message id (for safe retries), attachment ids, `silent` (reactions, edits and deletes don't bump the conversation or the unread count), and the `seq` being deleted, if any.

**Body:**

```jsonc
{
  "kind": "text",          // text | media | reaction | edit | delete
  "text": "see you at 6",
  "reply_to": 1041,        // seq of the quoted message
  "target": null,          // seq a reaction, edit or delete applies to
  "attachments": [{ "id": "…", "key": "…", "mime": "image/jpeg", "name": "beach.jpg",
                    "w": 4032, "h": 3024, "thumb": "…" }]
}
```

## Sending and syncing

1. The browser encrypts the body and sends it over its WebSocket.
2. Messaging bumps `threads.message_seq` and inserts the ciphertext in one transaction. The new `seq` is the message's place in the conversation.
3. It publishes on NATS. Each messaging instance pushes the message to members it has sockets for.
4. The sender gets the `seq` back.
5. A device that was offline reconnects with its last `seq` per conversation and pages forward from there.

## Receipts

Each person has two cursors per conversation, `last_delivered_seq` and `last_read_seq`. Reading up to message 1042 is one row update, not a row per message. Updates use `GREATEST`, so two devices can't move a cursor backwards.

- A device reports delivered once it has stored and decrypted messages, and read for the newest message on screen while the tab is focused. Both are debounced.
- Ticks: sent when the server has the message, delivered when everyone else's delivered cursor has passed it, read when their read cursor has. Group chats show "read by 2 of 4".
- With receipts turned off, your cursor still drives your unread counts, but others don't see it and you don't see theirs.

The same cursors give unread counts: `message_seq` minus `last_read_seq`.

## Typing

The browser sends `typing on` on the first keystroke, repeats it every 3 seconds while typing, and sends `typing off` on send, clear or leaving. Receivers drop the indicator after 5 seconds without a repeat. Messaging checks membership, rate-limits and forwards it to whoever is online. Nothing is stored.

Typing events aren't encrypted. The server already sees who sent an event, where and when, because it routes it. The only content is on or off.

## Attachments

Files are encrypted in the browser before upload, so storage only ever holds ciphertext.

1. The browser makes a small blurred thumbnail and reads the dimensions or duration. The server can't, since it never sees the file.
2. It picks a random key for the file and encrypts it in 64 KB chunks with AES-256-GCM. Chunk numbers and a last-chunk flag are authenticated, so chunks can't be reordered or the file cut short. The size is padded to a bucket.
3. It asks messaging for an upload. Messaging checks membership and quota and returns an id and an upload URL.
4. The message body carries the id, key and thumbnail. The header lists the id, so the server knows the file is in use. Files never attached to a message are deleted after a day.
5. Recipients see the thumbnail right away and download on tap, or automatically under 10 MB.

**Storage.** Behind a small interface (put, get, delete) with two backends:

- **Local volume.** Messaging streams uploads to disk and serves downloads itself. This is the default and needs nothing extra.
- **S3-compatible bucket.** Garage in the homelab, or a GCS bucket on GKE. The upload URL becomes a short-lived signed URL straight to the bucket. Needed once messaging runs more than one replica.

The browser just uses whatever upload URL it's given, so switching backends doesn't touch the client.

**Serving rules.** Downloads require membership in the conversation. They're always served as `application/octet-stream` with `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff` and a sandboxing CSP. Otherwise a member could upload an unencrypted HTML file, have it run on our origin, and read other people's MLS keys out of IndexedDB.

Voice notes are recorded with the browser's built-in recorder and go through the same pipeline. Files are capped at 100 MB to start. "Save to Photos" decrypts a picture and uploads it to Immich, a deliberate step out of end-to-end encryption.

## What the server can see

| Can't see | Can see |
|---|---|
| Message text, replies, reactions, edits | Who sent a message to which conversation, and when |
| File contents, names and thumbnails | Message and file sizes (padded) |
| | Delivered and read cursors, unless receipts are off |
| | Who is typing |
| | Group chat titles (could move into encrypted group data later) |

Signal hides the right column too, using sealed sender and encrypted receipts. That needs anonymous delivery, which a web app with logged-in routing can't easily do.

## Tables

| Table | Key columns | Notes |
|---|---|---|
| `threads` | id, family_id, kind, title, last_message_at, message_seq | one per conversation and MLS group; kind is family, group or direct |
| `thread_members` | thread_id, user_id, joined_at | who gets messages; primary key (thread_id, user_id), index on user_id |
| `messages` | thread_id, seq, sender_device_id, epoch, ciphertext, client_msg_id, silent, sent_at | primary key (thread_id, seq); unique (sender_device_id, client_msg_id) |
| `thread_reads` | user_id, thread_id, last_delivered_seq, last_read_seq | receipts and unread counts |
| `attachments` | id, thread_id, uploader_device_id, size, created_at, attached_at | the file itself is in storage |
| `mls_commits` | group_id, epoch, commit, sender_device_id | primary key (group_id, epoch) |
| `mls_welcomes` | id, device_id, group_id, epoch, welcome, delivered_at | |
| `key_packages` | id, device_id, key_package, consumed_at | each used once |

Each pair of people gets a single DM per family, enforced by a partial unique index over direct threads.
