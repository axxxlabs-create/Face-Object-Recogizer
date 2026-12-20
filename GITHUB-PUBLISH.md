# Publish People Organizer to GitHub

Target repository: https://github.com/axxxlabs-create/Face-Object-Recogizer

This source-only snapshot is v1.10.11 with an additive migration hotfix
for legacy `scan_failures` tables. It excludes private photos, models,
databases, logs and downloadable installer binaries.

## Termux

Install Git and the GitHub CLI (if available from your Termux repositories):

```sh
pkg install git gh
```

Authenticate interactively on your own device:

```sh
gh auth login
gh auth setup-git
```

Extract this source ZIP, then run the following from its root:

```sh
git init -b main
git config user.name 'axxxlabs-create'
# Set an email address associated with your GitHub account (private no-reply is fine):
# git config user.email '...@users.noreply.github.com'
git add .
git status --short
git commit -m 'Add People Organizer v1.10.11 source and database migration hotfix'
git remote add origin https://github.com/axxxlabs-create/Face-Object-Recogizer.git
git push -u origin main
```

If GitHub asks to install or authorize the ChatGPT Codex connector, grant
repository access at https://github.com/apps/chatgpt-codex-connector/installations/select_target
and select **Face-Object-Recogizer**. This permission is needed for ChatGPT to
push updates through its connected GitHub tools; it does not replace normal
Git/`gh` authorization used by the commands above.

Do not force push if someone else has already committed to the repository.
