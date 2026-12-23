---
id: OPS-002
title: Deploying and destroying the platform
status: approved
updated: 2026-12-22
source_hash: "3fed2ea1593a"
---

# Deploying and destroying the platform

How to deploy and destroy the platform (management groups, log platform, network, policies) as a whole. The always-on part (state, CI identities,
the top-level management groups) is out of scope and remains after destroy. The design is in chapter 4 of [DES-003](../design/DES-003-governance.en.md).

## Prerequisites

| What you need | How to check |
|:--|:--|
| Seeding and the `bootstrap` stack are done | "Verify" in [OPS-001](OPS-001-initial-setup.en.md) |
| In the last run of the workflow "Landing zone" on `main`, `bootstrap` succeeded | Actions in GitHub |
| You are a platform administrator of the portal. The initial setup of the portal (GitHub App) is done | "Administration" in the portal shows "Initial setup is complete" (step 6 of [OPS-001](OPS-001-initial-setup.en.md)) |

To start from GitHub without the portal, instead of the portal you need permission to run the repository's workflows manually.

## Deploy

1. Open "Administration" in the portal.
2. Press "Deploy the platform", check the explanation that appears, and press "Start deployment".
3. The stacks are applied from the top in order: the always-on part (`bootstrap`), the canary hierarchy (management groups → policies), then production
   (management groups → log platform → network → policies → vending). For each stack, plan, plan checks,
   apply, and live specs run. If any of them fails, the later stacks do not run. If you have set required reviewers on the GitHub environment, it stops for approval before apply.
4. Progress is shown on the same screen. The deployment continues even if you close the screen. Open it again to see where it is.
   It is finished when everything is "Succeeded" and the status is "Deployed". From nothing, it takes about an hour and a half with `free`.
   `production` takes one to two hours longer, because the firewalls and gateways are created.

If it fails partway, check the cause in the "Logs" of the failed stack, fix it, and deploy again.
What has been created stays as it is, and it continues from where it stopped.

While it is running, the next deploy or destroy cannot be started. Who started it and when are shown in the history of "Administration".

To start from GitHub (when the portal cannot be used): Actions → "Landing zone" → Run workflow, select `main` as the branch and
`deploy` as `action`. On the command line, it is as follows. What runs is the same as when it is started from the portal.

```bash
gh workflow run landing-zone.yaml --ref main -f action=deploy
```

## Apply changes

Changes to settings and code are made with a PR merged into `main`.

- In a PR, the plan and checks of all stacks run. The diff is shown in the job summary.
  While the platform is destroyed, the plan of the vending stack still passes. It skips the parts that read what is in
  the platform (the assignments that exemptions target, and the hub), so that plan is only for reading. The apply is
  done by a run after the platform is deployed.
- A change only to landing zone definitions (`config/landing-zones/`) does not run this workflow.
  The vending workflow "Vending" applies just that one ([OPS-004](OPS-004-vending.en.md)).
- On merge, apply runs **only when the platform is deployed**. Newly added stacks are also deployed at this time.
  While the platform is not deployed, nothing changes.
- Apply proceeds in the same order as deploy. If the apply to the canary hierarchy or its live specs fail, production does not change.
  An Issue (`landing-zone-failure`) is opened, so submit a PR that fixes the cause.
- If you merge several times while a run is in progress, only the newest run waits (older waiting runs are cancelled).
  Every run applies the whole content of `main` at that time, so what a cancelled run would have applied is applied by
  the next one.
- When the Azure Firewall SKU (`firewall_sku`) changes, the traffic allowed by the rules of each landing zone stops for up to about 35 minutes within the same run (because the policy is created again; [ADR-0049](../adr/ADR-0049-firewall-sku-change.en.md)). Merge at a time of little use.

## Destroy

1. Do not merge pull requests until the destroy is finished (vending PRs or any other).
   Only one run of this workflow runs at a time, and only one can wait (a GitHub rule).
   If you start a destroy while a run is in progress and merge another pull request while it waits, the newer run
   takes the waiting place and the waiting destroy is cancelled. If it was cancelled, press the button again.
2. Open "Administration" in the portal and press "Destroy the platform".
3. Check the explanation that appears and the list of user resources in the network resource groups of the vended subscriptions (see after the table below),
   enter the top-level management group ID (`root_id` in `config/platform.yaml`), and
   press "Start destroy". It cannot be started while a vending apply (a run of "Vending") is running. Press it again after that finishes.
4. The stacks are destroyed from the bottom in order (vending → policies → network → log platform → management groups,
   then the policies → management groups of the canary hierarchy). At the end, it checks that nothing remains and
   that the always-on part is intact.
5. Progress is shown on the same screen. It is finished when everything is "Succeeded" and the status is "Not deployed".

To start from GitHub (when the portal cannot be used): first check that no run of "Vending" is in progress.
Actions → "Landing zone" → Run workflow, select `main` as the branch and `destroy` as `action`, and enter the top-level management group ID in `confirm`.

```bash
gh workflow run landing-zone.yaml --ref main -f action=destroy -f confirm=<root_id>
```

What destroy deletes, and what remains:

