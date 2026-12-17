---
adapter: linear
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach, whoami]
whoami_cmd: printf 'header = "Authorization: %s"\n' "$LINEAR_API_KEY" | curl -sS --fail-with-body -K - https://api.linear.app/graphql -H "Content-Type: application/json" --data '{"query":"{ viewer { id name } }"}'
---

# Linear

Two routes; use the first one available in your environment.

1. **MCP**: Linear's MCP server (tools for listing, reading and updating
   issues, comments and attachments). Map each operation to the tool with
   that purpose.
2. **GraphQL API** with `curl`: endpoint `https://api.linear.app/graphql`,
   header `Authorization: $LINEAR_API_KEY`.

If your environment mandates another Linear client, copy this file to
`<extensions_dir>/trackers/linear.md` and replace the commands; the
project copy wins.

## Credentials

- `LINEAR_API_KEY` — personal API key (Settings → Security & access).

## refs

- `team` — team key (for example `ENG`); used to resolve state ids and to
  keep `list_mine` to this team.

## Keys

Issue identifiers, `tracker.key_pattern` `^[A-Z][A-Z0-9]+-[0-9]+$` (the
default). `issue(id:)` accepts the identifier directly.

## Identity

`viewer` is the owner of `LINEAR_API_KEY`; `assignedIssues` are the
viewer's. Linear has one assignee per issue.

## States

Workflow states are per team and named freely: put the team's names in
`tracker.states` and any extra ones (for example a QA column) in
`tracker.states.aliases`. A team without a blocked state: `blocked: null`
(the core adds the `blocked` label).

## Operations (GraphQL)

```sh
gql() { printf 'header = "Authorization: %s"\n' "$LINEAR_API_KEY" |
  curl -sS --fail-with-body -K - https://api.linear.app/graphql -H "Content-Type: application/json" \
  --data "@$1"; }   # $1 = request JSON file; the key goes on stdin (curl -K -), never in ps
```

Write each request (query + variables) to a JSON file with your file tool
and pass its path; text such as a comment body only ever travels as a
GraphQL variable inside that file. Lists are paginated (`first`, `after`,
`pageInfo{hasNextPage endCursor}`): follow every page.

- **list_mine(states)** — repeat with `"after": <endCursor>` while `hasNextPage`:
  `{"query":"query($s:[String!],$team:String!,$after:String){viewer{assignedIssues(first:50,after:$after,filter:{state:{name:{in:$s}},team:{key:{eq:$team}}}){pageInfo{hasNextPage endCursor} nodes{identifier title url state{name} labels{nodes{name}}}}}}","variables":{"s":["Todo"],"team":"ENG","after":null}}`
- **get(key)**
  `{"query":"query($id:String!){issue(id:$id){identifier title description url state{name} assignee{name} labels{nodes{name}} comments{nodes{body createdAt user{name}}} attachments{nodes{title url}}}}","variables":{"id":"ENG-123"}}`
- **set_state(key, state)** — resolve the state id once per team:
  `team(id:$team){states{nodes{id name}}}`, then
  `mutation{issueUpdate(id:"ENG-123",input:{stateId:"<id>"}){success}}`.
- **comment(key, body)** — `mutation($id:String!,$body:String!){commentCreate(input:{issueId:$id,body:$body}){success}}`
  with `{"id": "ENG-123", "body": <text>}` in `variables`.
- **add_label(key, label)** — find or create the label id
  (`issueLabels(filter:{name:{eq:$n}})` / `issueLabelCreate`), then
  `issueAddLabel(id:$id, labelId:$label)`.
- **link_pr(key, url)** — `attachmentLinkURL(issueId:$id, url:$url)`. A
  branch or pull request title containing the key also links it when the
  code host integration is on.
- **attach(key, path, title)** — `fileUpload` returns an upload URL;
  `PUT` the file there, then `attachmentCreate(input:{issueId, url, title})`.

- **whoami** — `whoami_cmd` in the frontmatter; preflight runs it and stops the
  queue when it fails (expired or wrong credentials).

## Failures

- `curl --fail-with-body` turns HTTP errors (401, 5xx) into a non-zero exit.
- GraphQL errors come with HTTP 200: an answer with `errors` is an error,
  never an empty result, even if `data` is present.
- Not found: `errors` says the entity was not found (or `data.issue` is
  `null`).
- Rate limit: HTTP 429 with an error whose `extensions.code` is
  `RATELIMITED`; wait the seconds in `Retry-After`, then retry per the
  contract.
- Writes answer `success: false` on failure: treat it as an error.
