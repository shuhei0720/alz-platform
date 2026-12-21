---
id: ADR-0049
title: Change the firewall SKU by creating the policy again
status: approved
updated: 2026-12-21
source_hash: "b224bd600f18"
---

# ADR-0049: Change the firewall SKU by creating the policy again

## Context

The Azure Firewall SKU (`Standard`, `Premium`) is chosen with the toggle `firewall_sku` (8.2 of [DES-005](../design/DES-005-network.en.md)).
Until now, the name of the policy was the same whatever the SKU (`afwp-<root_id>-<short name>`), and changing the SKU updated the SKU of the same policy and of the firewall, each on its own.

- A policy made for a higher SKU cannot be attached to a firewall of a lower SKU (Microsoft documentation).
- The firewall refers to the policy, so Terraform updates the policy first. Raising `Standard` to `Premium` leaves a
  `Premium` policy attached to a `Standard` firewall, which is refused.
- Under the policy there are the common rules (made by the connectivity stack) and the rules of each landing zone (made by the vending stack).
  The pipeline runs the vending stack after the connectivity stack ([DES-002](../design/DES-002-control-plane.en.md)).

## Decision

- The name of the policy carries the SKU (`afwp-<root_id>-<short name>-<SKU in lowercase>`). Both `alzkit.naming` and `modules/config` make the name with the same expression.
- Changing the SKU changes the name, and Terraform creates the policy again. The policy and the common rules are created first, and the old ones are deleted after (`create_before_destroy`). One run goes in this order.
  1. Connectivity stack: create the policy of the new SKU and the common rules in it
  2. Connectivity stack: switch the SKU and the policy of the firewall in one update
  3. Connectivity stack: delete the old common rules and the old policy. The rules of each landing zone are deleted together with the old policy
  4. Vending stack: create the rules of each landing zone in the new policy (the old ones in the state drop out on refresh as gone)
- The rules of each landing zone do not work from 2 to 4 (a few minutes to about 20 minutes). This is written on the
  composition screen (the description in `schemas/toggles.schema.json`) and in the documents (8.2 of [DES-005](../design/DES-005-network.en.md), "Apply changes" in [OPS-002](../operations/OPS-002-landing-zone-lifecycle.en.md)).
- The destroy guard (the plan check) stops the deletion of the firewall, but not the recreation of the policy and the rule collection groups. Switching the SKU is an update of the firewall, not a deletion.

## Checks in the live environment

| Date | What was checked | Result |
|:--|:--|:--|
| 2026-12-21 | Create two rule collection groups in a policy (`Standard`) not attached to a firewall, and delete the policy | Deleted without refusal. The groups were deleted with it |

Switching the SKU and the policy of the firewall in one update (`Standard` → `Premium` → `Standard`, two hubs) is checked on real resources and written here.

## Options considered

| Option | What it is | Why it was not chosen |
|:--|:--|:--|
| Change the SKU of the same policy (until now) | Update the policy and the firewall, each on its own | Refused when raising the SKU |
| Create the rules of each landing zone also in the new policy before the switch | Put the same rules in the old and new policies, then switch. Nothing stops | The vending stack runs after the connectivity stack, so the change has to be split into two runs, with the state in between held in the settings. More steps and more state |
| Destroy and deploy the platform again to change the SKU | Change it by rebuilding | All traffic stops, and it takes long |

## Consequences

- In a run that changes the SKU, the traffic allowed by the rules of each landing zone stops for a few minutes to about 20 minutes. The traffic allowed by the common rules does not stop.
- The first apply after this change creates the existing policy (whose name has no SKU) again. As when the SKU changes, the rules of each landing zone stop for a while.
