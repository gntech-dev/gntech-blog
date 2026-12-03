---
title: Restore a Proxmox Service and Measure When Users Can Use It
description: Restore an off-site VM into an isolated network, verify real Gitea repository data, and measure recovery
  through a successful authenticated workflow.
date: 2026-11-14 00:00:00-04:00
draft: false
ShowToc: true
tags:
- proxmox
- backup
- disaster-recovery
- monitoring
keywords:
- Proxmox recovery time
- RTO drill
- isolated VM restore
- application validation
summary: Restore an off-site VM into an isolated network, verify real Gitea repository data, and measure recovery
  through a successful authenticated workflow.
cover:
  image: /images/posts/proxmox-application-recovery-time/featured.webp
  alt: A stopwatch and a laptop on a warmly lit workbench in front of a server rack.
  caption: AI-generated editorial artwork.
  relative: false
lastmod: '2026-12-03T10:00:00-04:00'
---

The restore progress bar ends before recovery does. A guest still has to boot, start its dependencies and serve the right data to a user. This guide turns a Proxmox restore into an application recovery drill using an existing Gitea service, rather than a custom HTTP marker server.

Use Proxmox VE 9, an off-site PBS recovery point, spare restore storage, an unused VM ID, and a separate probe VM. The source is an existing disposable Gitea VM with a PostgreSQL-backed service. The procedure applies to other services if you replace the acceptance transaction with their real read-only workflow. Do not run two copies of a production identity, queue worker or public service on the same network.

**Preparation:** this runbook is not an executed recovery measurement. Record actual elapsed times during the drill; no RTO or data-integrity success is claimed by its publication.

## Define a user-visible recovery result

Before the backup, create a private test repository with a known commit and a file such as `recovery-proof.txt`. Record the exact commit ID and file checksum on the probe VM. Confirm an independent recovery login can read that repository. Keep its password/token outside the source VM and outside primary SSO if independent access is part of the objective.

The acceptance test is: log in to the recovered Gitea instance, open the correct private repository, and clone/read the recorded commit with the correct file bytes. A login page, TCP connection or generic HTTP 200 cannot prove that repository data survived.

Create an application-consistent recovery point. For this disposable Gitea VM, schedule a brief maintenance window, stop Gitea so no repository/database changes occur, take the planned VM backup with the database in an appropriate consistent state, and resume the source through its service runbook. Confirm that **that exact snapshot** reaches off-site PBS. VM snapshot-mode assumptions and database consistency need their own review; enabling the guest agent alone is not a complete application backup policy.

Record snapshot age separately from recovery duration. The backup's timestamp describes potential data loss; it is not the time needed to get service back.

## Prepare an isolated recovery network

Create a dedicated Linux bridge on the recovery PVE node through its Network view. Give it no physical bridge port, no host IP and no gateway. Apply network changes through your established console/recovery procedure. Verify the bridge is not included in NAT, forwarding, SDN or firewall rules that provide an unintended route.

Connect only the probe and later the restored VM to that bridge. Use example static addresses `192.0.2.20/24` for the probe and `192.0.2.10/24` for the recovered service, with **no default gateway**. Substitute an isolated range appropriate to your lab. The probe must have no second NIC that can reach the live service. Use consoles to administer both systems.

| Boundary | Verify before boot |
|---|---|
| Guest network | All restored NICs moved to the isolated bridge or disconnected |
| Host path | No uplink, routing or accidental NAT from the lab bridge |
| External jobs | Email, webhooks, mirroring, runners and scheduled side effects cannot escape |
| Passthrough | No restored physical device or shared writable disk can affect production |
| Startup | Automatic startup disabled; operator starts the guest only after inspection |

On the probe, map the original Gitea hostname to the isolated guest IP in its local hosts file. Preserve the original application hostname because repository URLs and cookies may depend on it. For HTTPS, use the correct trust chain available independently; do not disable TLS validation to make the test pass. A service requiring a separate reverse-proxy VM or internal DNS must include those dependencies in the isolated recovery design and timing.

## Start the incident clock before retrieving access

