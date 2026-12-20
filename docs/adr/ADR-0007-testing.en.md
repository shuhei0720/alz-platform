---
id: ADR-0007
title: Tests are written with pytest, and live specs are written first
status: approved
updated: 2026-12-17
source_hash: "0a0146c7de50"
---

# ADR-0007: Tests are written with pytest, and live specs are written first

## Context

Tests that use Terraform mocks can only check "whether the code produces the intended plan".
Whether a policy actually takes effect, whether a route is actually added, and whether a name resolves to a private IP cannot be known without looking at the deployed environment.

## Decision

Tests are divided into four kinds, and all except the Terraform mock tests are written with pytest.

| Kind | Location | What it checks | Connection to Azure |
|:--|:--|:--|:--|
| Unit tests | `tests/unit` | Validation of the settings, resolution of toggles, behavior of the tools | Not needed |
| Terraform mock tests | `tests/` of each module and stack | The intended resource definitions are produced from the input | Not needed |
| Plan checks | `tests/plan` | The plan does not contain changes that must be stopped | Needed to create the plan |
| Live specs | `tests/spec` | Azure after deployment meets the specification | Needed (read) |

- In each phase, the live specs are written first. Passing them in the live environment is a condition for completing the phase.
- Live specs do not use Terraform state or outputs; they read Azure Resource Manager directly.
- A deny by policy is checked by an actual deny of a deployment that violates it.
- Each test is marked with the ID of the requirement it covers, with `@pytest.mark.req`.

## Reasons

- Reading without going through Terraform finds both mistakes in Terraform and changes made outside Terraform.
- The tools and the portal are written in Python, so the tests can use the same language, with the same clients and data structures ([ADR-0008](ADR-0008-python.en.md)).
- Existing tools for testing live environments are not adopted. awspec is only for AWS. InSpec supports Azure, but is distributed under the Chef license agreement.

## Consequences

- Live specs run only in CI, where there are credentials for Azure. Locally, only collection and syntax checks can be done.
- Tests that check a deny try to deploy to the live environment. They use a dedicated resource group, and include the cleanup in the test.
- Tests of disabled parts are skipped. On `free`, specifications that assume a part exists cannot be checked.
