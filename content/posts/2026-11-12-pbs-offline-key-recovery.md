---
title: Recover Encrypted Proxmox Backups Without Your Primary SSO
description: Prepare independent PBS access and an offline key kit, restore an encrypted archive on a clean host,
  and preserve old snapshots through key rotation.
date: 2026-11-12 00:00:00-04:00
draft: false
ShowToc: true
tags:
- proxmox
- backup
- disaster-recovery
- homelab
keywords:
- Proxmox Backup Server encryption key recovery
- PBS restore drill
- offline recovery kit
summary: Prepare independent PBS access and an offline key kit, restore an encrypted archive on a clean host, and
  preserve old snapshots through key rotation.
cover:
  image: /images/posts/pbs-offline-key-recovery/featured.webp
  alt: An operator reaches for a USB drive in an open lockbox beside a backup appliance.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

A backup can survive while its recovery path does not. If the only datastore login uses the directory you are restoring, or its encryption passphrase lives behind the same SSO, the off-site copy may be inaccessible when you need it. This guide prepares independent access, tests an encrypted archive restore, and includes key rotation in the same recovery workflow.

Use a surviving PBS 4.2 server and two disposable Linux clients with the matching supported `proxmox-backup-client`: a writer and a clean recovery host. Install the client through Proxmox's official repository instructions for your distribution. You need administration of a **test namespace**, a local console on the recovery host and approved custody for encryption materials. The server itself is already installed; no production identity service is stopped in this walkthrough.

**Preparation:** the procedure is documentation-based and has not been executed against your PBS. The listed outputs are acceptance criteria. This file-archive test establishes key access and decryption; a full VM boot and application recovery remains a separate drill.

## Prepare access that survives the incident

On the surviving PBS, create a namespace such as `recovery-test` on a datastore with room for a small archive. In Access Control, create two local `pbs`-realm identities, not AD or OpenID logins:

| Identity | Scoped role | Purpose |
|---|---|---|
| `recovery-writer@pbs` | `DatastoreBackup` on the test namespace | Create only the test snapshots |
| `recovery-reader@pbs` | `DatastoreReader` on the same namespace | Read snapshots regardless of writer ownership |

If you use API tokens, both the parent user's ACL and the privilege-separated token's ACL must permit the operation. Keep the recovery reader separate from automated monitoring and routine backup writers. Test reading a snapshot owned by the writer before relying on the ACL.

Record the repository hostname/port, datastore, namespace, CA trust or independently verified TLS fingerprint, and an emergency network path. Obtain a self-signed certificate fingerprint through an already trusted console, not by approving an unknown fingerprint at the moment of recovery. Include DNS, VPN, password-vault and device-login dependencies in the access review.

Use `proxmox-backup-client version` to record the client baseline. On the recovery VM use a fresh local account with no default encryption key, cached PBS session or mounted source disk. Make only its dependency on primary SSO unavailable; keep live production identity services running.

## Create and identify an encrypted recovery point

On the writer, run in one Bash shell. Replace repository/datastore names and namespace; the client prompts for the writer password. For a self-signed server, export the independently recorded `PBS_FINGERPRINT` first.

```bash
set -e
umask 077
work="$(mktemp -d)"
repo='recovery-writer@pbs@pbs-recovery.example:offsite'
namespace='recovery-test'
backup_id="key-recovery-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir "$work/input"
printf 'Recovery marker for %s\n' "$backup_id" > "$work/input/marker.txt"
(cd "$work/input" && sha256sum marker.txt) > "$work/marker.sha256"
proxmox-backup-client key create "$work/key-A.json"
proxmox-backup-client backup "recovery.pxar:$work/input" \
  --backup-type host --backup-id "$backup_id" \
  --repository "$repo" --ns "$namespace" \
  --keyfile "$work/key-A.json" --crypt-mode encrypt
proxmox-backup-client snapshot list "host/$backup_id" \
  --repository "$repo" --ns "$namespace"
```

Choose a strong key passphrase through the prompt. Copy the exact `host/id/timestamp` path from the snapshot listing into the recovery record. Do not select a snapshot later by assuming “the newest” is the intended recovery point.

## Build and retrieve the recovery kit

Put an encrypted copy of `key-A.json` into the approved offline kit; retrieve its passphrase through a separate controlled process. Also retain the snapshot identifier, trusted checksum, server trust information and reader-access instructions. The key filename alone is not a reliable generation identifier: record its fingerprint/identity using the supported key tools and your custody record.

