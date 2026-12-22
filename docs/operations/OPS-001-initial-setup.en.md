---
id: OPS-001
title: Initial setup procedure (seeding)
status: approved
updated: 2026-12-21
source_hash: "7fb128e553f3"
---

# Initial setup procedure (seeding)

The procedure that creates, with a person's permissions, the minimum needed until the pipeline can run on its own.
It is done once, first, on a new tenant. What is created and its design are in
[DES-002](../design/DES-002-control-plane.en.md).

## Prerequisites

| What is needed | How to check |
|:--|:--|
| Owner of the tenant root (`/`), or User Access Administrator and Contributor | In the Azure portal, "Management groups" → tenant root → "Access control (IAM)" |
| A role in Entra ID that can create app registrations and grant tenant-wide consent (Global Administrator or Privileged Role Administrator) | "Roles and administrators" in Entra ID |
| The subscriptions written in the configuration (platform and always-on part) are enabled | `uv run pytest tests/spec/test_tenant.py --live` |
| `uv`, Azure CLI | `uv --version`, `az version` |
| `config/platform.yaml` and `config/settings.yaml` contain real values ("Write the configuration" below) | `uv run alzkit validate --strict` |

A Global Administrator can become User Access Administrator of the tenant root by turning on "Access management for
Azure resources" under "Properties" in Entra ID. It can be turned off again after seeding.

### Write the configuration

The input for the whole platform is written in two files.

| File | What to write | How to change it later |
|:--|:--|:--|
| `config/platform.yaml` | Top-level management group, tenant, platform and always-on part subscriptions, repository, billing scope | Change it by pull request, then seed again |
| `config/settings.yaml` | Regions and address spaces, address reservations, budgets, contacts, scheduled notifications, common tags, the platform configuration (profile and toggles) | "Administration" → "Platform settings" / "Platform configuration" in the portal (this becomes a request). It can also be changed by pull request |

To fork this repository and use it in your own environment, rewrite the two files with your own values, and remove
what belongs to the original environment.

- `config/seed.yaml` (the result of seeding in the original environment; seeding recreates it)
- The landing zone definitions in `config/landing-zones/` (subscriptions of the original environment)
- The team definitions in `config/teams/` (people of the original environment, and app registrations that trust the
  original repository)

To run the sample app (`samples/`), rewrite the application ID in `samples/sales-portal/app.yaml` with that of the
app recreated in your environment ([samples/README.md](../../samples/README.en.md)).

The following links point to the original repository and to the portal of the original environment. They do not
affect how things work, but rewrite them if you publish your fork.

- `README.md` and `README.ja.md` (the CI badge, the link to the introduction page)
- `SECURITY.md`, `SECURITY.ja.md` and `.github/ISSUE_TEMPLATE/config.yml` (where to report vulnerabilities)
- `REPOSITORY` in `portal/src/pages/Intro.tsx` (the link from the introduction page to the repository; the same
  value is in `tests/unit/test_intro.py`)

Decide the primary region (`role: primary`) and its short name before seeding. They go into the location and the
names of the always-on part (the portal, the state storage), so they cannot be changed after seeding (validation
rejects settings that differ from what is recorded in `config/seed.yaml`).

### Number of subscriptions

The minimum is 4 (always-on part, management, connectivity, security). The identity subscription (for the identity
infrastructure, such as domain controllers) can be left out if there is nothing to put in it. To leave it out, do
not write it in `subscriptions` in `config/platform.yaml`, in `budgets` in `config/settings.yaml`, or as
`subscriptions: [identity]` in `config/management-groups.yaml`.

A billing account has a limit on the number of subscriptions it can have (it depends on the type of agreement; in the
Microsoft Customer Agreement environment where this platform was verified, the limit was reached at 5). When the
limit is reached, vending cannot create new subscriptions
(`SubscriptionCountReachedLimit`). In that case, use vending with existing subscriptions, or ask Azure support to
raise the limit.

## Procedure

### 1. Sign in

```bash
az login --tenant <tenant ID>
```

### 2. Check what will be created

```bash
uv run alzkit seed plan
```

It only reads, and lists what it would create, change or delete.
If a platform subscription is outside the management group hierarchy, it is moved directly under the top-level
management group (`root_id`).
Subscriptions already inside the hierarchy are not moved.
If an MCSB assignment that Defender for Cloud put in place automatically (`SecurityCenterBuiltIn`) remains on a
platform subscription, it is removed ([ADR-0016](../adr/ADR-0016-defender-for-cloud.en.md)).

Items shown as "Every run" (registration of resource providers at the top-level management group) are requested on
every run, because there is no way to read the registration state. Requesting them any number of times gives the
same result.

