# Security, consent and privacy checklist

Before real-user pilots:
- Add authentication and verify trip/contact ownership on every endpoint. The starter intentionally omits auth and is not safe to expose publicly.
- Require explicit, revocable consent before location sharing; show a persistent sharing indicator and provide a one-tap stop control.
- Encrypt transport with HTTPS/WSS and sensitive database fields at rest; restrict staff access and maintain audit trails.
- Do not expose exact location publicly. Share expiring, unguessable links with access control, not permanent public coordinates.
- Define retention/deletion windows; provide export and deletion; minimize stored GPS breadcrumbs.
- Add rate limits, request validation, replay protection, idempotency keys, abuse monitoring, and secure secrets management.
- Obtain consent from trusted contacts and comply with applicable privacy, telecom, consumer, and data-protection laws in every launch region.
- Use emergency services only through verified, authorized channels. Never imply a police alert was delivered unless the receiving authority confirms it.
