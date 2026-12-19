- **Money goes through the decimal helper.** Never `parseFloat`/`Number()` a
  price, quantity, fee or rate.
- **Colors come from tokens.** No hex outside the tokens file.
- **`server-only`** at the top of any module reading `process.env` or the
  database.
- **Both shells.** A UI change lands on mobile and desktop in the same pass.
- **Migrations are generated, never hand-edited, and additive.**
- **No look of its own, no new look.** When the project defines no styling of
  its own, new UI uses the Dark Army design kit in `design/web/` (`signal.css`
  tokens and `.glass*` classes): content stays Signal, chrome becomes glass,
  tint means press this, never glass on glass. A project that has its own look
  keeps it.
