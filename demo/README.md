# Demo page

`index.html` and `demo.js` are the demo. The server shows it at `/demo/`.

`read-along.js` is a copy of the `<read-along>` web component, version 0.1.0, taken unchanged from
`dist/read-along.js` of <https://github.com/macman321/read-along>. It is MIT licensed, copyright (c) 2026
read-along contributors; the full licence text is in `read-along.LICENSE.txt`. To update it, copy the newer
`dist/read-along.js` over it, then run `node scripts/make_fixtures.mjs` and the tests, in case the component's
word-splitting rule changed.
