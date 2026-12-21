#!/usr/bin/env bash
# Builds the CAT Kanban board on GitHub from tickets.csv.
#
# Usage (from the repository folder):
#   bash project-management/create_board.sh Earl37/BAP
#
# Needs: the GitHub CLI signed in (gh auth login) with the "project" scope:
#   gh auth refresh -s project
#
# Creates, skipping anything that already exists:
#   - one label per epic and per deliverable (D1-D10)
#   - 12 milestones (Sprint 1-12, 3 weeks each)
#   - one issue per ticket
#   - a GitHub Project (board) named "CAT delivery board", linked to the repository,
#     holding every ticket issue
# Safe to run more than once.
set -euo pipefail
REPO="${1:?usage: $0 <owner>/<repo>}"
OWNER="${REPO%%/*}"
START="${START_DATE:-$(python3 -c 'import datetime;print(datetime.date.today())')}"  # Sprint 1 start; override with START_DATE=YYYY-MM-DD
DIR="$(cd "$(dirname "$0")" && pwd)"
TITLE="CAT delivery board"

echo "Creating epic and deliverable labels..."
for epic in Foundations Data Diagnosis Forecasting Optimisation Compliance Deployment Dashboards "Responsible AI" Segmentation Rollout; do
  gh api "repos/$REPO/labels" -f name="epic: $epic" -f color="5319e7" >/dev/null 2>&1 || true
done
for d in $(seq 1 10); do
  gh api "repos/$REPO/labels" -f name="deliverable: D$d" -f color="fbca04" >/dev/null 2>&1 || true
done

echo "Creating sprint milestones..."
declare -A MS
for s in $(seq 1 12); do
  due=$(python3 -c 'import datetime,sys
d=datetime.date.fromisoformat(sys.argv[1])+datetime.timedelta(days=int(sys.argv[2])*21-1)
print(d.isoformat()+"T23:59:59Z")' "$START" "$s")
  num=$(gh api "repos/$REPO/milestones?state=all&per_page=100" --jq ".[] | select(.title==\"Sprint $s\") | .number")
  if [ -z "$num" ]; then
    num=$(gh api "repos/$REPO/milestones" -f title="Sprint $s" -f due_on="$due" --jq .number)
  fi
  MS[$s]=$num
done

echo "Finding or creating the project board..."
PROJ=$(gh project list --owner "$OWNER" --format json --limit 100 \
       --jq ".projects[] | select(.title==\"$TITLE\") | .number" | head -n1)
if [ -z "$PROJ" ]; then
  PROJ=$(gh project create --owner "$OWNER" --title "$TITLE" --format json --jq .number)
fi
gh project link "$PROJ" --owner "$OWNER" --repo "$REPO" >/dev/null 2>&1 || true

echo "Creating issues..."
EXISTING=$(gh api "repos/$REPO/issues?state=all&per_page=100" --jq '.[] | select(.pull_request|not) | [.title, .html_url] | @tsv')
python3 -c 'import csv,sys
for r in csv.DictReader(open(sys.argv[1])): print("\t".join([r["id"],r["title"],r["epic"],r["sprint"],r["deliverable"],r["path"]]))' "$DIR/tickets.csv" |
while IFS=$'\t' read -r id title epic sprint deliv path; do
  url=$(printf '%s\n' "$EXISTING" | awk -F'\t' -v id="$id" 'index($1, id" ")==1 {print $2; exit}')
  if [ -z "$url" ]; then
    body="Deliverable $deliv, Sprint $sprint. Repository path (6801 structure): \`$path\`.

Definition of Done: linked PR from feature/$id-* into develop, CI green, tests and docs updated, fairness check for model changes.

See [docs/agile-methodology.md](https://github.com/$REPO/blob/HEAD/docs/agile-methodology.md)."
    url=$(gh api "repos/$REPO/issues" -f title="$id $title" -f body="$body" \
          -F milestone="${MS[$sprint]}" -f "labels[]=epic: $epic" -f "labels[]=deliverable: $deliv" --jq .html_url)
  fi
  gh project item-add "$PROJ" --owner "$OWNER" --url "$url" >/dev/null 2>&1 || true
  echo "  $id -> $url"
done

PURL=$(gh project view "$PROJ" --owner "$OWNER" --format json --jq .url)
echo
echo "Done. Board: $PURL"
echo "Open it, switch the view to Board layout, and set the Status columns to:"
echo "  Backlog | Sprint to do | In progress (WIP 3) | In review (WIP 2) | Done"
