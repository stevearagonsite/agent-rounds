---
adapter: trello
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach, whoami]
whoami_cmd: printf 'header = "Authorization: OAuth oauth_consumer_key=\\"%s\\", oauth_token=\\"%s\\""\n' "$TRELLO_API_KEY" "$TRELLO_TOKEN" | curl -sS --fail-with-body -K - "https://api.trello.com/1/members/me?fields=username"
---

# Trello (REST API)

## Credentials

- `TRELLO_API_KEY` and `TRELLO_TOKEN` — from the Power-Up admin page.

```sh
trello_auth() { printf 'header = "Authorization: OAuth oauth_consumer_key=\\"%s\\", oauth_token=\\"%s\\""\n' \
  "$TRELLO_API_KEY" "$TRELLO_TOKEN"; }   # read by -K - on stdin: never in the URL, ps or proxy logs
trello() { trello_auth | curl -sS --fail-with-body -K - "https://api.trello.com/1/$1?$2" "${@:3}"; }
```

(`${@:3}` is bash; under plain `sh` call `curl` directly.) Text goes from a
file: `--data-urlencode "text@comment.txt"`, never inside the shell line.
Query values with spaces or `&` (label names) are URL-encoded.

## refs

- `board` — board id.
- one entry per state name in `tracker.states` (and per alias) with the
  list id, for example `"list:In Progress": "<list id>"`.

## Keys

Card short links; set `tracker.key_pattern` to `^[A-Za-z0-9]{8}$`.

## Identity

`members/me` is the owner of `TRELLO_TOKEN`. A card can have several
members and shows up for each of them: the contract's rule applies.

## States

Lists are the states. Every list a card can be in needs a `list:<name>`
ref; a card in a list with no ref has an unknown state (the core stops and
asks for an alias). A board without a blocked list: `blocked: null`.
`get` returns `idList`: map it back to the state name through the refs.

## Operations

- **list_mine(states)** — `trello members/me/cards "filter=open&fields=name,shortLink,idList,labels,shortUrl"`
  (one call, not paginated), keep cards whose `idList` is one of the refs
  for the requested states.
- **get(key)** — `trello cards/<key> "fields=name,desc,idList,labels,shortUrl&actions=commentCard&actions_limit=1000&attachments=true&members=true"`.
- **set_state(key, state)** — `trello cards/<key> "idList=<list id for state>" -X PUT`.
- **comment(key, body)** — write the body to `comment.txt`, then
  `trello cards/<key>/actions/comments "" -X POST --data-urlencode "text@comment.txt"`.
- **add_label(key, label)** — find the board label
  (`trello boards/<board>/labels "fields=name"`), create it if missing
  (`trello labels "name=<label>&color=null&idBoard=<board>" -X POST`), then
  `trello cards/<key>/idLabels "value=<label id>" -X POST`.
- **link_pr(key, url)** — `trello cards/<key>/attachments "" -X POST --data-urlencode "url=<pr url>"`.
- **attach(key, path, title)** — `trello cards/<key>/attachments "name=<title>" -X POST -F "file=@<path>"`.

- **whoami** — `whoami_cmd` in the frontmatter; preflight runs it and stops the
  queue when it fails (expired or wrong credentials).

## Failures

- HTTP status decides (`--fail-with-body`): 401 invalid key or token, 404
  not found ("The requested resource was not found."), 429 rate limit,
  5xx server error. An empty JSON list with 200 is a result.
