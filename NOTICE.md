# Notices

## linkedin-skills (MIT)

- Source: https://github.com/sergebulaev/linkedin-skills
- Commit: `5fee38cb1736ff6e28d6cb2360fd04239622517f`
- Licence: `third_party/linkedin-skills/LICENSE` (copyright Sergey Bulaev)
- Used in: `hermes/skills/linkedin-comment-drafter`, `linkedin-content-planner`, `linkedin-hook-extractor`, `linkedin-interviewer`, `linkedin-post-audit`, `linkedin-post-writer`, `linkedin-repurposer`

Changes:

- The `references/` files are copied unchanged at that commit. Each skill has its own copy, so it works on its own after sync.
- The `SKILL.md` files are changed: steps that post, repost, react or make images are removed; Apify and connector steps are replaced by asking the person to paste the post text; links to files that are not included now point to files that are; references to publishing tools are removed.
- The Medium channel now depends on a setting, not on a named person.

## Optional skill packs (installed by `scripts/install_skills.py`)

The install script downloads these at the commits it pins. They are not copied into this repository.

- `vinay-v-7/unslop-skill` at `v3.0.0` (MIT). Used by the assistant for the polish pass.
- `vinay-v-7/design-studio-skill` at `v2.1.0` (mixed: MIT, plus Apache 2.0 for vendored parts; see its LICENSE and NOTICE.md).
- `vinay-v-7/code-review-skill` at `v2.0.0` (MIT). Installs as `thermo-review`.

## Optional scrape tool (not copied)

- `Panniantong/Agent-Reach` (MIT). Linked as an optional scrape tool. Not copied into this repository.