The things for the portal (the storage, the app registration for sign-in, the key vault that holds the GitHub App
key) are also created here. The app registration is given tenant-wide consent to the permissions needed for sign-in
(`openid`, `profile`, `email`)
([DES-007](../design/DES-007-portal.en.md), chapter 12). The person who runs it becomes the first platform
administrator of the portal.

### 3. Run it

```bash
uv run alzkit seed apply
```

It takes a few minutes. If it fails partway, fix the cause and run it again. What has already been created stays as
it is.

### 4. Commit the result

`config/seed.yaml` is created. It contains the client ID of the plan identity, the ID of the portal's app
registration, the portal's host name, and the region where the always-on part was placed (the primary region). None
of these are secret. Open a pull request and merge it into `main`.

### 5. Run the pipeline

The merge into `main` runs the "Landing zone" workflow. In the first job, the `bootstrap` stack creates the state
storage and the identities for the remaining stacks. The platform stacks only plan until the platform is deployed,
and create nothing. On the first run, the GitHub environments (`plan`, `bootstrap`) are created automatically.

The same merge also runs the "Portal" workflow. After the portal's identity and permissions exist, it deploys the
portal and checks the deployed portal by driving a browser automatically. The portal's URL is `portal_hostname` in
`config/seed.yaml` (it can also be shown with `uv run alzkit ci portal-url`).

### 6. Set up the connection to GitHub in the portal

As a GitHub App, the portal turns requests into pull requests and starts the deployment and destruction of the
platform. A platform administrator creates the App once from the portal screens
([DES-007](../design/DES-007-portal.en.md), 7.1).

1. Open the portal. The person who ran seeding is the first platform administrator. Also sign in to GitHub as the
   owner of the repository
   (for an organization's repository, an owner of the organization; first set `github.owner_type` in
   `config/platform.yaml` to `Organization`).
2. In the menu, "Administration" → "Create the App on GitHub". On the GitHub screen, check the name and press
   "Create GitHub App".
   You return to the portal, and "The GitHub App was created" is shown.
3. "Install on GitHub". On the GitHub screen, choose "Only select repositories", select only this repository, and
   press "Install". You return to the portal, and "Initial setup is complete" is shown.

4. Protect `main`. The same guidance appears in the third step of the initial setup in "Administration".
   1. Save the repository's `.github/rulesets/main.json` locally.
   2. In the repository's Settings → Rules → Rulesets on GitHub, choose "New ruleset" → "Import a ruleset",
      select the saved file, and press "Create".
   3. Return to the portal and press "Check again". "Initial setup is complete" is shown.

   With the GitHub CLI, the following command does the same, run as an administrator of the repository.

   ```bash
   gh api -X POST repos/<owner>/<repository>/rulesets --input .github/rulesets/main.json
   ```

The portal imports the App's private key into the key vault. It appears neither on the screen nor in a file. There
is nothing for a person to keep.

With `main` protected, getting into `main` requires a pull request and a passing `Static checks` check.
The check that limits changes made through the portal to landing zone definitions only works once this is
in place ([DES-007](../design/DES-007-portal.en.md), 10.5). The portal is not given permission to change this
setting.
In a private repository, using rules requires a paid GitHub plan.

This completes the always-on part. The platform (management groups, policies and so on) is deployed with
[OPS-002](OPS-002-landing-zone-lifecycle.en.md). After the first deployment, run seeding again to start sending
Entra ID logs ("Send Entra ID logs" in the same document).

### 7. Set reviewers on the GitHub environments (optional)

If platform administrators are set as "Required reviewers" on the apply environments (all except `plan`) in the
repository's Settings → Environments, approval on GitHub is required before apply. The pipeline runs without this
setting too.

No setting is needed to keep the identities that can change Azure from being used from branches other than `main`.
The identities themselves only trust apply jobs that run the content of `main`
([DES-002](../design/DES-002-control-plane.en.md), chapter 4).

## Check

```bash
uv run alzkit seed plan                                   # Items that need changes: 0
uv run pytest --live tests/spec/test_tenant.py tests/spec/test_bootstrap.py
```

## When things go wrong

