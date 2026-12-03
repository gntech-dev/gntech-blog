---
title: Build an Off-Site Proxmox Backup and Recovery Workflow
description: Set up a destination-owned PBS pull job, scope its credentials and namespaces, verify copied snapshots,
  and preview retention before scheduling.
date: 2026-11-13 00:00:00-04:00
draft: false
ShowToc: true
tags:
- proxmox
- backup
- disaster-recovery
- homelab
keywords:
- PBS sync group filters
- off-site backup retention
- PBS prune dry run
summary: Set up a destination-owned PBS pull job, scope its credentials and namespaces, verify copied snapshots,
  and preview retention before scheduling.
cover:
  image: /images/posts/pbs-offsite-retention/featured.webp
  alt: Two backup appliances on shelves lit by warm amber and cool blue light.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

An off-site backup should survive more than a failed disk. It needs a reachable recovery server, the intended snapshots, independent retention and a restore procedure that still works when the primary site is unavailable. This guide configures a pull sync between two existing PBS servers and verifies the result from the recovery side.

Use supported PBS 4.2 installations at separate sites, each with an existing datastore and sufficient free space. The destination must reach the source's HTTPS service on TCP 8007 through a restricted, authenticated network path. You need PBS administrator access for initial configuration, a Linux client with `proxmox-backup-client`, and a small disposable backup group. No production pruning is performed in this walkthrough.

**Preparation:** settings and command syntax were reviewed against official PBS documentation. The two-server sync and restores still need an integration run; successful outcomes below are criteria to record, not claimed GNTECH deployment results.

## Decide which server owns the transfer

The destination initiates the pull. Source-side credentials stored at the destination grant read access to the selected source namespace. They do not need permission to prune or change source backups. Separately, the local sync owner must be allowed to write the destination and use the configured remote.

| Example | Meaning |
|---|---|
| `pbs-source.example:primary` | Source PBS and datastore |
| `production` | Source namespace |
| `pbs-recovery.example:offsite` | Destination PBS and datastore |
| `from-primary` | Destination namespace |
| `vm/101` | One deliberately selected guest group |

Substitute your names throughout. Namespace depth zero makes the initial scope explicit; recursive namespace copying should be an intentional later choice. Keep management and recovery login access independent of the primary identity service.

## Create scoped identities and a remote

On the source, create a local `pbs` user such as `offsite-read@pbs` and a privilege-separated API token. Grant **both** parent and token `DatastoreReader` on `/datastore/primary/production`. This reads the intended content even if another backup account owns the group. Protect the token secret; it can read the permitted backup contents.

On the destination, create `offsite-sync@pbs`. Grant `DatastoreBackup` on `/datastore/offsite/from-primary` and `RemoteSyncOperator` on `/remote/primary-site/primary` after adding the remote. Select this same identity as the sync owner. The configuring administrator may need additional configuration privileges; these runtime grants are not a recipe for allowing an unprivileged user to create arbitrary jobs or change owners. Review effective permissions in PBS rather than compensating with a root-scoped Admin grant.

In the destination's **Configuration → Remotes**, add `primary-site` with the source address, token identity and token secret. Supply the source TLS fingerprint obtained through an already trusted console, or use valid CA trust as supported by your deployment. Do not approve an unknown fingerprint from an untrusted path.

Before making a schedule, confirm the source group contains a completed disposable snapshot. In the source datastore's Content view, record its group, exact UTC timestamp and encryption status. Avoid using a live business guest for your first filter/retention tests.

## Configure and run one manual pull

Create a sync job on the **destination**, using its Datastore → Sync Jobs view:

| Field | Initial setting |
|---|---|
| Direction | Pull |
| Remote and remote datastore | `primary-site`, `primary` |
| Remote namespace | `production` |
| Local datastore and namespace | `offsite`, `from-primary` |
| Maximum namespace depth | `0` |
| Group filter | Exact include `vm/101` |
| Owner | `offsite-sync@pbs` |
| Schedule | Manual for first verification |
| Remove Vanished | Disabled |
| Transfer Last | Unset for the first complete transfer |
| Verified Only / Encrypted Only | Disabled for the initial disposable fixture; choose deliberately afterward |

Run the job manually and read its complete task log. Check that the selected namespace and group appear and that a snapshot was actually copied. `TASK OK` with zero selected groups is not evidence that your guest has an off-site recovery point.

The remote can expose only what its configured user/token can read. A source token with backup-owner-limited rights may hide groups owned by another account. Check that boundary before blaming the filter.

## Verify inventory from the recovery side

Create separate read-only identities for inspection. From the Linux client, use trusted TLS and enter passwords at the prompts:

