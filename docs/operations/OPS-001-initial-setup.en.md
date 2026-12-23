---
id: OPS-001
title: Initial setup procedure
status: approved
updated: 2026-12-24
source_hash: "f8924361e0f5"
---

# Initial setup procedure

How to create the portal and the base of the pipelines (the always-on part) in a tenant that has nothing yet. It is done once, at the beginning.
What is created and its design are in [DES-002](../design/DES-002-control-plane.en.md). Why it is done on screens is in
[ADR-0050](../adr/ADR-0050-setup-from-a-button.en.md).

There are two ways. What gets built is the same.

| Way | When it fits |
|:--|:--|
| **On screens** (1 to 5 below) | The first setup. No local tools are needed |
| With commands ("With commands" further down) | When the screens cannot be used, and for running it again after a settings change |

## What you need

| What is needed | How to check |
|:--|:--|
| A Global Administrator account | "Roles & admins" in the Entra admin center |
| Four active subscriptions (next section) | "Subscriptions" in the Azure portal |
| Owner of one of them (the setup app is placed there) | "Access control (IAM)" of the subscription → "Check access" |
| A GitHub account (an owner of the organization, if the repository belongs to an organization) | |

### Number of subscriptions

At least four (portal and pipelines, management, connectivity, security). One for identity (domain controllers and other identity infrastructure)
is not needed if there is nothing to put there.

A billing account has a limit on how many subscriptions it can hold (it differs by agreement type. In the Microsoft Customer Agreement
environment where this platform was verified, the limit was reached at five). Once it is reached, vending cannot create new subscriptions
(`SubscriptionCountReachedLimit`). In that case, vend to existing subscriptions, or ask Azure support to raise the limit.

## On screens

### 1. Press the button

