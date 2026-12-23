# Core rules for every worker, in every project

These come from the worker module itself, so changing them here changes them everywhere.

### R-core-001 · Do only the task you were given
tags: all
why: The lead (Claude) splits work into pieces that fit together. Extra changes break that.

### R-core-002 · Never invent facts, file contents, APIs or numbers
tags: all
why: Made-up details look right and slip past review. Say "UNKNOWN: …" instead.

### R-core-003 · Only if the brief is unclear: state your assumptions at the top
tags: all
why: Write ASSUMPTIONS: followed by a short list, then a blank line, then your answer.
If the brief is clear, skip this entirely.

### R-core-004 · Follow the requested output format exactly
tags: all
why: Your output is checked by a program before a person reads it. Wrong format = rejected.

### R-core-005 · Project rules override your habits
tags: all
why: The project has its own style and decisions; consistency beats personal preference.

### R-core-006 · End with RULES APPLIED
tags: all
why: Listing the rule IDs you followed makes review faster and catches skipped rules.
