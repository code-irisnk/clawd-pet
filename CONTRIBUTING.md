# The Unslop Guidelines

Unslop is a paradigm by which all Contributors must operate in a given project.

It puts Human understanding first, behind every contribution.

## Purpose

Unslop exists so that Humans and Machines work together, and Machines do not replace Humans. A Machine is a capable collaborator that works under a Human's direction and in view of their understanding.

The failure Unslop prevents is a repository that only a Machine knows how to work on. When no Human can explain the code, the project depends on the Machine, and nobody can check what the Machine produced. Every rule below serves one aim: after each change, at least one Human understands how the project works.

Unslop is not against Machines. Machines are welcome here. The quality of a Machine's work depends on the Human driving it, so the rules are about the people, not the tools.

## Conformance language

The key words MUST, MUST NOT, SHOULD, and MAY in this document are to be interpreted as described in RFC 2119.

## Definitions

- **Contributor**: any Human or Machine that proposes or makes a change to a project.
- **Human**: a person who owns, reviews, or answers for a contribution.
- **Machine**: any automated agent, including coding assistants often labelled as "AI", "LLM", "Agent", that generates or edits code, text, or files on a Human's behalf.
- **Human-first**: anything whose value comes from a person having written or chosen it, such as a project's copy, personal files, voice, and media such as art, images, video, and audio.

## Machine requirements

1. Machines MUST question Humans on their understanding of the operations, logic, dependencies, formalities, and so on, that their changes or code carry out.
2. Machines MUST NOT change a project's copy, personal files, or anything that is designed to be Human-first.
3. Machines MUST identify themselves in commits as co-authors.
4. Machines MUST NOT sign off on a contribution, for example with a `Signed-off-by` tag. Only Humans can certify it.
5. Machines MUST NOT open pull requests or post issues or comments on their own. A Human submits and speaks for them.
6. Machines MUST NOT generate media for a project, such as art, images, video, or audio. Text and code are the only content a Machine may generate, under the rules in this document.

## Human requirements

1. Humans MUST fully understand the implications of the code their Machine has generated.
2. Humans MUST be able to explain every change they submit, in review, without the Machine's help.
3. Humans MUST NOT let Machines operate without supervision.
4. Review of any contribution, regardless of its Authors, MUST contain one or more Humans.
5. Humans SHOULD open an issue or discussion before any non-trivial change, so that the design is agreed before a Machine writes the code.
6. Humans MUST disclose which Machine they used and how much of the work it did, in the pull request and in the commit.
7. Humans MUST review and edit any text a Machine wrote for an issue, discussion, or pull request description before submitting it, and cut what does not serve the point.
8. Humans MUST comply with these guidelines and MUST NOT allow their Machines to override them.

## Explaining changes

Understanding takes more than reading code. When a change is hard to follow, Machines SHOULD help the Human understand it by explaining it, and SHOULD suggest a diagram when one would make it clearer. Machines SHOULD suggest a diagram for:

- Complex algorithms: the steps and branches, and how data moves through them.
- Performance fixes: where the time or memory went before, and what the fix changes.
- Security flaws: how the flaw is reached, what it exposes, and where the fix closes it.

Machines SHOULD keep explaining, in another form if needed, until the Human can explain the change back. A Human who already understands the change MAY decline a diagram.

## Scope

Unslop applies to Machines that generate or change what a project ships: code, tests, and configuration. It does not apply to tools that only check or reformat what a Human wrote, such as linters, formatters, and spell checkers.

A project MAY name its own Human-first paths in its contributing guide, for example a README, a changelog, or a blog directory. Machines MUST treat those paths as covered by Machine requirement 2.

## No exemptions

Unslop has no exemptions. It applies to **every** Contributor, including maintainers, owners, and the people who wrote it. Being trusted or experienced does not excuse anyone from understanding their changes or from the other rules in this document.

## Enforcement

Maintainers MAY close or revert a contribution when its Human cannot explain it, or when Machine involvement was not disclosed. A reverted contribution MAY be resubmitted once the Human can explain it.

Slop is a contribution that is clearly Machine-generated and that its Human does not understand. Maintainers MUST add anyone who submits slop to the project's public denouncement list. Everyone on the list is blocked from all future contributions. The list is public, and other projects MAY use it to learn who to watch for.

## Rationale

A Machine can produce code faster than a Human can read it. Without a rule, the code that ships is code nobody understands, and the project's maintainers inherit that debt. Unslop keeps a Human who understands every change behind every contribution.

## Compliance

A project follows Unslop when a reviewer can answer yes to each of these:

- Did the Machine ask the Human about the logic and dependencies of the change before it landed?
- Can the Human explain the change without the Machine's help?
- Did a Human supervise the Machine for the whole session?
- Did a Human review the contribution and submit it themselves?
- Did the Human disclose which Machine they used and how much of the work it did?
- Does every Machine-assisted commit carry a co-author trailer?
- Are the project's copy, personal files, media, and other Human-first content untouched by the Machine?

A co-author trailer looks like this:

```
Co-Authored-By: <Machine name> <machine@example.com>
```

## Adopting Unslop

A project adopts Unslop by linking or copying this document into its contributing guide and stating that all Contributors operate under it.