```bash
source_repo='inspect@pbs@pbs-source.example:primary'
target_repo='inspect@pbs@pbs-recovery.example:offsite'
proxmox-backup-client snapshot list 'vm/101' \
  --repository "$source_repo" --ns production
proxmox-backup-client snapshot list 'vm/101' \
  --repository "$target_repo" --ns from-primary
```

Compare the **exact intended timestamps**, not just total snapshot counts. A destination can legitimately retain older snapshots that the source has already pruned. Conversely, a low Transfer Last setting can omit earlier history during the first sync even when the group selection is correct.

For a small scope test, create two disposable host groups with the client, include only one, run the job, and show that the excluded group does not arrive. Then add its exact include and verify it does. Do not alter production filters just to create a failure for this test.

Once the guest snapshot is visible at the destination, use PVE's PBS storage integration to restore a disposable guest to a new VM ID, leave automatic start/live restore off, and isolate its network before boot. For a small `host/...` archive instead, use `snapshot files`, then `restore` with the exact archive name and matching encryption key. Verify known content. A completed sync or verification task does not prove that your recovery operator can decrypt or boot the backup.

## Preview destination retention

Retention at the destination should reflect its recovery objective, not blindly duplicate source cleanup. Using an account permitted to prune that test group, inspect a non-destructive preview:

```bash
prune_repo='retention-operator@pbs@pbs-recovery.example:offsite'
proxmox-backup-client prune 'vm/101' \
  --repository "$prune_repo" --ns from-primary \
  --keep-last 3 --keep-daily 7 --keep-weekly 4 --dry-run
```

These are illustrative recovery tiers, not a universal storage plan. Inspect which actual snapshot paths would be retained and removed before creating a prune job. Check every existing prune job whose namespace scope could include this group.

PBS retention applies per group. A group with only an old key generation can retain its last snapshot indefinitely under a keep-last rule; two generations in the same group can have a different outcome. Preserve keys for every retained encrypted snapshot. Source protection flags are not copied by sync, so set and verify required protection independently at the destination.

Keep **Remove Vanished disabled** when the destination is intended to retain recovery history independently of source deletion. Enabling it changes that deletion relationship and requires extra prune permissions. Pruning removes snapshot references; garbage collection later reclaims unreferenced chunks. Neither should be used as an improvised emergency fix for misunderstood retention.

## Schedule the verified workflow

After a successful manual sync and isolated restore:

1. Schedule source backups to finish before the intended pull window. For example, a 01:00 backup does not guarantee completion by 01:30; use observed durations and alerts for missed freshness.
2. Set a pull schedule with enough headroom for transfer time and source availability. Record the source/destination timezone assumptions.
3. Schedule destination verification and reviewed retention/garbage collection so heavy jobs do not all compete at once.
4. Monitor the actual age of each expected off-site group, failed sync tasks and the date of a successful restore. A last-job-success flag alone is insufficient.
5. Repeat a recovery using destination credentials and independent key access, without the primary site in the path.

| Symptom | Investigate |
|---|---|
| Successful job copies nothing | Remote ACL, exact group filter, namespace mapping, verification/encryption filters |
| Newest snapshot absent | Source backup completion, sync schedule/task, Transfer Last and destination capacity |
| Destination history disappears | Remove Vanished and all applicable prune jobs |
| Snapshot lists correctly but restore fails | Reader privileges, encryption key generation, certificate trust and archive integrity |

Before changing the job, save its configuration and current inventory. If a change fails, disable its schedule, restore the known-good settings and run a controlled manual sync. Do not delete the datastore or prune snapshots to “reset” synchronization. Retire disposable test groups through their own reviewed retention process after the evidence is recorded.

## Make recovery independent of primary identity

Before calling the off-site copy usable, prepare a **destination-local** `pbs`-realm recovery identity with `DatastoreReader` on the selected destination namespace. Keep it separate from the source-read token and sync owner. Test its effective privileges against a snapshot owned by the sync job. It should not need source connectivity, AD or OpenID to authenticate.

Record the surviving PBS address/port, namespace, certificate trust and an emergency network/console path. DNS, VPN access, device login and the password vault are dependencies too. Test them from a clean recovery host without shutting down production identity services.

For encrypted snapshots, retain the matching client-side encryption key and a separately retrievable passphrase through your approved offline custody process. Record which key generation protects which snapshot. A new backup key protects future backups; it does not reencrypt old snapshots. Keep previous keys for every retained off-site, tape or exported recovery point. Changing a key-file passphrase is different from creating a new backup-encryption key.

For an encrypted host archive, inspect and restore using the **exact** recorded path. Run on the clean recovery client with the reader repository, trusted TLS and recovered key:

```bash
umask 077
read -r -p 'Destination reader repository: ' recovery_repo
read -r -p 'Destination namespace: ' recovery_namespace
read -r -p 'Exact host/id/timestamp snapshot: ' recovery_snapshot
read -r -p 'Recovered key file: ' recovery_key
read -r -p 'New private restore directory: ' restore_dir
test ! -e "$restore_dir"
proxmox-backup-client snapshot files "$recovery_snapshot" \
  --repository "$recovery_repo" --ns "$recovery_namespace"
proxmox-backup-client restore "$recovery_snapshot" recovery.pxar "$restore_dir" \
  --repository "$recovery_repo" --ns "$recovery_namespace" --keyfile "$recovery_key"
```

`recovery.pxar` is an example archive name: use the archive listed for your pre-created encrypted canary. Before the backup, record a trusted checksum of a harmless canary file independently. After restoring, compare that exact file against the baseline. A restore command finishing is not enough. To exercise a key cutover, restore an old-generation and a new-generation snapshot separately with their own keys. Do not delete your only real key to simulate a failure.

## Finish with an isolated application restore

The file check establishes decryption and content access. A guest service needs a separate acceptance transaction. Choose a disposable representative service, such as Gitea: before backup, record a private repository's known commit and file checksum and prepare an independent recovery login. Make the source backup application-consistent and identify its exact synced snapshot.

On the recovery PVE node, add the destination PBS as storage using its surviving address, recovery credential, namespace, verified TLS trust and matching encryption key. In its Backups view select the recorded VM snapshot and restore it to a **new unused VM ID** and recovery storage. Leave Start after restore and Live restore disabled.

Before boot, inspect every NIC, shared disk and passthrough device. Move the recovered NICs to a dedicated bridge with no physical uplink, host address or forwarding/NAT path. Attach only a probe VM and the restored guest, using static lab addresses without gateways. The probe must not have another interface that can reach the live service. Keep outgoing email, webhooks, mirroring and runners isolated.

Preserve the intended application hostname through the probe's local hosts mapping and use the correct trust chain for HTTPS. Start the guest manually and inspect its console and dependency logs. For Gitea, log in through the recovery account, open the recorded private repository, then clone/read its expected commit and compare the trusted file checksum. A setup wizard or HTTP 200 with missing data is a failed recovery result.

Measure from the agreed incident declaration, including access/key retrieval when it is part of the objective:

| Milestone | Evidence |
|---|---|
| Recovery access ready | Independent credentials, trusted network path and matching key |
| Restore completed | Exact snapshot, unused VM ID, destination storage and task result |
| Guest booted | Console and service/dependency state |
| Application usable | Independent login plus correct repository/record data |

Keep snapshot age (potential data loss) separate from elapsed recovery time. Include operator delays and any configuration repair in the elapsed result. An isolated drill does not measure public DNS cutover unless that path was deliberately included. Compare actual results with the service's recovery objectives; do not invent benchmark timings.

After recording evidence, shut down the recovered guest and confirm the lab VM ID before cleanup. Do not reconnect the test copy to production. Retain backup history and keys according to their reviewed policy.

## Operate the recovery plan without another custom exporter

Keep native PBS backup/sync/verification notifications enabled and send them to a tested operator destination. In each scheduled review, inspect the newest **expected guest** snapshot on the destination, not just the last sync task status. Record the last successful restore and the next due drill in your operations record. Set thresholds from your recovery-point and recovery-time objectives.

| Evidence | Meaning | If it fails |
|---|---|---|
| Recent destination snapshot for the exact guest | Recovery-point freshness | Check source completion, filters and sync history |
| Destination verification task | Stored backup integrity | Investigate failed data and supported resync procedures |
| Independent-key canary restore | Access and decryption path | Check local reader, trust and key custody |
| Isolated application transaction | Usable service/data | Investigate guest, database and application dependencies |

These checks can be automated later if the estate warrants it, but a bespoke collector is not required to establish a usable recovery workflow. Keep the native notifications, exact snapshot inventory and recorded restore evidence as the operational baseline.

## Official references

- [PBS remotes, sync permissions, filters and namespaces](https://pbs.proxmox.com/docs/managing-remotes.html)
- [PBS roles and token privilege separation](https://pbs.proxmox.com/docs/user-management.html)
- [Client listing, restore and prune commands](https://pbs.proxmox.com/docs/proxmox-backup-client/man1.html)
- [Retention, verification and garbage collection](https://pbs.proxmox.com/docs/maintenance.html)
- [Backup client encryption and snapshot protection](https://pbs.proxmox.com/docs/backup-client.html)
