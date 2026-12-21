# BAP: Cash Analytics and Treasury (CAT)

Business analytics project for bank cash demand forecasting, cash order optimisation and regulatory compliance.

## Project management

- **Agile methodology:** [docs/agile-methodology.md](docs/agile-methodology.md) sets out the Scrum approach, sprints, feedback loops, how the plan adapts, the Definition of Done, the sprint plan and the full product backlog.
- **Kanban board:** [CAT delivery board](https://github.com/Earl37/BAP/projects) (GitHub Project, one milestone per sprint, Sprint 1 to Sprint 12).
- **Board source:** [project-management/tickets.csv](project-management/tickets.csv) holds the 33 backlog tickets, and [project-management/create_board.sh](project-management/create_board.sh) builds the labels, milestones, issues and board from it.

### Rebuilding the board

With the [GitHub CLI](https://cli.github.com/) installed and signed in:

```bash
gh auth login
gh auth refresh -s project
bash project-management/create_board.sh Earl37/BAP
```

The script skips anything that already exists, so it is safe to run again. Set `START_DATE=YYYY-MM-DD` before the command to choose when Sprint 1 starts (default: today).
