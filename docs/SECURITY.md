# Container security and release verification

This report compares the two original v1.0.0 candidate images with the patched images built on 8 December 2026. Trivy 0.77.0 scanned Docker archives with its OS package analyzer, using the same advisory database snapshot for both sets. The database was updated on 7 December 2026 at 13:03 UTC. The scan includes all severities and unfixed findings. Counts refer to package/advisory pairs. [Recorded scan findings and final package inventories](../reports/container-os-security.json) · [Trivy OS package scanning](https://trivy.dev/docs/latest/scanner/vulnerability/)

| Runtime image | OS before → after | OS packages before → after | Critical | High | Medium | Low | Unknown |
|---|---|---:|---:|---:|---:|---:|---:|
| API | Debian 13.8 → Alpine 3.24.4 | 87 → 38 | 0 → 0 | 54 → 0 | 82 → 0 | 89 → 0 | 12 → 0 |
| Dashboard | Alpine 3.24.4 → Alpine 3.24.4, slim | 71 → 21 | 0 → 0 | 13 → 0 | 11 → 0 | 9 → 0 | 0 → 0 |

## Fix availability and disposition

| Prior High findings | Packages and advisory IDs | Disposition |
|---|---|---|
| API, 7 findings | OpenSSL packages (CVE-2026-107494, CVE-2026-124709) and libzstd1 (CVE-2026-124851) | Debian listed fixed versions. The selected Python image uses Alpine OpenSSL 3.5.10-r0. The Debian libzstd1 package is absent from the resulting inventory. |
| API, 3 findings | SQLite (CVE-2026-119373, CVE-2026-119374, CVE-2026-119379) | Debian 13 continued to offer SQLite 3.46.1-7+deb13u2. Alpine 3.24 supplies patched SQLite 3.54.1-r0, verified through the running Python binding. |
| API, 44 findings | Debian util-linux packages, libacl1, ncurses/tinfo, libsystemd0/libudev1, and perl-base | The old scan listed no fixed Debian versions for these findings. The selected official Alpine Python image omits these packages. An application regression run on Alpine verifies the compatibility of the base change. |
| Dashboard, 7 findings | OpenSSL (CVE-2026-107494, CVE-2026-124709) and BusyBox packages (CVE-2026-140044) | Patched to OpenSSL 3.5.10-r0 and BusyBox 1.37.0-r32 using the Alpine 3.24 repository. |
| Dashboard, 6 findings | libxml2 (CVE-2026-11979, CVE-2026-86138, CVE-2026-86139, CVE-2026-86140, CVE-2026-86142, CVE-2026-86143) | Alpine supplies 2.13.9-r5. The official slim nginx image omits libxml2 and the unused XML modules. |

The API retains Python 3.12 and its locked Python dependencies. nginx retains the stable 1.30 series and the existing static proxy configuration. The image digests are pinned. The package upgrade in each Dockerfile pulls compatible updates from the signed Alpine 3.24 repositories, so later builds can resolve newer OS package versions. The scan inventory records the versions actually verified. [Alpine 3.24 security data](https://secdb.alpinelinux.org/v3.24/main.json) · [Debian SQLite advisory](https://security-tracker.debian.org/tracker/CVE-2026-119373)

## Remaining risk and operating limits

Trivy reported zero remaining OS package findings in either scanned image. A scan snapshot identifies known package advisories. Its scope excludes the host kernel, Ollama, cloud services, application logic, and future advisories. Python and npm dependencies were audited separately. Any rebuilt images should be rescanned against a current database.

Compose binds both HTTP listeners to loopback and uses non-root processes, read-only roots, dropped capabilities, no-new-privileges, and resource limits. SQLite is owner-only. The API restricts Host headers, request sizes, Groq usage, and workflow tools. Host networking gives the containers access to the host network namespace so they can reuse loopback Ollama. Keep this deployment single-user and local. Public exposure requires separate authentication, tenant isolation, and abuse controls. [Operations guide](OPERATIONS.md)
