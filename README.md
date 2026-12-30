# skills-kengjudd

**EN** — Private central repository of [Agent Skills](https://agentskills.io)
usable across multiple AI coding agents — Claude Code (primary), ZCode (Z.ai),
Codex, Cursor, opencode, Gemini CLI, Zed, Kiro, Kimi CLI, Amp, Goose — paired
with a project knowledge base in the
[OKF](https://github.com/open-knowledge-format/open-knowledge-format) format.

**TH** — คลังกลางส่วนตัวสำหรับ [Agent Skills](https://agentskills.io) ที่ใช้ได้กับ
AI coding agent หลายตัว — Claude Code (ตัวหลัก), ZCode (Z.ai), Codex, Cursor,
opencode, Gemini CLI, Zed, Kiro, Kimi CLI, Amp, Goose — พร้อมฐานความรู้ของโปรเจกต์
ในรูปแบบมาตรฐาน [OKF](https://github.com/open-knowledge-format/open-knowledge-format)

Every section below is written in English first, then Thai.
ทุกหัวข้อด้านล่างเขียนภาษาอังกฤษก่อน แล้วตามด้วยภาษาไทย

- **Agents / สำหรับ agent:** read [CLAUDE.md](CLAUDE.md) (canonical rules).
  [AGENTS.md](AGENTS.md) and [GEMINI.md](GEMINI.md) point there.
  — อ่าน [CLAUDE.md](CLAUDE.md) ซึ่งเป็นกฎฉบับหลัก ส่วน [AGENTS.md](AGENTS.md)
  และ [GEMINI.md](GEMINI.md) เป็นตัวชี้ทางมาที่ไฟล์นั้น
- **Humans / สำหรับคน:** this README — ไฟล์ README นี้

## Layout / โครงสร้างรีโป

| Path | Purpose / จุดประสงค์ |
|---|---|
| `skills/<name>/` | One skill per folder (agentskills.io spec). Every skill has its own `## Updating` command and `metadata.version`.<br>หนึ่งโฟลเดอร์ต่อหนึ่ง skill ตามสเปก agentskills.io ทุก skill มีคำสั่งอัปเดตของตัวเองในหัวข้อ `## Updating` และมี `metadata.version` |
| `knowledge/` | OKF knowledge bundle (version recorded in `knowledge/index.md`) — specs, per-agent facts, authoring playbooks, decisions.<br>ชุดความรู้รูปแบบ OKF (เวอร์ชันบันทึกไว้ใน `knowledge/index.md`) — สรุปสเปก ข้อเท็จจริงรายเครื่องมือ playbook การเขียน skill และบันทึกการตัดสินใจ |
| `scripts/` | `install.sh` (symlink into agent dirs), `update.sh` (per-skill updater), `check-spec-versions.sh` (OKF freshness), `bump-version.sh` (all four version fields at once).<br>`install.sh` (สร้าง symlink ไปยังโฟลเดอร์ skill ของแต่ละ agent), `update.sh` (อัปเดตราย skill), `check-spec-versions.sh` (ตรวจว่าสเปก OKF ยังไม่ล้าสมัย), `bump-version.sh` (ขยับเวอร์ชันทั้งสี่ฟิลด์พร้อมกัน) |
| `templates/skill-template/` | Scaffold for new skills.<br>โครงร่างตั้งต้นสำหรับสร้าง skill ใหม่ |
| `docs/` | Human design/spec documents. Not an OKF bundle and not a substitute for a `knowledge/` concept.<br>เอกสารออกแบบสำหรับคนอ่าน ไม่ใช่ OKF bundle และใช้แทนเอกสารใน `knowledge/` ไม่ได้ |
| `.claude-plugin/` | Claude Code plugin + marketplace packaging.<br>ไฟล์แพ็กเกจ plugin และ marketplace ของ Claude Code |

## Install / การติดตั้ง

**EN** — Clone the repo, then link the skills into the skill directory of the
agent you use. The repo is private, so cloning requires working git auth.

**TH** — clone รีโปนี้ แล้วสร้างลิงก์ skill ทั้งหมดไปยังโฟลเดอร์ skill ของ agent
ที่ใช้งาน รีโปนี้เป็น private การ clone จึงต้องตั้งค่า git auth ไว้เรียบร้อยก่อน

```bash
git clone git@github.com:gitkeng/skills-kengjudd.git
cd skills-kengjudd

# Link every skill into an agent's skill directory (user scope)
# ลิงก์ทุก skill เข้าโฟลเดอร์ของ agent ในระดับผู้ใช้
./scripts/install.sh --tool claude    # ~/.claude/skills
./scripts/install.sh --tool codex     # ~/.agents/skills (also cursor|opencode|gemini|zed|goose)
./scripts/install.sh --tool kimi      # ~/.config/agents/skills (also amp)
./scripts/install.sh --tool kiro      # ~/.kiro/skills
./scripts/install.sh --tool zcode     # ~/.zcode/skills
./scripts/install.sh --tool all       # all of the above / ทั้งหมดข้างต้น

# Or per project / หรือติดตั้งเฉพาะโปรเจกต์
./scripts/install.sh --tool claude --project /path/to/project
```

**EN** — Claude Code alternative (plugin marketplace):

**TH** — ทางเลือกสำหรับ Claude Code (ติดตั้งผ่าน plugin marketplace):

```text
/plugin marketplace add gitkeng/skills-kengjudd
/plugin install kengjudd@kengjudd
```

**EN** — Plugin skills are namespaced by the plugin name, so this channel
invokes the skills as `kengjudd:<skill-name>` (e.g. `/kengjudd:git-commit`).

**TH** — skill ที่ติดตั้งผ่าน plugin จะมี namespace ตามชื่อ plugin เรียกใช้เป็น
`kengjudd:<ชื่อ skill>` (เช่น `/kengjudd:git-commit`)

**EN** — Because the repo is private, the marketplace add needs working git
auth. The `owner/repo` shorthand clones over SSH by default; for HTTPS-only
setups set `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` or add it by SSH URL
(`/plugin marketplace add git@github.com:gitkeng/skills-kengjudd.git`).

**TH** — เนื่องจากรีโปเป็น private การ add marketplace ต้องมี git auth ที่ใช้งานได้
รูปแบบย่อ `owner/repo` จะ clone ผ่าน SSH เป็นค่าเริ่มต้น หากเครื่องตั้งค่าไว้เฉพาะ
HTTPS ให้กำหนด `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1` หรือระบุเป็น SSH URL แทน
(`/plugin marketplace add git@github.com:gitkeng/skills-kengjudd.git`)

## Update / การอัปเดต

**EN** — Each skill documents its own update command in its SKILL.md
`## Updating` section, for both install channels.

**TH** — ทุก skill ระบุคำสั่งอัปเดตของตัวเองไว้ในหัวข้อ `## Updating` ของ SKILL.md
ครอบคลุมช่องทางติดตั้งทั้งสองแบบ

```bash
# git clone + symlink installs / ติดตั้งแบบ clone แล้ว symlink
./scripts/update.sh <skill-name>   # one skill: fetch → compare version → show changes → pull
                                   # ทีละ skill: fetch → เทียบเวอร์ชัน → แสดงสิ่งที่เปลี่ยน → pull
./scripts/update.sh --all          # every skill / ทุก skill
```

```bash
# Claude Code plugin installs (the plugin cache has no .git)
# ติดตั้งแบบ plugin ของ Claude Code (แคชของ plugin ไม่มี .git จึงใช้ update.sh ไม่ได้)
claude plugin update kengjudd@kengjudd
```

## Creating a new skill / การสร้าง skill ใหม่

**EN** — Invoke the `creating-skills` skill from any supported agent, or read
[skills/creating-skills/SKILL.md](skills/creating-skills/SKILL.md) — it covers
naming, frontmatter, structure, registration, knowledge capture, and versioning.

**TH** — เรียกใช้ skill ชื่อ `creating-skills` จาก agent ตัวใดก็ได้ที่รองรับ หรืออ่าน
[skills/creating-skills/SKILL.md](skills/creating-skills/SKILL.md) โดยตรง —
ครอบคลุมการตั้งชื่อ frontmatter โครงสร้างไฟล์ การลงทะเบียน skill การบันทึกความรู้
และการจัดการเวอร์ชัน

## Skills / รายการ skill

| Skill | Version | Description / คำอธิบาย |
|---|---|---|
| [creating-skills](skills/creating-skills/SKILL.md) | 1.3.0 | Meta-skill: create, update, and register skills in this repo.<br>skill แม่แบบ: สร้าง อัปเดต และลงทะเบียน skill ในรีโปนี้ |
| [business-rules-extraction](skills/business-rules-extraction/SKILL.md) | 1.1.1 | Statically extract, document, and verify business rules from any codebase, with line-level evidence and a mechanical validator.<br>สกัด จัดทำเอกสาร และตรวจสอบ business rule จากโค้ดเบสใด ๆ แบบอ่านอย่างเดียว พร้อมหลักฐานระดับบรรทัดและตัวตรวจสอบอัตโนมัติ |
| [codebase-analysis](skills/codebase-analysis/SKILL.md) | 2.1.1 | Offline, evidence-backed analysis of any repo: architecture, behavior, security, tech debt, migration readiness, onboarding. Resumable.<br>วิเคราะห์รีโปแบบออฟไลน์โดยอ้างอิงหลักฐานจากโค้ด: สถาปัตยกรรม พฤติกรรม ความปลอดภัย หนี้ทางเทคนิค ความพร้อมย้ายระบบ และเอกสารรับคนเข้าทีม ทำต่อจากจุดที่ค้างไว้ได้ |
| [codebase-analysis-report](skills/codebase-analysis-report/SKILL.md) | 1.1.1 | Render a `codebase-analysis` v2 output tree into one portable, offline, accessible HTML report. Requires that skill's output as input.<br>แปลงผลลัพธ์ v2 ของ `codebase-analysis` เป็นรายงาน HTML ไฟล์เดียว เปิดออฟไลน์ได้ และรองรับการเข้าถึง ต้องใช้ผลลัพธ์ของ skill ตัวนั้นเป็นอินพุต |
| [doc2markdown](skills/doc2markdown/SKILL.md) | 1.2.1 | Convert a PDF, DOCX, XLSX, or PPTX into faithful Markdown with images and tables preserved, including Thai OCR font-corruption repair. `uv`-run scripts with inline dependencies.<br>แปลง PDF, DOCX, XLSX หรือ PPTX เป็น Markdown ที่ตรงต้นฉบับ เก็บรูปและตารางครบ พร้อมซ่อมตัวอักษรไทยที่เสียจาก OCR สคริปต์รันผ่าน `uv` มี dependencies ในตัว |
| [git-commit](skills/git-commit/SKILL.md) | 1.0.2 | Create Gitmoji + Conventional Commits messages from the whole working tree (staged + unstaged + untracked), split into one commit per concern, committed only after user approval. Guards against mid-merge state, pre-staged leakage, secrets, and hook failures.<br>สร้าง commit แบบ Gitmoji + Conventional Commits จากทุกการเปลี่ยนแปลงใน working tree แยกเป็น commit ต่อหนึ่งเรื่อง คอมมิตเฉพาะหลังผู้ใช้อนุมัติ |
| [incident-brief](skills/incident-brief/SKILL.md) | 1.0.0 | Keep one portable record of an attack on servers: sources with hashes, a level for every statement, the attack chain, what was claimed fixed, and a script-derived list of what a host audit must verify, accepted by the user. Takes the findings of an audit back in and drafts a knowledge-base record. Standard-library Python only; runs nothing on any host. Not a management report.<br>บันทึกเหตุการณ์โจมตีเครื่องแม่ข่ายเป็นชุดเดียวที่พกพาได้: แหล่งข้อมูลพร้อม hash, ระดับความน่าเชื่อถือของทุกข้อความ, ลำดับการโจมตี, สิ่งที่แจ้งว่าแก้แล้ว และรายการที่ต้องตรวจยืนยันบนเครื่องซึ่ง script คำนวณให้และผู้ใช้เป็นผู้รับ ใช้ Python มาตรฐานเท่านั้น ไม่รันอะไรบนเครื่องใด ไม่ใช่รายงานสำหรับผู้บริหาร |
| [incident-live-host-audit](skills/incident-live-host-audit/SKILL.md) | 1.1.0 | Audit one running Linux or Windows server after an attack: criteria are frozen before any evidence, a person runs a shipped read-only collector in stages under typed consent, every bundle is treated as untrusted, and each item gets a result that others can re-derive. Bash 3.2+ or Windows PowerShell 4.0+ on the host, standard-library Python on the analyst's machine. The agent runs nothing on a host; no scanning, fixing or cleaning.<br>ตรวจเครื่อง Linux หรือ Windows ที่ยังทำงานอยู่หลังโดนโจมตี: กำหนดเกณฑ์ก่อนเก็บหลักฐาน ให้คนรันตัวเก็บข้อมูลสำเร็จรูปแบบอ่านอย่างเดียวเป็นรอบ โดยเจ้าของเครื่องยินยอมทุกรอบ ถือว่าข้อมูลที่กลับมายังเชื่อไม่ได้ แล้วให้ผลรายข้อพร้อมหลักฐานที่คนอื่นตรวจซ้ำได้ agent ไม่แตะเครื่องเอง ไม่ scan ไม่แก้ ไม่ล้างเครื่อง |
| [init-project](skills/init-project/SKILL.md) | 1.5.1 | Init or set up a project for AI coding agents: interviews the user (agents, task types, stack, knowledge-base folder name, Karpathy guidelines opt-in), researches any selected agent or named technology not already covered by its bundled reference, creates an OKF knowledge base with a run record and maintenance guide, generates a canonical AGENTS.md plus per-agent adapters, validates the output with a bundled script, and runs an adaptive expert review.<br>ตั้งต้นโปรเจกต์ให้ AI coding agent ทำงานได้: สัมภาษณ์ผู้ใช้ (agent ที่ใช้ ประเภทงาน เทคโนโลยี ชื่อโฟลเดอร์ฐานความรู้ และการเปิดใช้แนวทาง Karpathy) ค้นคว้าเฉพาะส่วนที่เอกสารอ้างอิงในตัวยังไม่ครอบคลุม สร้างฐานความรู้รูปแบบ OKF สร้าง AGENTS.md ฉบับหลักพร้อมไฟล์ adapter ของแต่ละ agent แล้วรันรีวิวผู้เชี่ยวชาญแบบปรับตามงาน |
| [vmdk-forensic-collector](skills/vmdk-forensic-collector/SKILL.md) | 1.2.0 | Collect forensic evidence from VMDK images of attacked servers into a traceable evidence set (read-only hashing, full listings incl. deleted entries, sourced Windows/Linux artifact lists, coverage and structure checks, links to earlier incidents, indicators and facts to look for on other hosts), then gate deleting the image behind a scripted gate plus the user's typed confirmation. Standard-library Python only; reads NTFS, ext2/3/4 and XFS (v4/v5); FAT, btrfs and shadow-copy stores are detected, not read.<br>เก็บหลักฐานจาก VMDK ของเครื่องที่ถูกโจมตีเป็นชุดหลักฐานที่ตรวจย้อนได้ (hash แบบอ่านอย่างเดียว, รายการไฟล์ทั้งหมดรวมที่ถูกลบ, รายการ artifact ของ Windows/Linux ที่มีแหล่งอ้างอิง, ตรวจความครอบคลุมและโครงสร้าง, เชื่อมโยงกับ incident เดิม, สิ่งที่ต้องมองหาบนเครื่องอื่น) แล้วจึงยอมให้ลบ VMDK ผ่านประตูตรวจด้วยสคริปต์และข้อความยืนยันที่ผู้ใช้พิมพ์เอง ใช้ Python standard library เท่านั้น; อ่าน NTFS, ext2/3/4 และ XFS (v4/v5) ได้; FAT, btrfs และ shadow copy ตรวจพบได้แต่ยังอ่านไม่ได้ |