| What happens | Cause and fix |
|:--|:--|
| "Administration" shows "The initial setup state cannot be checked right now" | The portal cannot reach the key vault or GitHub. Right after the portal is deployed, wait a few minutes for the roles to take effect. If it continues, check that `bootstrap` in the "Landing zone" workflow succeeded (role assignments to the portal's identity) |
| "The GitHub App could not be created" is shown | More than one hour passed since you started, or you came back from a different screen. If the App was created in GitHub's Settings → Developer settings → GitHub Apps, delete it and start again |
| "The owner of the GitHub App differs from the owner of the repository" is shown | You were signed in to GitHub with a different account. Delete the App that was created, sign in as the owner of the repository, and start again. For an organization's repository, check `github.owner_type` |
| "The GitHub App key could not be imported into the key vault" is shown | The role `<root_id>-portal-signing` is not assigned to the portal's identity, or has not taken effect yet. Delete the App that was created, wait a few minutes, and start again |
| GitHub says "Name is already in use" | An App with the same name exists somewhere on GitHub. Change the name on the GitHub screen and create it (any name works) |
| "The App cannot be found on GitHub" is shown | The App was deleted on the GitHub side. Do step 6 from the beginning. The key is replaced with a new one |
| Installed, but still at step 2 | This repository is not included in the installation. Add the repository in GitHub's Settings → Applications → the App you created → Configure |
| Imported the ruleset, but still "main is not protected" | Check that the ruleset is "Active" and that its target is the default branch. The check name is `Static checks` (the job name in `.github/workflows/ci.yaml`). Branch protection in the old style (the Branches screen) does not count |
| An apply job fails with `AADSTS7002131` | The identities that can change Azure only trust the jobs of `terraform.yaml` on `main`. Check that it was not started from a branch and that the workflow file name was not changed. If the repository's name or owner changed, fix `config/platform.yaml` and seed again |

## Running again and changing settings

Seeding can be run any number of times. Settings changed by hand return to their intended values.
Run it again in the following cases.

- `config/platform.yaml` (subscriptions, repository, billing scope and so on) changed.
  A change to `config/settings.yaml` does not need it (the pipeline applies it). However, when the toggle `sentinel`
  changes, run it after the deployment (it puts in place or removes the setting that sends Entra ID logs to
  Sentinel; see "Start using Sentinel" below).
- What seeding creates changed (a change to `src/alzkit/seed.py`). `seed plan` shows the difference.
  It creates the new things first, then removes what is no longer needed. Run it before merging into `main`
  (because the pipeline after the merge runs on the assumption of the new permissions).

### Start using Sentinel

The toggle `sentinel` (on in `production`) creates the Sentinel workspace
([ADR-0040](../adr/ADR-0040-sentinel.en.md)). The pipeline identities cannot change tenant-wide settings, so after
the deployment a tenant administrator does the following two things.

1. Run seeding (`uv run alzkit seed apply`). It starts sending Entra ID logs to the Sentinel workspace as well.
2. In the Defender portal (`security.microsoft.com`), under "System → Settings → Microsoft Sentinel → Workspaces",
   connect the workspace `law-<root_id>-sentinel-<region>` and make it the primary workspace.
   Defender for Cloud alerts enter Sentinel incidents from here.

If step 1 is forgotten and no Entra ID logs reach the Sentinel workspace for 7 days, the portal notices (on the
security subscription) say so.

When `sentinel` is turned off again, run seeding after the deployment (to remove the Entra ID setting).
The destination workspace is removed by the deployment, so a leftover setting sends nothing and costs nothing, but it
is not left in place.

### Removing a platform subscription

Before removing a subscription from `subscriptions` in `config/platform.yaml`, delete that subscription's budget
(`budget-<root_id>-<name>`) by hand. After it is removed, the pipeline identities lose their permissions on that
subscription, so the budget cannot be deleted and apply fails
(this happened in the live environment).

```bash
az rest --method delete \
  --url "https://management.azure.com/subscriptions/<subscription ID>/providers/Microsoft.Consumption/budgets/budget-<root_id>-<name>?api-version=2024-08-01"
```

If it was already removed first, delete the budget with the same command, then rerun the failed job.

## Removing everything

Do this only when giving up the always-on part as well. Destroy the platform (management groups, policies and so on)
first ([OPS-002](OPS-002-landing-zone-lifecycle.en.md)).

1. Delete the policy assignments that protect the storage from deletion. For the state storage,
   `deny-state-storage-delete`
   ("Policies" of resource group `rg-<root_id>-control-<region>`); for the portal storage,
   `deny-portal-storage-delete` ("Policies" of resource group `rg-<root_id>-portal-<region>`).
2. On GitHub, delete the portal's App (Settings → Developer settings → GitHub Apps → the App you created → Advanced →
   Delete).
   Delete the resource groups `rg-<root_id>-portal-<region>` and `rg-<root_id>-control-<region>`.
   The identities and the role assignments to them are also removed
   (assignments left on management groups and subscriptions are shown as "Identity not found"; delete them).
   In "App registrations" in Entra ID, delete the portal's app registration (`<display name> ポータル`).
   In "Access control (IAM)" → "Roles" of the always-on part subscription, delete the role
   `<root_id>-portal-signing`.
   A deleted key vault remains as "deleted" for 7 days, and during that time it cannot be recreated with the same name
   (it can be recovered).
3. Move the platform subscriptions out of `<root_id>`, then delete the management groups `<root_id>` and
   `<root_id>-canary`.
4. Return the management group settings to the defaults (tenant root management group → "Settings").
