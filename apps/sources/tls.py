"""TLS trust for Russian government sources.

zakupki.gov.ru is served with a certificate issued by the Russian Trusted CA
(Ministry of Digital Development). That root is absent from both the certifi
bundle and the default OS trust stores outside Russia, so an ordinary request
fails with CERTIFICATE_VERIFY_FAILED.

We solve it without touching the machine's trust store: the extra root is kept
in ``certs/`` and merged with certifi into a private bundle that only this
project's outbound requests use. Every other program on the host is unaffected,
which keeps the additional certificate authority scoped to the scraper.

Set ``SOURCE_CA_BUNDLE=`` (empty) to fall back to certifi alone.
"""
from __future__ import annotations

import logging
from pathlib import Path

import certifi
from django.conf import settings

logger = logging.getLogger("apps.sources")

_CACHE_NAME = "_combined_ca_bundle.pem"


def ca_bundle() -> str | bool:
    """Return a CA bundle path for ``requests``, or True for the default.

    The combined bundle is rebuilt whenever certifi or the extra certificate
    changes, so upgrading either dependency does not leave a stale file behind.
    """
    extra = getattr(settings, "SOURCE_CA_BUNDLE", "")
    if not extra:
        return True

    extra_path = Path(extra)
    if not extra_path.is_file():
        logger.warning("SOURCE_CA_BUNDLE points at a missing file: %s", extra)
        return True

    certifi_path = Path(certifi.where())
    cached = extra_path.parent / _CACHE_NAME

    newest_input = max(extra_path.stat().st_mtime, certifi_path.stat().st_mtime)
    if not cached.is_file() or cached.stat().st_mtime < newest_input:
        try:
            cached.write_bytes(
                certifi_path.read_bytes() + b"\n" + extra_path.read_bytes()
            )
            logger.info("Rebuilt combined CA bundle at %s", cached)
        except OSError as exc:
            logger.warning("Could not write combined CA bundle: %s", exc)
            return True

    return str(cached)
