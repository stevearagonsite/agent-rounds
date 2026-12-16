---
adapter: linear
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach]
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

- `team` — team key (for example `ENG`); used to resolve state ids.

## Operations (GraphQL)

```sh
gql() { curl -sS https://api.linear.app/graphql -H "Content-Type: application/json" \
  -H "Authorization: $LINEAR_API_KEY" --data "@$1"; }   # $1 = request JSON file
```

Write each request (query + variables) to a JSON file with your file tool
and pass its path; text such as a comment body only ever travels as a
GraphQL variable inside that file. Lists are paginated (`first`, `after`,
`pageInfo{hasNextPage endCursor}`): follow every page.

- **list_mine(states)**
  `{"query":"query($s:[String!]){viewer{assignedIssues(filter:{state:{name:{in:$s}}}){nodes{identifier title url state{name} labels{nodes{name}}}}}}","variables":{"s":["Todo"]}}`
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