Test the actual retrieval process, including a second custodian if required. A file that exists on the writer's disk is not an independent recovery kit. Keep source credentials, encryption materials and client workspaces out of public Git and ordinary support logs. If creating a paper recovery copy, use the official paper-key workflow and test its reconstruction before relying on it.

On the clean recovery host, start the clock before retrieving secrets. Place the recovered key and checksum on private encrypted scratch storage. The following assumes they are available as `key-A.json` and `marker.sha256` in a private directory whose absolute path you enter:

```bash
set -e
umask 077
read -r -p 'Private recovery directory: ' recovery
test -d "$recovery"
read -r -p 'Reader repository: ' repo
read -r -p 'Namespace: ' namespace
read -r -p 'Exact snapshot path: ' snapshot
chmod 600 "$recovery/key-A.json"
proxmox-backup-client snapshot files "$snapshot" \
  --repository "$repo" --ns "$namespace"
proxmox-backup-client restore "$snapshot" recovery.pxar "$recovery/restored-A" \
  --repository "$repo" --ns "$namespace" --keyfile "$recovery/key-A.json"
(cd "$recovery/restored-A" && sha256sum -c "$recovery/marker.sha256")
```

Require `marker.txt: OK` and a successful command exit. Confirm the archive is encrypted in its file listing. A healthy datastore verification task is valuable but does not replace proving you can retrieve the client-side decryption material.

Use a separate newly generated key and a new restore directory for a negative test. Require a key/decryption mismatch error after valid PBS authentication and TLS. A network or login failure is inconclusive. Never test missing-key recovery by deleting your only real key.

## Rotate keys without stranding older backups

A passphrase change on a key file and creation of a new backup-encryption key are different operations. The former changes how that key file is unlocked; the latter establishes a new generation for future backups. Old snapshots still require the key that encrypted them.

For this test, return to the writer, create `key-B.json` with `proxmox-backup-client key create`, and write another archive with `--keyfile "$work/key-B.json"`. Use a clearly identified new test backup ID if you want to keep generations visibly separate. Add B and its passphrase retrieval instructions to the kit while retaining A.

Restore **one exact snapshot from each generation** on the clean recovery host, using the matching key and separate output directories. Check both against their trusted marker checksum. Record the snapshot-to-key mapping and ensure the off-site sync filters include both groups if you separated them.

Keep A for as long as any retained snapshot, off-site copy, tape or export still needs it. New-key backups can change deduplication behavior and capacity needs; check storage before a broad cutover. Preview retention at the destination so it does not silently remove the last recovery point you intended to keep.

## Troubleshoot the missing dependency

| Failure | First checks |
|---|---|
| Cannot list snapshots | Reader ACL, token-parent ACL, namespace, network and TLS trust |
| Correct login; wrong archive | Exact snapshot path and archive name from `snapshot files` |
| Decryption fails | Key generation, passphrase and snapshot-to-key mapping |
| Checksum differs | Correct snapshot and trusted baseline, then restore/log errors |
| Kit reachable only through SSO | Replace that dependency and repeat from a clean local account |

Do not weaken certificate checks to get past a recovery failure. Preserve error logs without secrets and identify whether the failed boundary was access, retrieval, decryption or restored content.

Return offline media to custody. Retire test snapshots only through the test namespace's reviewed retention process; preserve the keys for any snapshots kept. Private scratch can be captured in VM snapshots/backups, so use disposable encrypted recovery storage with an explicit disposal policy.

The completed record should identify the reader, client/server versions, exact snapshot, key generation, checksum result, retrieval time and unresolved dependency. Repeat after identity, network, certificate, key or custody changes. Extend this evidence with an isolated guest/application restore before treating it as a complete disaster-recovery test.

## Official references

- [PBS client usage, repositories and encryption](https://pbs.proxmox.com/docs/backup-client.html)
- [PBS key, snapshot and restore commands](https://pbs.proxmox.com/docs/proxmox-backup-client/man1.html)
- [Local realms, roles and token privilege separation](https://pbs.proxmox.com/docs/user-management.html)
- [PBS namespace permissions](https://pbs.proxmox.com/docs/storage.html#namespace-permissions)
- [Off-site sync scope](https://pbs.proxmox.com/docs/managing-remotes.html)