Use one observer clock and an incident record. A workstation stopwatch is adequate if you record its manual timing uncertainty. Capture these milestones:

| Milestone | Evidence |
|---|---|
| Incident declared | UTC time and monotonic stopwatch start |
| Recovery access available | Off-site credentials, network and keys retrieved |
| Exact snapshot selected | PBS group, timestamp and required key generation |
| Restore complete | PVE task ID, target storage and task result |
| Guest started | PVE task result and guest console evidence |
| Application usable | Independent login and verified repository content |

Do not prefetch keys and then describe the result as including key retrieval. State which preparations were outside the timed window.

## Restore without starting the guest

On the recovery PVE node, add the surviving PBS as storage through **Datacenter → Storage → Add → Proxmox Backup Server** if it is not already configured. Use the recovery-side identity, datastore/namespace and independently trusted TLS information. Supply the matching client encryption key through PVE's supported storage-key configuration when required; protect it as recovery material.

In that storage's Backups view, select the **recorded** snapshot and choose Restore. Set a new unused VM ID and recovery storage. Leave **Start after restore** and **Live restore** disabled. Start the restore and record its task ID and completion time.

Inspect Hardware and Options while the VM is stopped: disable Start at boot, review all NICs, bridge assignments, extra disks, shared mounts, passthrough and boot devices. Do not assume the source's network settings are safe on the recovery node. Move the NICs into the planned isolated network before booting.

Start the VM manually. Through its console, configure the isolated static address without a gateway and inspect the service's startup. For a Compose-backed Gitea VM:

```bash
cd /opt/gitea
docker compose ps
docker compose logs --since 10m db gitea
```

Use the actual project directory and service names. If they differ, update the recovery record before the incident, not by guessing in the middle of the drill. Include every dependency fix in the elapsed time.

## Verify the actual service and data

From the isolated probe, open Gitea at the expected hostname and sign in through the independent recovery account. Open the private repository and confirm the recorded commit exists. Clone it over the intended HTTP(S) path, entering credentials through your approved credential helper or prompt rather than putting them into a URL.

Inside the fresh clone:

```bash
git rev-parse HEAD
git show --no-patch --format=fuller HEAD
sha256sum recovery-proof.txt
```

Compare against the previously recorded commit/checksum. If the backup intentionally predates the newest commit, verify the expected recovery-point commit instead and record the resulting data-loss boundary. Do not compare only two files restored from the same untrusted source.

Stop the stopwatch only after successful authenticated access and matching data. Record any polling delay or manual reaction time. An empty repository, setup wizard or wrong instance means recovery has not met its acceptance condition even if the web server is healthy.

## Diagnose delays before changing the objective

| Stage stalled | First investigation |
|---|---|
| Snapshot access | Local recovery identity, token ACLs, TLS trust, independent network/key retrieval |
| Restore | PBS verification/task logs, destination capacity, bandwidth and target storage |
| Guest boot | Disk/controller/boot configuration, console errors and filesystem state |
| Application startup | Database readiness, data directories, secrets and service logs |
| User validation | Hostname/TLS, recovery account, repository storage and expected commit |

Compare total elapsed time with the service's agreed recovery time objective. Keep the stage breakdown: faster storage does not fix a ten-minute delay retrieving an unavailable password vault. This isolated drill omits public DNS cutover and real user routing unless you deliberately include representative equivalents, so do not describe it as a fully measured production cutover.

After saving redacted evidence, shut down the recovered VM and confirm its **lab VM ID**. Remove it only through the reviewed cleanup process and retain the source backup. Restore the probe's hosts file. Remove the temporary bridge only after confirming no other guests use it. Do not reconnect the recovered copy to production as a cleanup shortcut.

## Official references

- [Proxmox VE backup and restore](https://pve.proxmox.com/pve-docs/chapter-vzdump.html)
- [Proxmox VE network configuration](https://pve.proxmox.com/pve-docs/pve-network-plain.html)
- [Gitea backup consistency and restore](https://docs.gitea.com/administration/backup-and-restore/)
- [PBS encryption and client restore](https://pbs.proxmox.com/docs/backup-client.html)
