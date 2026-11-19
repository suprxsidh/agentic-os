# Phone relay

A Cloudflare Worker with one Durable Object per paired phone. It stores sealed messages only. It checks Ed25519 signatures and never decrypts.

Run locally, no login needed: `wrangler dev --port 8787`.
Deploy (needs `wrangler login`, not done yet): `wrangler deploy`.

Limits: 500 messages per mailbox, 7 days, pairing token 2 minutes, one use.
