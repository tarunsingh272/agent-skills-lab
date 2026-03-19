# Skill Authoring Principles

Use focused skills with one clear job.

Keep each skill concise:

- Prefer short bullet lists over long prose.
- State when the skill should be used.
- Include tool preferences only when they materially change behavior.
- Encode fragile procedures explicitly.
- Avoid generic filler that the base model already knows.

For Claude Code compatibility:

- Store project skills in `.claude/agents/`.
- Use YAML frontmatter with `name` and `description`.
- Keep names lowercase and hyphenated.
- If tool restrictions matter, include `tools`.

When editing a skill from traces:

- Compare a failed trace with a successful one.
- Add only the missing behavioral rule.
- Do not turn the skill into a giant checklist.
- Preserve enough freedom for the model to adapt.