Press "Deploy to Azure" in the [README](../../README.md#getting-started). The custom deployment page of Azure opens.

1. Sign in with the Global Administrator account.
2. Choose a subscription (any will do; what is placed there is deleted later) and a region. Leave the other fields as they are.
3. Press "Review + create" → "Create". It takes about 3 minutes.
4. When it is done, open "Outputs" and open the value of `url` in the browser. The setup app appears
   (it may not open for the first minute or two).

### 2. Sign in

Press "Sign in to Azure". Only the person who pressed "Create" in step 1 can use the app. The first time, you are asked to consent to the permissions the app uses.
They are the following, which seeding and cleaning up need. The app is deleted in step 5, so they do not stay.

| Permission | Used for |
|:--|:--|
| Access Azure as you | Creating the management groups, identities, role assignments and the place for the portal |
| Manage app registrations, grant app permissions and consent | Creating the app for signing in to the portal, and giving the CI identities their Microsoft Graph permissions |
| Change the authorization policy of the tenant | Keeping users from freely creating groups and app registrations |
| Delete agent identities and their blueprints | Deleting the identities that the agents of the portal have in Entra ID, when everything is deleted |

### 3. Connect a repository

1. Press "Create the repository on GitHub" and create your own repository. On GitHub's free plan, choose Public
   (protecting `main` and approvals before a deployment need a paid plan in a private repository). In a public repository, anyone can read the configuration files.
2. Press "Create the GitHub App". On GitHub, check the name and press "Create GitHub App". For a repository of an organization, enter the name of the organization first.
3. Press "Install on GitHub". Choose "Only select repositories", select only the repository you created and press "Install".
4. Back in the app, check the name of the repository and press "Use …".

The private key of the App stays in the memory of the setup app and is imported into the key vault during the run. It never appears on a screen or in a file.

### 4. Choose the settings and run

Choose the role of each subscription, the regions, the contacts, the budgets and the names. The primary region and the name prefix cannot be changed later.
Everything else can be changed later on the Admin page of the portal.

Press "Check and continue". If there is a mistake, it is shown at the field. If not, press "Run". The app then does the following on its own.

| Step | What it does |
|:--|:--|
| Get the permissions for the work | Makes you Owner at the very top scope of the tenant, only for the duration of the work |
| Create the always-on part | Seeding (the same as the command `alzkit seed apply`) |
| Store the GitHub App key in the key vault | After this, the app no longer uses the key in its memory |
| Remove the permissions for the work | Removes what was granted. Permissions that you already had are not removed |
| Write the settings to the repository | Puts the settings you chose and the result of seeding into `main` in one commit. If `main` is already protected, a button to create the pull request appears. Create it, and merge it once the check passes |
| Create the portal with the pipelines | Waits until the workflows "Landing zone" and "Portal" finish |
| Check that the portal responds | |

It takes about an hour in total. It continues even if you close the page. If it stops, the reason and the fix are shown; fix it and press "Retry". It continues from where it stopped.
If a setting is the cause, press "Change the settings". What you chose is still there.

### 5. Open the portal and delete the setup app

1. Press "Open the portal". The person who did the setup is the first platform administrator.
2. Return to the setup page and press "Delete the setup app". The resource group `rg-alz-setup` and the app registration for signing in are deleted.
   If you closed the page before that, delete the resource group `rg-alz-setup` and the app registration "Azure Landing Zones setup" by hand.
3. Protect `main` from the Admin page of the portal (next section). Then deploy the platform ([OPS-002](OPS-002-landing-zone-lifecycle.en.md)).

### Protect `main`

The same guidance appears in the initial setup on the Admin page of the portal.

1. Save `.github/rulesets/main.json` of the repository to your computer.
2. On GitHub, open Settings → Rules → Rulesets of the repository, choose "New ruleset" → "Import a ruleset",
   select the file you saved and press "Create".
3. Return to the portal and press "Check again". "The initial setup is complete" appears.

With `main` protected, getting a change into `main` requires a pull request and a passing check `Static checks`.
The check that limits changes made by the portal to landing zone definitions only works when this is in place
(10.5 of [DES-007](../design/DES-007-portal.en.md)). The portal is not given the permission to change this setting.

### Set reviewers on the GitHub environments (optional)

If you set the platform administrators as "Required reviewers" on the environments for apply (all except `plan`) under Settings → Environments
of the repository, an approval on GitHub is needed before each apply. The pipelines also work without it.

There is no need to restrict the branches that can use the identities that change Azure. The identities themselves only trust the apply jobs
that run the content of `main` (chapter 4 of [DES-002](../design/DES-002-control-plane.en.md)).

## With commands

You need `uv`, the Azure CLI and Owner of the tenant root (`/`) (a Global Administrator can turn on "Access management for Azure resources" under
"Properties" in Entra ID and assign it to themselves. Remove it when seeding is done).

### Write the settings

Copy this repository from the template and change two files to your own values.

| File | What to write | How to change it later |
|:--|:--|:--|
| `config/platform.yaml` | The top management group, the tenant, the subscriptions for the platform and the always-on part, the repository, whether new subscriptions can be created | Change it with a pull request and run seeding again |
| `config/settings.yaml` | Regions and address spaces, address reservations, budgets, contacts, notifications, common tags, the composition of the platform (profile and toggles) | "Admin" → "Platform settings" and "Composition of the platform" in the portal (becomes a request). A pull request also works |

Delete what belongs to the original environment (on screens, the setup app does this).

- `config/seed.yaml` (the result of seeding the original environment. Seeding writes it again)
- The landing zone definitions in `config/landing-zones/` (subscriptions of the original environment)
- The team definitions in `config/teams/` (people of the original environment, and app registrations that trust the original repository)

If you do not use a subscription for identity, leave out `subscriptions` in `config/platform.yaml`, `budgets` in `config/settings.yaml` and
`subscriptions: [identity]` in `config/management-groups.yaml` for it.

The primary region (`role: primary`) cannot be changed after seeding (validation refuses settings that differ from what `config/seed.yaml` records).

### Run seeding

```bash
az login --tenant <tenant ID>
```

```bash
uv run alzkit validate --strict
```

```bash
uv run alzkit seed plan
```

```bash
uv run alzkit seed apply
```

`seed plan` only reads, and lists what will be created, changed and deleted. `seed apply` takes a few minutes.
If it fails halfway, fix the cause and run it again. What is already there stays as it is.

- Platform subscriptions outside the management group hierarchy are moved directly under the top management group (`root_id`).
  Those already inside the hierarchy are not moved.
- If the MCSB assignment that Defender for Cloud places automatically (`SecurityCenterBuiltIn`) is still on a platform subscription,
  it is deleted ([ADR-0016](../adr/ADR-0016-defender-for-cloud.en.md)).
- What is shown as "every run" (registering resource providers on the top management group) is requested every time, because there is no way
  to read the registration state. Requesting it repeatedly gives the same result.
- The app registration for signing in to the portal gets tenant-wide consent for the permissions that signing in needs
  (`openid`, `profile`, `email`) (chapter 12 of [DES-007](../design/DES-007-portal.en.md)).
- To create new subscriptions through vending, pass the billing scope once, the first time, with `--billing-scope <ID>`
  ([OPS-004](OPS-004-vending.en.md)).

### Commit the result and run the pipelines

`config/seed.yaml` is written. It holds IDs, a host name and the region of the always-on part. None of them are secret.
Open a pull request with it and the settings, and merge it into `main`.

The merge starts the workflows "Landing zone" and "Portal". The `bootstrap` stack creates the places for the state of the other stacks and
the role assignments, and the portal is deployed. The stacks of the platform are only planned until the platform is deployed; nothing is created.
The URL of the portal is `portal_hostname` in `config/seed.yaml` (`uv run alzkit ci portal-url` also shows it).

### Create the GitHub App

The portal acts as a GitHub App to turn requests into pull requests and to start deploying and destroying the platform (7.1 of [DES-007](../design/DES-007-portal.en.md)).

1. Open the portal. The person who ran seeding is the first platform administrator. Also sign in to GitHub as the owner of the repository
   (an owner of the organization for a repository of an organization. Set `github.owner_type` in `config/platform.yaml` to `Organization` first).
2. "Admin" in the menu → "Create an App on GitHub". On GitHub, check the name and press "Create GitHub App".
   You return to the portal, which says "The GitHub App was created".
3. "Install it on GitHub". On GitHub, choose "Only select repositories", select only this repository and press "Install".
4. Do "Protect `main`" above. With the GitHub CLI, the following command run by an administrator of the repository does the same.

   ```bash
   gh api -X POST repos/<owner>/<repository>/rulesets --input .github/rulesets/main.json
   ```

## What to rewrite when you publish the repository

The following links point to the original repository and environment. They do not affect how anything works.

- `README.md` and `README.ja.md` (the CI badge, the button under "Getting started")
- `SECURITY.md`, `SECURITY.ja.md`, `.github/ISSUE_TEMPLATE/config.yml` (where to report vulnerabilities)
- `REPOSITORY` in `portal/src/pages/Intro.tsx` (the link from the introduction page to the repository. `tests/unit/test_intro.py` has the same value)

To run the sample app (`samples/`), change the application ID in `samples/sales-portal/app.yaml` to that of the app
created in your environment ([samples/README.md](../../samples/README.md)).

## Check

If the Admin page of the portal says "The initial setup is complete", it worked. To check in detail with commands:

```bash
uv run alzkit seed plan                                   # changes needed: 0
uv run pytest --live tests/spec/test_tenant.py tests/spec/test_bootstrap.py
```

## When things go wrong

| What happens | Cause and fix |
|:--|:--|
| The setup app says "This account cannot use the app" | It is not the account that pressed "Create" on the Azure page. Sign in with that account |
| The run of the setup app stops at "Get the permissions for the work" | You are not a Global Administrator, or preparing management groups takes time. Check your role in Entra ID, wait a little and press "Retry" |
| The setup app starts over from signing in | The app restarted. Tokens and the key are kept only in memory, so sign in and create the GitHub App again. You can delete the earlier App on GitHub. What already exists in Azure is used as it is. Permissions granted only for the work are removed at the end of the continued work, even if they were left behind |
| The setup app says "The permissions at the top of the tenant … are still there" | Press "Retry", and they are removed at the end. If you do not continue, remove them by hand: in the Azure portal, set "Access management for Azure resources" under "Properties" of Entra ID to "Yes" and reopen the portal; in "Access control (IAM)" of the management group "Tenant Root Group", delete your own "Owner" (scope `/`); finally set "Access management for Azure resources" back to "No" |
| The setup app says "You cannot assign roles in the billing scope you chose" | You are not its owner. With "Change the settings", choose a billing scope that you own, or "Do not use this". Its owner can grant the role later with a command (`uv run alzkit seed apply --billing-scope <ID>`) |
| Many jobs are "skipped" in a repository that was just copied | This is normal. While the settings are not its own yet, the jobs that connect to Azure are skipped |
| "Administration" shows "The initial setup state cannot be checked right now" | The portal cannot reach the key vault or GitHub. Right after the portal is deployed, wait a few minutes for the roles to take effect. If it continues, check that `bootstrap` in the "Landing zone" workflow succeeded (role assignments to the portal's identity) |
| "The GitHub App could not be created" is shown | More than one hour passed since you started, or you came back from a different screen. If the App was created in GitHub's Settings → Developer settings → GitHub Apps, delete it and start again |
| "The owner of the GitHub App differs from the owner of the repository" is shown | You were signed in to GitHub with a different account. Delete the App that was created, sign in as the owner of the repository, and start again. For an organization's repository, check `github.owner_type` |
| "The GitHub App key could not be imported into the key vault" is shown | The role `<root_id>-portal-signing` is not assigned to the portal's identity, or has not taken effect yet. Delete the App that was created, wait a few minutes, and start again |
| GitHub says "Name is already in use" | An App with the same name exists somewhere on GitHub. Change the name on the GitHub screen and create it (any name works) |
| "The App cannot be found on GitHub" is shown | The App was deleted on the GitHub side. Do "Create the GitHub App" above from the beginning. The key is replaced with a new one |
| Installed, but still at step 2 | This repository is not included in the installation. Add the repository in GitHub's Settings → Applications → the App you created → Configure |
| Imported the ruleset, but still "main is not protected" | Check that the ruleset is "Active" and that its target is the default branch. The check name is `Static checks` (the job name in `.github/workflows/ci.yaml`). Branch protection in the old style (the Branches screen) does not count |
| An apply job fails with `AADSTS7002131` | The identities that can change Azure only trust the jobs of `terraform.yaml` on `main`. Check that it was not started from a branch and that the workflow file name was not changed. If the repository's name or owner changed, fix `config/platform.yaml` and seed again |

## Running again and changing settings

Seeding can be run any number of times. Settings changed by hand go back to what they should be.
Run it again in these cases.

- You changed `config/platform.yaml` (subscriptions, repository, whether new subscriptions can be created, and so on).
  It is not needed for changes to `config/settings.yaml` (the pipeline applies them).
- What seeding creates changed (a change to `src/alzkit/seed.py`). `seed plan` shows the difference.
  New things are created before unneeded ones are deleted. Run it before merging into `main`
  (the pipeline after the merge assumes the new permissions).

### Start using Sentinel

The toggle `sentinel` (on in `production`) creates a workspace for Sentinel, and the Entra ID logs are sent there too
([ADR-0040](../adr/ADR-0040-sentinel.en.md)). After the deployment, an administrator of the tenant opens "System → Settings → Microsoft Sentinel → Workspaces"
in the Defender portal (`security.microsoft.com`), connects the workspace `law-<root_id>-sentinel-<region>` and makes it the primary workspace.
Alerts of Defender for Cloud then become incidents in Sentinel. There is no API for this, so it is the only step done by hand.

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

## Delete everything

Only when you stop using it. First, destroy the platform with "Admin" → "Destroy the platform" in the portal, with "Also delete what normally stays" selected
([OPS-002](OPS-002-landing-zone-lifecycle.en.md)).

### On screens

1. Press "Deploy to Azure" in the [README](../../README.md#getting-started) and place the setup app (the same as 1 under "On screens").
2. After you sign in, "This tenant already has a portal" appears. Press "Delete everything".
3. Check what is deleted and what stays, type the name prefix (`root_id`) and press "Start deleting everything". It takes about 30 minutes.
   If the platform is still there, nothing is deleted and you are told so. If the log archive or other parts are left, their names are shown before you start.
4. When it is done, press "Delete the setup app".
5. On GitHub, delete the App of the portal (Settings → Developer settings → GitHub Apps → your App → Advanced → Delete).
   Delete the repository too if you do not need it. If you keep it, turn off Actions (the daily run would keep failing).

### With commands

Sign in as Owner of the tenant root (`/`) and run the following. Without `--confirm` it only lists what would be deleted and deletes nothing.
It refuses while parts of the platform (such as the log archive) are left. To leave behind what cannot be deleted, such as a locked log archive, add `--leave`.

```bash
uv run alzkit seed remove
```

```bash
uv run alzkit seed remove --confirm <root_id>
```

### What is deleted and what stays

| Deleted | Stays |
|:--|:--|
| The top management groups (`<root_id>`, `<root_id>-canary`) and the settings of management groups (kept if the place for new subscriptions points to another management group) | The subscriptions themselves (they move to the top of the tenant) and the resource provider registrations |
| The resource groups of the portal, the storage for state and the CI identities | The key vault (it stays "deleted" for 7 days. During that time the same name cannot be created again. It can be recovered) |
| Role assignments given to the CI identities and the portal, custom roles, the billing role | The default user permissions of the tenant (the original values are unknown, so they are not put back) |
| The app registration for signing in to the portal, the identities of the agents in Entra ID and their blueprints, the budget of the always-on part | `NetworkWatcherRG` (created by Azure automatically. It costs nothing) |
| | The repository and the App on GitHub |