| Deleted | Remains |
|:--|:--|
| Management groups below the top level (production, canary) | The top-level management groups (`alz`, `alz-canary`) and the management group settings |
| Policy assignments, custom definitions, role assignments for the remediation identities | The state storage, the CI identities and their permissions |
| The placement of the platform subscriptions (they go back directly under `alz`) | The subscriptions themselves |
| The resource group of the log destination (workspace, data collection rules, notification recipients, alerts) | The logs of the workspace. For 14 days after deletion, creating it again with the same name brings them back |
| Budgets of the platform subscriptions, diagnostic settings of the management groups | Actual costs, resource provider registrations |
| Paid Defender for Cloud plans (they go back to the free tier) and the notification recipient settings | The free foundational features of Defender for Cloud |
| The settings that send the activity log, service health notifications (`rg-<root_id>-service-health-<region>`) | The log export destination (`rg-<root_id>-archive-<region>`). Exported logs cannot be deleted until the retention period has passed ([ADR-0042](../adr/ADR-0042-log-archive.en.md)) |
| AMBA alerts (when `amba` is on). Their location (`rg-<root_id>-amba-<region>`) and the rules the policies created | |
| The network resource groups of the vended subscriptions (`rg-<landing zone>-network-<region>`) and what is placed in them | The vended subscriptions, and the resources that users created in other resource groups |
| What vending created (permissions, budgets, exemptions, the connection to the hub, firewall rules, flow logs) | |
| Custom Private DNS zones (with the records that users wrote) | |

The network resource group of a vended subscription is created by the vending stack, and is deleted with what users placed in it.
The destroy confirmation lists the resources that users placed there (the VNet, NSG and route table that the vending stack created, and the AMBA rules, are not listed).
If something should be kept, ask the users to move it to another resource group before destroying.
If something uses a vended VNet (a NIC, a private endpoint and so on), in whichever resource group, the subnets cannot be deleted,
so destroying stops at vending. Ask the users to remove it, and destroy again.

The rules that the AMBA policies created are not deleted when the assignments are removed, and they are also created in users' resource groups.
Before deleting the `management` stack, the pipeline looks for them under the top-level management group and deletes them (`alzkit amba cleanup --destroy`,
[ADR-0044](../adr/ADR-0044-amba.en.md)).

Nothing the platform placed in the platform subscriptions remains, except the log export destination. The live spec after destroy (`tests/spec/test_destroyed.py`)
checks that nothing remains (and that the export destination does remain).
For the settings that send the activity log, Azure can return old content for about 30 minutes, both after they are placed and after they are deleted.
During that time, the test waits (up to 35 minutes). Even if you deploy again right after destroying, it does not fail
([ADR-0029](../adr/ADR-0029-subscription-settings-by-terraform.en.md)).

The log export destination is not deleted by the pipeline. To delete it, for example when cleaning up a verification environment, a person deletes it in the Azure portal or with the CLI.
If the retention policies are not locked, you can delete the retention policy of each container and then delete the storage. If they are locked,
neither the containers nor the storage can be deleted until the period of every blob has passed and the blobs are gone ([ADR-0042](../adr/ADR-0042-log-archive.en.md)).
The deleted storage is recreated by the next deployment.

If the plan waits for 5 minutes and fails with `context deadline exceeded, last retryable error: GET … ResourceGroupNotFound`,
a resource group that the platform created has been deleted by hand. Create an empty resource group with the same name, and run it again
(the contents are recreated by the next apply; checked on 2026-12-22 with the resource group of the export destination).

```bash
az group create --subscription <subscription ID> --name <resource group name> --location <region>
```

If the confirmation input does not match, the portal refuses to start. When started from GitHub, if `confirm` does not match,
or if it is run from a branch other than `main`, it stops in the first job and deletes nothing.

## Send Entra ID logs (once, after the first deploy)

The Entra ID audit logs (records of changes to users, groups, apps, and roles) and sign-in logs are sent to the operations log
workspace and kept for 365 days. The kinds to send are set in `entra_id_logs` of `config/logging.yaml`.
This is a tenant-wide setting and needs tenant administrator permissions (Global Administrator or Security Administrator), so
seeding creates it, not the pipeline. The destination workspace is created in the first deploy, so it cannot be created in the seeding
of the initial setup (it shows `… デプロイ後`).

After the first deploy is finished, the person who ran seeding runs it again.

```bash
uv run alzkit seed apply
```

Check whether the logs are arriving in "Administration" → "Entra ID logs" in the portal. It takes about 15 minutes until they start arriving.

- Seeding deletes other Entra ID diagnostic settings that send to the same workspace (such as ones made by hand).
  This is so that the same logs are not ingested twice.
- Destroying the platform leaves the setting in place (like the always-on part). After deploying again, check in the portal that the logs are arriving.
  If they are not, delete the setting and run seeding again.

  ```bash
  az rest --method delete \
    --url "https://management.azure.com/providers/microsoft.aadiam/diagnosticSettings/to-law-<root_id>-<region short name>?api-version=2017-04-01"
  ```

- Audit logs, and sign-in logs of people and managed identities, arrive even in a tenant without Entra ID licenses
  (checked in the verification tenant on 2026-12-19). There are no app sign-ins unless there is an app that signs in
  with a secret or certificate. Microsoft Graph activity logs (P1 or higher) and risk detections (P2) are
  added to `entra_id_logs` when there are licenses.
- The volume in the verification tenant is about 6 MB per day (mostly managed identity sign-ins). It fits within the free ingestion allowance
  (5 GB every month).

## Verify

After deploy:

```bash
uv run pytest --live tests/spec/test_management_groups_canary.py tests/spec/test_policy_canary.py \
  tests/spec/test_management_groups.py tests/spec/test_management.py \
  tests/spec/test_connectivity.py tests/spec/test_policy.py
```

After destroy:

```bash
uv run pytest --live --after-destroy tests/spec/test_tenant.py tests/spec/test_destroyed.py tests/spec/test_bootstrap.py
```

## See only the diff

In Actions in GitHub → "Landing zone" → Run workflow, select `plan` for `action` to show the diff between
the settings and the live environment without changing anything. It can be run from any branch.
