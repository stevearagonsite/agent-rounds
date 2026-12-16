---
adapter: trello
capabilities: [list_mine, get, set_state, comment, add_label, link_pr, attach]
---

# Trello (REST API)

Keys are card short links; set `tracker.key_pattern` to `^[A-Za-z0-9]{8}$`.

## Credentials

- `TRELLO_API_KEY` and `TRELLO_TOKEN` — from the Power-Up admin page.

```sh
trello() { curl -sS "https://api.trello.com/1/$1?key=$TRELLO_API_KEY&token=$TRELLO_TOKEN&$2" "${@:3}"; }
```

(`${@:3}` is bash; under plain `sh` call `curl` directly.) Text goes from a
file: `--data-urlencode "text@comment.txt"`, never inside the shell line.
Query values with spaces or `&` (label names) are URL-encoded.

## refs

- `board` — board id.
- one entry per state name in `tracker.states` with the list id, for
  example `"list:In Progress": "<list id>"`.

## Operations

- **list_mine(states)** — `trello members/me/cards "filter=open&fields=name,shortLink,idList,labels,shortUrl"`,
  keep cards whose `idList` is one of the refs for the requested states.
- **get(key)** — `trello cards/<key> "fields=name,desc,idList,labels,shortUrl&actions=commentCard&attachments=true&members=true"`.
- **set_state(key, state)** — `trello cards/<key> "idList=<list id for state>" -X PUT`.
- **comment(key, body)** — write the body to `comment.txt`, then
  `trello cards/<key>/actions/comments "" -X POST --data-urlencode "text@comment.txt"`.
- **add_label(key, label)** — find the board label
  (`trello boards/<board>/labels "fields=name"`), create it if missing
  (`trello labels "name=<label>&color=null&idBoard=<board>" -X POST`), then
  `trello cards/<key>/idLabels "value=<label id>" -X POST`.
- **link_pr(key, url)** — `trello cards/<key>/attachments "" -X POST --data-urlencode "url=<pr url>"`.
- **attach(key, path, title)** — `trello cards/<key>/attachments "name=<title>" -X POST -F "file=@<path>"`.
