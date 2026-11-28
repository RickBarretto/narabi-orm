# Repository Guidelines

## Start with a complete checkout

This guide was drafted from a workspace that exposed no Narabi source files or Git history. In a complete checkout, run `git ls-files` from the repository root to locate source modules, tests, fixtures, and assets. Read the project README and package manifest to identify entry points and locate the module that owns the behavior you plan to change. Keep related fixtures and tests in the locations used by that module.

## Build, Test, and Development

Check the commands below against the package manifest and CI configuration before using them. Use the README's setup instructions for dependencies and local development.

- `bun test` runs tests with Bun's test runner.
- `bun run build:web` runs the web build when the script is present.
- `bun run test:browser` runs the browser suite when the script is present.
- `bun run evals:smoke` runs smoke evaluations when the script is present.

## Coding Style and Testing

Match the indentation, naming, and import conventions of neighboring files. Use the formatter and linter configured in the checkout. Follow nearby test files for filename suffixes and fixture placement. For a bug fix, cover the behavior through the same entry point that exposed the bug. Run focused tests while iterating, then run the applicable CI checks. Look to the CI configuration for any coverage thresholds.

## Commits and Pull Requests

Run `git log -10 --oneline` in the complete checkout and follow the subject style used in recent commits. In the pull request, describe the behavior change and list the checks you ran. Link the related issue when one exists. Include screenshots for visible changes when they help reviewers verify the result.
