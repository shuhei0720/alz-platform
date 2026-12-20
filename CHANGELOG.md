# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are dates (`vYYYY.MM.DD`), because
`main` is what is deployed and a tag only marks a point people can refer to (see [MAINTAINING.md](MAINTAINING.md)).

## [Unreleased]

First public version. No version has been tagged yet.

### Added

- Management group hierarchy, Azure Landing Zones policies (with guardrails enforced), and a canary
  hierarchy that every change passes first.
- Log platform (Log Analytics, Entra ID logs, archive to immutable storage), Defender for Cloud.
- Network with Azure Virtual Network Manager and IPAM, hub per region, Private DNS; Firewall, Bastion,
  gateways, DNS Private Resolver and DDoS Protection in the `production` profile.
- Subscription vending from YAML, with teams, app registrations and accounts in Entra ID.
- Self-service portal (FastAPI and React on Container Apps): requests that become pull requests,
  approvals, ledgers, dashboards for cost, security and compliance, IP address management, notifications,
  and three agents (configuration advice, questions, administrator investigation).
- `free` and `production` profiles, switchable per component; both verified on a live tenant.
- MIT license, code of conduct, security policy, contribution and maintenance guides, issue and pull
  request templates, and this changelog.

[Unreleased]: https://github.com/shuhei0720/alz-platform/commits/main
