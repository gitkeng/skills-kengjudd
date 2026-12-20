# Role artifacts: judgement behind the `role-*.tsv` lists

The base lists (`windows.tsv`, `linux.tsv`) cover the operating system. What the machine was
**for** decides where the entry point, the stolen data and much of the persistence are, and that
lives in application directories no operating-system list knows. Read this after the base
reference for the platform. Source ids in parentheses are defined in `sources.md`.

## Contents

1. [How role lists differ from the base lists](#1-how-role-lists-differ-from-the-base-lists)
2. [Choosing the lists](#2-choosing-the-lists)
3. [Finding application data that no list knows](#3-finding-application-data-that-no-list-knows)
4. [IIS (`role-iis`)](#4-iis-role-iis)
5. [Domain controller and certificate authority (`role-domain-controller`)](#5-domain-controller-and-certificate-authority-role-domain-controller)
6. [SQL Server (`role-mssql`)](#6-sql-server-role-mssql)
7. [Linux web server (`role-webserver-linux`)](#7-linux-web-server-role-webserver-linux)
8. [Linux database server (`role-database-linux`)](#8-linux-database-server-role-database-linux)
9. [File-transfer server (`role-file-transfer`)](#9-file-transfer-server-role-file-transfer)
10. [Java application server (`role-java-appserver`)](#10-java-application-server-role-java-appserver)
11. [Container host (`role-container-host`)](#11-container-host-role-container-host)
12. [Scoping business data](#12-scoping-business-data)
13. [Exchange (`role-exchange`)](#13-exchange-role-exchange)
14. [Web server on Windows other than IIS (`role-webserver-windows`)](#14-web-server-on-windows-other-than-iis-role-webserver-windows)
15. [MySQL and PostgreSQL on Windows (`role-database-windows`)](#15-mysql-and-postgresql-on-windows-role-database-windows)
16. [Oracle Database (`role-oracle`)](#16-oracle-database-role-oracle)

## 1. How role lists differ from the base lists

- **Most role paths are configurable, and many rows are guesses.** A row whose `sources` holds
  `HEURISTIC` names a conventional location, not a verified one. For `role-file-transfer` and
  `role-java-appserver` nearly every row is one: no opened source lists those products' paths.
  **Discover the real paths from the listing and the collected configuration, then add explicit
  patterns.** A heuristic row that matched nothing means only that the guess was wrong.
- **A heuristic row that matched proves nothing about completeness.** `/opt/*/logs/**` finding
  one product's logs does not mean a second product under `/srv` was covered.
- `role-file-transfer`, `role-java-appserver` and `role-oracle` serve both platforms and are
  matched case-insensitively. Their volume-wide patterns (`/**/logs/**`, `/*/config/**`) are
  broad on purpose and over-collect; over-collection is acceptable, a missed transfer log is
  not.
- **`role-webserver-linux` and `role-database-linux` never match an NTFS volume**: a
  case-sensitive list is applied to Linux volumes only. Apache, nginx, PHP, MySQL and
  PostgreSQL installed on Windows have their own lists, `role-webserver-windows` and
  `role-database-windows` (sections 14 and 15).
- **Rows that match a name anywhere exist for data moved off its default path** (a second
  volume, `/data`, `/u01`): a relocated directory database, SYSVOL, SQL Server error log,
  MySQL error log and binary logs. They are all `HEURISTIC` and only work while the file or
  folder keeps its usual name. The configured path, read from the image, is still the
  authority.
- Application data very often sits on a second disk. Windows role lists are applied to every
  NTFS volume as they are. On Linux, patterns are absolute paths and each volume's mount prefix
  is added by the scripts, so record the mounts (`intake.py set --mount VOL=/data`) before
  relying on a role list; see `artifacts-linux.md` section 2.
- Overlap follows the same rule as the base lists: highest priority wins; `quarantine` if any
  matching row says so, else restricted if any says `secret=yes`; a `hash` row never overrides
  a `file` row.
- **Web shells and attacker tools are found by judgement, not by a list**, and they are live
  malware. Once identified (from the coverage check, a web-root diff, log analysis), write
  their paths to a file and extract them with
  `extract.py run --paths-file <file> --class quarantine`, so they land in `quarantine/` and
  not beside ordinary evidence.
- Triage sets in the well-known collectors leave server roles out: none of the three examined
  includes the directory database, web-server logs and configuration, or database logs by
  default (`KAPE-SANS`, `KAPE-TRIAGE`, `ACQUIRE`). The role lists are not optional extras.

## 2. Choosing the lists

Use the recognition tables in `artifacts-windows.md` §8 and `artifacts-linux.md` §8, then
confirm from what actually starts (services, units, init scripts, scheduled jobs) rather than
from what is merely installed. Apply every list that fits. If the role stated in `case.json`
disagrees with what the image shows, the image wins, and the disagreement goes in the report.

**A role list you did not apply is still checked.** Every `extract.py plan` and `run` with
`--lists` or `--window` matches the P0 rows of every shipped role list that no run has applied
to this evidence set, in the same pass over the listing, without selecting anything. For each
such list with a match it prints

```
role list role-mssql not applied: 214 live entries would match (e.g. /**/MSSQL/Log/ERRORLOG*)
```

and it writes `02_extract/unapplied-lists.json`: one key per role list that was checked, also
those without a match, each with `matches` (live entries that match any P0 row of the list)
and `rows` (`row`, `pattern`, `matches`, most matches first). Read the line as a question, not
as a verdict: a few matches of a name-anywhere row can be noise (a `.htaccess` in a
documentation folder); hundreds under an install or data directory mean the role is present
and the list belongs in `--lists`. Rows of a Windows role list are counted on NTFS volumes
only; rows of a Linux role list on Linux volumes only. Once a list has been applied it leaves
the report. Decide for every reported list: apply it, or note in the report why it does not
apply.

**The class of a file does not depend on the rule that selected it.** A file goes to
`quarantine/` when any `file` or `stream` row with `secret=quarantine` matches its path, else
to `restricted/` when any such row with `secret=yes` matches, else to `files/`. "Any row"
means: every row of the lists named in this run, of every priority, requested or not, and
every such row of the lists earlier runs applied to this evidence set. It makes no difference
whether the file was selected by a list row, by the incident-window rule, as the transaction
log of a collected hive, or by a line of a `--paths-file` (where `--class` can raise the class
and never lowers it). A role list therefore also protects files it does not itself select:
apply the lists before, or together with, `--window`.

**What a re-run does to files extracted earlier.** When a list gains a secret row (a new
release of the skill, a list you edited) or a list with secret rows is applied after the
window rule already collected the file, the next `extract.py run` with the same options finds
the file present and its class too low. It then **moves** the file to the directory of the
stricter class and rewrites its manifest row: same bytes, same SHA-256, new `class` and
`dest`, the matching row in `row`, and the note `reclassified:<old>-to-<new>`. The run prints
`moved to a stricter class N`. There is never a second copy and never a manifest row that
names a missing file: if the run is killed between the move and the manifest write, the next
run extracts that entry again in place. A raw object (`02_extract/raw/`) keeps its place and
only changes class. Nothing is ever moved to a less restrictive class: a list that loses a
secret row, or a later run with other lists, leaves `restricted/` and `quarantine/` as they
are. After a re-run that moved or added files, run `verify.py` again from the start
(`SHA256SUMS` and the structure results name destinations) and the gate after it.

## 3. Finding application data that no list knows

This is the step that the lists cannot do for you. Work from the image outward:

1. **Start from what runs.** Service definitions (SYSTEM hive `Services`), scheduled tasks,
   systemd units, init scripts, crontabs and `rc.local` name executables and working
   directories. Each one is an application root to inspect.
2. **Read the top-level directories of every volume.** Products installed by hand sit at a
   volume root, under `/opt`, `/usr/local`, `/srv`, `/home/<service account>` or
   `/Program Files`, and appear in no package database.
3. **Read configuration before data.** Configuration names the log directory, the data
   directory, the account store, the upload and temporary directories. Extract and read it
   first (`applicationHost.config`, `server.xml`, a product's top-level XML, properties or
   YAML files), then add patterns for the paths it names. Do not paste configuration values
   into reports: many are credentials.
4. **For each application root, look for the same five things:**
   - logs (access, transfer, session, audit, error, console output such as `nohup.out`);
   - configuration, including backups and previous versions kept by the product;
   - the user or account store, and anything recording sessions or tokens;
   - what the product itself schedules or runs (jobs, hooks, plugins, event scripts);
   - deployed code: archives, scripts, compiled caches, and the working copy that actually ran.
5. **Use time, not names, for the rest.** List every live file under the application root that
   was created or changed in the incident window. Then, where access times were being updated,
   list files **read** in the window; this is how an earlier round scoped which data files an
   intruder had opened (`LOCAL-EXPERIENCE`).
6. **Check deleted entries in log directories.** A cluster of deleted log names around the
   incident may be a rotation job or may be clean-up. Do not decide either way without
   evidence; feed the names into the indicator sweep (`LOCAL-EXPERIENCE`).
7. **Keep a version-control directory if one exists** in the application root. It is the
   baseline that turns "thousands of files" into "the few that differ".
8. **Write down what was left behind and why.** Size, business ownership, and personal-data
   considerations are legitimate reasons; an unrecorded omission is not.

## 4. IIS (`role-iis`)

Answers: how they got in (requests), what they planted (web shells, modules), what they changed
(sites, application pools, handlers).

- **Read `applicationHost.config` first** (`KAPE`). Each site has its own physical path and log
  directory; virtual directories and applications add more. The default-path rows
  (`/inetpub/wwwroot`, `/inetpub/logs/LogFiles`) are only where an untouched install keeps
  things (`MS-IIS-LOG`). Add a pattern for every path the configuration names.
- `/inetpub/history` keeps earlier versions of the configuration (ten by default, `MS-IIS-HIST`),
  which dates the moment a module, handler, site or pool was added. Generated per-pool
  configuration under `/inetpub/temp/appPools` revealed an attacker-created pool in an earlier
  round (`LOCAL-EXPERIENCE`).
- **Log time.** The default W3C format is UTC whatever the roll-over setting; formats `IIS` and
  `NCSA` are local time (`MS-IIS-LOG`). Read the configured format before building a timeline.
  Logs roll daily by default; every retained day is wanted, because the first probe usually
  predates the incident window.
- HTTPERR (in the base list) records requests refused by the HTTP driver before the web server
  saw them; its directory is configurable (`MS-HTTPERR`).
- **Web roots.** Code and configuration types are P0; everything is hashed for comparison with
  a known-good copy, which is the recommended detection method (`NSA-WEBSHELL`); remaining
  content is P1 and capped. The volume-wide script-extension row is a guess at catching shells
  outside the configured roots.
- `Temporary ASP.NET Files` holds compiled copies of pages that were requested, and so can prove
  a web shell ran after its source was deleted. `tempDirectory` in a `web.config` moves it
  (`MS-ASPNET-TEMP`).
- `web.config` files hold connection strings: restricted.
- Commonly missed: native modules and handlers registered in configuration (binaries elsewhere
  on disk; hash rows cover them), application-level logs written by the site's own code, and
  IIS FTP logs beside the web logs.
- **Handlers other than ASP.NET.** PHP through FastCGI, WCF services, ColdFusion and Java
  pages run under IIS too, and a web shell in one of those languages matches no ASP.NET row.
  `R-IIS-14` takes those script types anywhere on the volume (restricted: such files often
  hold database credentials). If the site is a PHP application, apply
  `role-webserver-windows` as well for `php.ini`, `.htaccess` and the web-root rows.
- Further `HEURISTIC` rows: logs of the older FTP service (`MSFTPSVC*`), failed-request
  traces (they contain request headers, so restricted), everything else in site log folders
  (binary and centralised logs, SMTP service logs), the machine-wide .NET `machine.config` and
  root `web.config` (modules and handlers registered there apply to every site), and the
  metabase of IIS 6 with its history, which is still present where the compatibility layer is
  installed.

## 5. Domain controller and certificate authority (`role-domain-controller`)

Answers: which credentials are exposed (all of them, on a domain controller), and whether policy
was used to push execution across the domain.

- Take the whole directory-database folder: database, transaction logs, checkpoint (`KAPE`).
  The configured database, log and backup paths are in the SYSTEM hive (`ACQUIRE` resolves
  them from there); the default-path row is not enough if they were moved. The database cannot
  be decrypted without the SYSTEM hive from the same image.
- A second copy of the database anywhere else on disk (matched by the volume-wide `HEURISTIC`
  row) is a strong sign that it was dumped for theft.
- Database, logs and SYSVOL are often placed on a data volume when the server is promoted.
  `R-DC-08` and `R-DC-09` take any folder named `NTDS` or `SYSVOL` on any volume
  (`HEURISTIC`), so that the transaction logs and checkpoint travel with a relocated database.
  A folder given another name is found only from the SYSTEM hive.
- `R-DC-10` takes the Netlogon debug log and the promotion and domain-join logs from
  `/Windows/debug` (`HEURISTIC`). The Netlogon log records authentication requests with the
  requesting machine's name, but only if debug logging was switched on; the existing
  `netlogon.*` row under `config` is the locator's DNS record file, a different thing.
- SYSVOL holds group policies and logon scripts (`KAPE`, `ACQUIRE`); policy files can carry
  passwords, so the tree is restricted.
- DNS and DHCP data map addresses seen in logs to hosts at the time.
- A certificate authority's database may hold archived private keys and shows certificates
  issued after the compromise; its real path is in the registry (`MS-CERTDIR`).
- This is the most sensitive material the skill handles: restricted without exception, and the
  decision to keep it at all is the user's.

## 6. SQL Server (`role-mssql`)

- The error log and the default trace sit in the instance's `Log` folder (`MS-SQL-LOG`,
  `MS-SQL-TRACE`). The trace is on by default and records configuration and schema changes.
  The path per instance is in the SOFTWARE hive (`KAPE`); instances installed elsewhere are
  caught only by `HEURISTIC` rows.
- Data files, transaction logs and backups are unsourced and P2: usually the largest files on
  the host. Keeping them is a decision for the data owner, not a default. A recent backup file
  in an odd place is a staging indicator and worth more than its size suggests.
- The time zone of the error log was not sourced; establish it from the image.
- Further `HEURISTIC` rows: `ERRORLOG*` anywhere (the `-e` startup parameter moves the error
  log out of the instance folder); audit files and extended-event sessions (`*.sqlaudit`,
  `*.xel`) wherever they were written, restricted because they can contain statement text;
  the Agent log (`SQLAGENT.*`); and the system databases `master`, `msdb` and `model` with
  their logs (P1, 2 GiB per file). The system databases are small next to user data and hold
  the logins, server-level configuration and Agent jobs, which is where persistence inside
  SQL Server lives. User databases stay P2.

## 7. Linux web server (`role-webserver-linux`)

- Log directories under `/var/log` are sourced (`UAC`); log formats and cautions come from the
  server documentation (`APACHE-LOGS`, `NGINX-LOG`). Access-log content is client-supplied and
  unescaped: treat it as hostile text. nginx can write logs already gzip-compressed.
- **No opened source gives web-root paths**, and the dead-image profiles of the main Linux
  collector exclude its web-server artifacts. Every web-root row is `HEURISTIC`. Read the
  server configuration (document roots, virtual hosts, aliases, script handlers, included
  files) and add a pattern for each root. Per-directory override files can turn an
  innocent-looking extension into an executable one.
- Optional logs exist only if configured: the forensic log module, the CGI script log
  (`APACHE-LOGS`), a web-application-firewall audit log (which contains request bodies, so
  treat it as secret). Find their paths in the configuration.
- Hash everything in each root (P0), take server-side script types (P0), cap the rest (P1).

## 8. Linux database server (`role-database-linux`)

- MySQL writes its logs to the **data directory** by default, and apart from the error log none
  is enabled by default (`MYSQL-LOGS`): an absent general or binary log is normal, not
  suspicious. The data-directory path itself is a guess; read it from the server configuration.
- PostgreSQL logs to standard error by default; with the collector enabled, files go to a `log`
  directory under the data directory with names starting `postgresql-` (`PG-LOGS`). Statement
  logging is off by default. Logged statements can contain plaintext passwords: restricted.
- Client histories (`.psql_history`, `.mysql_history`) are in the base list and are often the
  best record of what was queried or dumped.
- Dump files (`*.sql`, compressed dumps) outside the normal backup location are staging
  indicators.
- Data directories are P2 and need the data owner's decision.
- **Relocated data directories.** The default-path rows miss a data directory moved to
  `/data`, `/u01` or its own volume, which is the normal layout on a production database
  host. Three `HEURISTIC` rows match by name anywhere: `*.err` (the error log is named after
  the host), binary and relay logs under their usual base names (P1, capped), and the drop-in
  configuration directories. Read `datadir` and the log settings from the collected
  configuration and add explicit patterns; on a volume with no mount recorded these rows still
  work, the default-path rows do not.

## 9. File-transfer server (`role-file-transfer`)

Answers: which accounts logged in from where, which files were taken or planted, and whether the
transfer product itself was reconfigured.

- Sourced rows exist for one Windows FTP server product (`KAPE`); the built-in SSH server is in
  the base lists; IIS FTP is in `role-iis`. **Everything else is `HEURISTIC`**: the rows try
  conventional sub-directories (`logs`, `users`, `config`, `jobs`, `backup`) and top-level
  configuration files under `/opt/*`, a volume-root product directory, `/Program Files*/*` and
  `/ProgramData/*`. Find the product's real root as in section 3 and add exact patterns.
- Several products keep logs two or three folders below the vendor folder; `R-FT-17` and
  `R-FT-18` reach those depths under `/Program Files*` and `/ProgramData`. They stop there on
  purpose: P0 rows have no size cap, and an unbounded `logs` pattern would also take the dump
  folders of unrelated products on the same host. Deeper log folders are taken by the base
  list's `W-LOG-02` at P1. `R-FT-19` (the newer FileZilla Server data folder) and `R-FT-20`
  (a MOVEit installation: logs, configuration and web pages, including planted ones) are
  `HEURISTIC` rows for two named products.
- What to look for in any transfer product:
  - session and transfer logs, including per-session files and archived history (often tens of
    thousands of small files; count live entries only);
  - the account store, with password hashes, public keys, home-directory mappings and
    permissions: this is the list of partner credentials that must be rotated;
  - product configuration and its backups, for a before-and-after comparison;
  - **jobs, event actions and scripts defined inside the product**, which give persistence that
    no operating-system list sees;
  - statistics or session databases the product keeps;
  - console output of the server process.
- For SFTP served by the system SSH daemon, the evidence is in the authentication log and the
  daemon configuration in `/etc/ssh`. Whether per-file transfer detail was logged depends on
  that configuration; no opened source covers it, so read it from the image.
- The transferred data is business data: see section 12.
- Account stores and configuration are restricted. Do not copy their values anywhere.

## 10. Java application server (`role-java-appserver`)

- Only two things are sourced: the access-log valve defaults (directory `logs` relative to the
  server base, prefix `access_log`, dated files, rotation on; `TOMCAT-VALVE`) and the console
  log and distribution log directory (`UAC`). The server base directory and the valve settings
  must be read from the installation's own `server.xml` in the image; environment variables on
  the analysis host are irrelevant. The time zone of the access log was not sourced.
- Everything else is `HEURISTIC` and stays generic: configuration directory, deployed
  application directory and archives, per-application configuration under `WEB-INF`,
  compiled-page work directory, key stores, start scripts. Other vendors use other layouts; the
  rows will not find them. Discover the layout from what starts the server (section 3) and add
  patterns.
- **JBoss, WildFly and WebLogic layouts** have their own `HEURISTIC` rows, because the
  Tomcat-shaped rows miss them. JBoss and WildFly: `standalone/configuration` (with the
  configuration history the server keeps, which dates a change), `domain/configuration`,
  per-server logs in a directory named `log` (the catch-all log row now matches `log` as well
  as `logs`), and `server/<profile>/{conf,log}` on the older releases found on RHEL 5 and 6.
  WebLogic: `domains/<name>/config` (servers, data sources, deployments), the domain and
  per-server `security` folders, the domain start scripts, and the per-server `tmp`, `stage`
  and `upload` folders where deployed and uploaded applications are unpacked. The WebLogic
  security folders hold the key that decrypts every stored password in the configuration:
  restricted, and the passwords count as exposed.
- Deployment folders (`standalone/deployments`, `server/<profile>/deploy`) are P1 with a
  512 MiB cap per file, not P0: archives are large and every archive and class file is hashed
  anyway. The small marker files beside each archive record when it was deployed.
- Server pages are the Java form of a web shell; the row matches the extensions anywhere on the
  volume. A compiled copy in the work directory can outlive the deleted source, as on IIS.
- Applications with no source repository: the deployed archives, libraries and configuration
  **are** the only copy of the code that ran. Hash all archives and class files; keep
  configuration and scripts (`LOCAL-EXPERIENCE`).
- Console output of a hand-started server can be enormous; the row keeps the last 100 MiB and
  the manifest says so.
- Key stores and data-source configuration are restricted; keeping key material is the user's
  decision.

## 11. Container host (`role-container-host`)

- Sourced: per-container JSON logs and configuration, daemon settings, the image inventory
  (`ACQUIRE`), node-level kubelet settings (`UAC`). Container configuration includes environment
  variables, which routinely hold secrets: restricted.
- Container filesystems are layered. Storage layouts are `HEURISTIC` here; one mature toolkit
  opens Docker and Podman containers as child targets (`DISSECT-TARGETS`), which is the reliable
  route if a container's files matter. The hash rows over the storage directories record
  everything without copying it.
- The base Linux patterns that begin with `/**/` also match inside container layers, so a shell
  history or key file inside a container is collected; the path shows which layer it came from.
- The upper layer of a container (`R-CH-12`) is everything written inside it, which is where a
  compromise of the container lives. It is P1, capped at 100 MiB per file and restricted.
- Named volumes hold application data: section 12.
- Look for containers started with host mounts or elevated privileges in the collected
  configuration; they are a route from the container to the host.

## 12. Scoping business data

Role servers hold large amounts of data that belongs to the business and often to third
parties. It cannot all be kept, and what is left behind is gone.

- State a size budget and a cut order before extracting. Without one there is no stopping rule
  on a data volume of hundreds of gigabytes (`LOCAL-EXPERIENCE`).
- Scope by extension and by date window: code and configuration always; data created, changed
  or read in the incident window; a version-control directory as baseline.
- Residual risks to state in the report: data outside the window cannot be re-examined; if the
  intrusion later proves to be older than the window, the older logs are gone; anything not
  matched by a sweep keyword in unallocated space is unrecoverable.
- Whether there is a legal, contractual or data-protection obligation to retain the original
  image is a question for the user, to be answered before deletion.

## 13. Exchange (`role-exchange`)

Answers: which requests reached the server before and during the intrusion, which mailbox or
back-end they acted on, and what mail moved. An Exchange server is very often the entry point,
and the first probe usually predates the incident window, so the logs are wanted whole.

- **Apply `role-iis` as well.** Exchange is served by IIS: the IIS site logs, configuration,
  `Temporary ASP.NET Files` and the default web root (where shells have been planted under
  `aspnet_client`) are in that list, not this one (`KAPE` names those folders for the same
  purpose).
- Sourced: the two log roots, `Logging` and `TransportRoles/Logs`, below the installation
  folder, and `/ExchangeSetupLogs` (`KAPE`). The rows match any installation folder named
  `Exchange Server` on any volume. The sub-folder names in `R-EX-01` (front-end proxy, control
  panel, web services and so on) are `HEURISTIC`; whatever they miss is taken by `R-EX-03` at
  P1 with a 1 GiB cap per file.
- Message tracking and transport logs record sender, recipients and subject of every message:
  restricted, and business data in the sense of section 12.
- Web directories (`FrontEnd`, `ClientAccess`; names `HEURISTIC`) are hashed whole for
  comparison with a clean install of the same build, and their pages and configuration files
  are copied. A page that is not in the product is a finding; extract it again with
  `--paths-file ... --class quarantine`.
- `/ExchangeSetupLogs` answers "which update level was the server at, and since when".
- **Not collected by any row: mailbox databases and their transaction logs.** They are the
  largest files on the host and hold all mail; keeping them is the data owner's decision. The
  base list's `W-LOG-01` net matches transaction logs named `*.log`: check the plan before
  running and exclude or accept them deliberately.
- Log time zones were not sourced; establish them from the image.

## 14. Web server on Windows other than IIS (`role-webserver-windows`)

For Apache, nginx and PHP installed on Windows, alone or in a bundle. `role-webserver-linux`
never matches an NTFS volume, and before this list existed such a server was covered only by
the incident-window rule.

- Sourced: an access log named `access.log` anywhere, and nginx logs under its `logs` folder
  (`KAPE`); log formats and cautions as for Linux (`APACHE-LOGS`, `NGINX-LOG`). Access-log
  content is client-supplied and unescaped: treat it as hostile text.
- **Everything else is `HEURISTIC`**, because these products have no fixed install path on
  Windows: log and configuration folders below a folder whose name starts with `Apache` or
  `nginx` or is a bundle name, configuration files by name (`httpd*.conf`, `nginx.conf`,
  `php.ini`), per-directory override and password files, server-side script types anywhere,
  and conventional web-root folder names (`htdocs`, `www`, `public_html`). Read the server
  configuration for document roots, virtual hosts, log paths and the PHP upload and session
  directories, and add a pattern for each.
- Hash everything in each root (P0), take server-side script types (P0, restricted because
  they hold database credentials), cap the rest (P1). The temporary folder of a bundled
  install is where uploads and session files land.
- PHP under IIS: apply this list **and** `role-iis`.

## 15. MySQL and PostgreSQL on Windows (`role-database-windows`)

The Windows counterpart of `role-database-linux`; the same cautions apply (section 8).

- MySQL writes its logs to the data directory by default and only the error log is on by
  default (`MYSQL-LOGS`). The Windows data-directory path in `R-DBW-01` and the configuration
  file name `my.ini` are `HEURISTIC`; `R-DBW-02` takes any `*.err` on the volume for a data
  directory elsewhere. Binary logs are P1 and capped.
- PostgreSQL log files start with `postgresql-` in a `log` directory under the data directory
  when the collector is on (`PG-LOGS`); `pg_log` is the older directory name (`HEURISTIC`).
  Logged statements can contain plaintext passwords: restricted.
- `R-DBW-08` takes the per-profile client folders (`HEURISTIC`): query history and saved
  passwords and connections of the command-line and graphical clients. Often the best record
  of what was queried or dumped, and a list of credentials to rotate.
- Dump files outside the normal backup location are staging indicators (P1, capped).
- Data directories are P2 and need the data owner's decision.

## 16. Oracle Database (`role-oracle`)

Every row is `HEURISTIC`: no opened source gives Oracle paths. The rows follow the conventional
layout (a base directory, usually on its own mount such as `/u01`, with a diagnostic tree and
one or more product homes) and match those folder names anywhere, on Linux and Windows.

- Read `/etc/oratab` (in the `/etc` collection) and the inventory for the real homes, then the
  instance parameter files for the diagnostic and audit destinations, and add explicit
  patterns. On Linux, record the mount point of the Oracle volume first
  (`artifacts-linux.md` section 2).
- Alert logs (text and XML): start-up, shutdown, errors, parameter changes.
- **Listener logs record every connection request** with client host, program and user. They
  are the nearest thing to an access log and can be large; the row is P0 and uncapped.
- Operating-system audit files record privileged connections regardless of database audit
  settings. A busy host can hold a very large number of small files; count live entries
  before judging the size. Restricted.
- Network configuration (`*.ora` under `network/admin`), parameter files and password files:
  restricted. A changed listener or naming file is a persistence and redirection route.
- Not collected by any row: data files, redo and archive logs, trace files other than the
  alert log, and the audit trail kept inside the database. Those need the data owner's
  decision (section 12) and explicit patterns.
