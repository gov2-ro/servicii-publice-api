# Platforms: profile summary

Run on 2026-12-05/06 with `scripts/platforms.py profile --all-unprofiled` (Periplus, polite mode, `--no-slow`, no login).
Register: 110 hosts (93 `cnsp`, 17 `manual`). Every host has a `profile_status`. Data: `data/platforms.csv`, `data/platforms/<host>.json`.

## Status classes

| profile_status | Hosts | Meaning | Examples |
|---|---|---|---|
| active | 78 | The home page answers; robots.txt allows the fetch | portal.rna.ro, cna.ro, raportare.anpm.ro, data.gov.ro, anaf.ro |
| no-dns | 11 | The name does not resolve (checked again with 1.1.1.1) | natura.anpm.ro, drpciv.ro, epay.ancpi.ro, eterra3.ancpi.ro |
| blocked | 9 | robots.txt times out or shows a challenge, or a Cloudflare challenge | ghiseul.ro, portal.just.ro, siiir.edu.ro, oradea.ro |
| offline | 9 | The host resolves but the fetch fails (transport error or HTTP 404) | cert.ro, legislatie.just.ro, pfinternet.anaf.ro, unap.ro |
| moved | 2 | The host redirects to another registered domain | cilm.ro (roaf.ro), colmil-mv.ro (unitbv.ro) |
| unknown | 1 | No usable result | librarie.umfst.ro |

Split by source: `cnsp` 93 hosts (67 active, 11 no-dns, 8 offline, 4 blocked, 2 moved, 1 unknown); `manual` 17 hosts (11 active, 5 blocked, 1 offline).

## Hosts that forbid robots or show a challenge

| Host | Status | Reason |
|---|---|---|
| ghiseul.ro | blocked | robots.txt answers with a challenge (200) |
| magazin.asro.ro | blocked | robots.txt challenge (403) |
| oradea.ro | blocked | robots.txt challenge (403) |
| portal.just.ro | blocked | Cloudflare challenge |
| 193.254.231.112, gal.rldapp.nl, lpis.apia.org.ro, sicap-prod.e-licitatie.ro, siiir.edu.ro | blocked | robots.txt timeout |

Periplus makes no fetch when robots.txt is unreadable. We did not bypass any of these.

## Ten most-linked CNSP hosts

| Host | CNSP services | Status |
|---|---|---|
| portal.rna.ro | 446 | active |
| cna.ro | 28 | active |
| raportare.anpm.ro | 25 | active |
| cnc.gov.ro | 8 | active |
| lccsms.bvl.ro | 6 | active |
| natura.anpm.ro | 6 | no-dns |
| edirect.e-guvernare.ro | 5 | active |
| unitbv.ro | 5 | active |
| impaduriripnrr.mmap.ro | 4 | active |
| uefiscdi-direct.ro | 4 | active |

## Notes

- `no-dns` and `offline` come from one run on one network. Run again before you call a host dead.
- Two ANAF hosts: `pfinternet.anaf.ro` answers HTTP 404 on its root (the SPV login lives under a path). `logincert.anaf.ro` is active.
- Opus removed 4 guessed manual hosts with no DNS record (aici.gov.ro, pias.cnas.ro, portal.onrc.ro, geoportal.ancpi.ro; 1.1.1.1 gives no answer either). Add the real hosts of these services when they are known.
