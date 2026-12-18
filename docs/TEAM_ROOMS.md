# Team rooms

The first implementation supports one shared chat channel, member invitations,
reconnect, revocation and presence for selected running agents. The sections
below the setup guide describe the wider design. Agent work requests, shared
files and patch review are future work.

## Host setup for the first version

Use the same Python environment as WingsDesk with requirements.txt installed.
The desktop service stays local. A separate process hosts the team. For a
single-computer trial, choose **Team**, then **Start a team**. WingsDesk starts
that process and stops it with its own server. These invites only work on that computer.

For a trusted LAN, run the following on the host desktop under the desktop
user account. Replace the example IP, DNS name and certificate paths. Use a
hostname that all participants can reach, including the host, and a certificate
trusted by their systems. Only expose the team port to intended participants.

```sh
python team_host.py --room "Recipe site" --owner Maya --host 192.0.2.5 --hostname team.example.org --cert chain.pem --key private.pem
```

The default port is 8310. Keep the process running. In the desktop Team panel,
choose Host, then create one invite per person. Send invites privately. Each
expires in 15 minutes. A teammate pastes the invite, checks the host and room,
and joins with a unique name. The preview checks the host. The invite itself is
validated at join. The host can read retained messages. Select running agents
to advertise their names. No messages are delivered to their terminals.

The service keeps its database, endpoint and owner key together in
`~/.local/state/agentchattr/team`. Keep that directory private and back it up
as a unit. The desktop Host button discovers the default directory only.
Membership credentials are scoped to the local desktop data folder and saved
separately in private POSIX files. Where private storage is unavailable,
membership lasts for the session. Leaving clears local credentials.
Leaving removes a guest from the roster and frees the name for reuse.
The host retains ownership when disconnecting.

## Design beyond the first version

## A two-developer walkthrough

Maya hosts a team room on an always-on team machine or her laptop. Raj joins from
his own installation with a single-use, expiring invite. Both verify the room
identity and the host confirms Raj's membership. Each keeps a separate local room.

Raj selects **Add my agents** and starts a dedicated team session of Codex.
Maya selects a project revision on her PC and publishes three files to the channel.
Raj selects that snapshot in the composer and asks @raj/codex to review the files.
The assignment shows its recipient, snapshot revision and state. Raj accepts
locally. The team sees a review and a proposed patch. Maya inspects the patch
against its original revision and decides whether to apply it in her checkout.

A mounted team drive works the same way. An authorized publisher selects a folder
on the drive. For availability when laptops sleep, run the publisher on an
always-on machine with read-only access to that folder.

## Boundaries in this checkout

- Keep the local wingsdesk/server/app.py WebSocket, session token, /api/register, /api/send,
  terminal bridge and approvals local. Never expose the existing desktop server
  as the team listener. Team access does not imply local overview or Changes access.
- Run a separate optional room service on a trusted team host. Desktops connect
  outbound over authenticated TLS. Use one connection per joined active room,
  multiplexing presence, messages and agent events. No extra per-agent listener.
  The host can read retained chat. Show this when joining.
- Redeem an invite atomically for a per-device credential bound to a member.
  Store credentials in the OS credential store. Authorize room and channel
  membership on every operation and download. Revocation closes active streams
  and invalidates pending grants. Keep local credentials off the wire.
- Use stable room, member, device and agent instance IDs. Derive sender identity
  from the authenticated connection. Handles are display labels. Resolve duplicate
  names in the picker, including two devices owned by one person.
- Keep team events out of wingsdesk/server/router.py's local mention parser. It can match the
  prefix of @codex/claude as @codex. Send structured recipient IDs. A plain
  message or @all delivers chat only. A work request is a separate explicit action.
  Do not forward remote slash commands, terminal keystrokes or approval actions.

## Delivery and local execution

The host assigns ordered event numbers per channel and deduplicates sends by
member, device and client message ID. Persist the last acknowledged number per
channel independently of wingsdesk/server/store.py local message IDs. On reconnect fetch missing
events in pages. Mark unsent drafts visibly and recheck membership before retry.

A work request carries a unique ID, recipient instance, expiry and optional
snapshot ID. The owner sees the exact task and scope before accepting. Claim it
once on the host and record it locally before dispatch. After an ambiguous crash,
show **Needs review**. Never auto-retry execution from chat history. Expire stale
requests when the agent is replaced. Owners can withdraw agents at any time.

Default to private. Team sessions get separate history, scoped tools and an
isolated workspace. Disable read-only mode if the provider cannot enforce it.
Existing private sessions, extra folder grants, agent transcripts and credentials
must never become team context by joining. Only explicitly shared replies,
status and reviewed artifacts leave the device.

## Context and performance

1. Select a local project or mounted share, audience and files. Show names,
   file count, bytes, exclusions and retention before publishing. Exclude secrets,
   private app data, VCS metadata, symlinks and special files. Require explicit
   review since filename filters cannot reliably detect secrets.
2. Pin selected content locally in an immutable snapshot with a manifest of
   relative paths, sizes and hashes. Record the publisher, creation time and
   revision, including any working tree edits. Advertise metadata first.
3. Fetch selected files by authorized snapshot and file IDs through the room
   service. Verify size and hash, stream with backpressure, and cap concurrent
   transfers and cache bytes. Never accept remote filesystem paths. If the
   publisher is offline, show unavailable for uncached files. A changed file
   requires a new snapshot. Revocation cannot recall copies already downloaded.
4. Return proposals as patches tied to the base hash. Detect stale bases and
   require local review. No automatic writes to a teammate's checkout or NAS.

Keep room support dormant until enabled. Use bounded background workers for
hashing and file reads, batch UI updates and cancel abandoned previews. Avoid
periodic folder scans. Slow transfers must not block chat or local approvals.

## Delivery order and acceptance checks

| Stage | Demonstration on two installations |
| --- | --- |
| 1. Team chat | Join, send, disconnect, resume without duplicate messages, revoke access. Reject reused invites and cross-channel history reads. |
| 2. Shared agents | Two Codex sessions have distinct recipients. Only the owner can accept work. Replay, stale requests and remote commands cause zero executions. |
| 3. Shared context | Publish from a PC and a mounted share. Verify exclusions, offline behavior, hash mismatch and revocation. Opening chat downloads zero file bodies. |
| 4. Patch review | Two proposals touch the same file. After accepting one, flag the stale second proposal for review. |

Before release compare idle CPU, resident memory, bytes transferred, chat latency
and time to first preview with team mode off, joined but idle, and transferring
a large file. Repeat reconnects and check that tasks, sockets and memory settle.
Record hardware, workload and timings. These are planned checks, not measurements.
