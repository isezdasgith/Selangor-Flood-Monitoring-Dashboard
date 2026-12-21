"""Portable Google Cloud authentication helper for Google DeepMind WeatherNext 3.

Supports three zero-code handover modes (in priority order):
1. Service Account JSON via GOOGLE_APPLICATION_CREDENTIALS (unattended server / lab deployment)
2. Standard gcloud Application Default Credentials (if already signed in via gcloud CLI)
3. One-time browser sign-in via Google's official verified earthengine-api OAuth client
   (saved automatically to ~/.config/earthengine/credentials, outside git; refreshes silently
   on every future dashboard launch — no gcloud SDK or GCP project ID required).

First-time setup on a new PC:
    py services/weathernext_login.py
"""

from pathlib import Path
import os
import sys

try:
    import truststore
    truststore.inject_into_ssl()
except Exception:
    pass

SCOPES = [
    'https://www.googleapis.com/auth/earthengine',
    'https://www.googleapis.com/auth/devstorage.full_control',
]
TEST_BUCKETS = (
    'weathernext_3_0_0_statistics',
    'weathernext3_statistics_spatial',
)


def load_credentials(allow_interactive=False):
    """Return a valid google.auth Credentials object if available, else None."""
    # 1. Explicit Service Account or gcloud ADC via standard google-auth
    try:
        import google.auth
        from google.auth.transport.requests import Request
        if os.environ.get('GOOGLE_APPLICATION_CREDENTIALS') or (
            Path.home() / 'AppData' / 'Roaming' / 'gcloud' / 'application_default_credentials.json'
        ).is_file() or (
            Path.home() / '.config' / 'gcloud' / 'application_default_credentials.json'
        ).is_file():
            creds, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/devstorage.read_only'])
            if creds and not creds.valid and creds.refresh_token:
                creds.refresh(Request())
            if creds and creds.valid:
                return creds
    except Exception:
        pass

    # 2. Persistent credentials from Google's official earthengine-api OAuth client
    try:
        import ee
        from google.auth.transport.requests import Request
        creds = ee.data.get_persistent_credentials()
        if creds:
            if not creds.valid and creds.refresh_token:
                creds.refresh(Request())
            if creds.valid:
                return creds
    except Exception:
        pass

    if not allow_interactive:
        return None

    # 3. Interactive one-time browser login using Google's verified Earth Engine OAuth client
    import ee
    from google.auth.transport.requests import Request
    ee.Authenticate(auth_mode='localhost', scopes=SCOPES, force=True)
    creds = ee.data.get_persistent_credentials()
    if creds and not creds.valid and creds.refresh_token:
        creds.refresh(Request())
    return creds


def get_gcs_filesystem(allow_interactive=False):
    """Return an authenticated gcsfs.GCSFileSystem or None if not signed in."""
    creds = load_credentials(allow_interactive=allow_interactive)
    if creds is None:
        return None
    import gcsfs
    return gcsfs.GCSFileSystem(token=creds)


def main():
    force = '--relogin' in sys.argv or '--force' in sys.argv
    if force:
        cred_path = Path.home() / '.config' / 'earthengine' / 'credentials'
        if cred_path.is_file():
            cred_path.unlink(missing_ok=True)
    print('Signing in via Google official OAuth client for WeatherNext 3 (one-time browser login)...')
    print('Please choose the Google account that received the WeatherNext approval email.')
    creds = load_credentials(allow_interactive=True)
    if creds is None:
        print('ERROR: Login did not complete.')
        sys.exit(1)
    print('Saved reusable credentials locally (outside git).')

    import gcsfs
    fs = gcsfs.GCSFileSystem(token=creds)
    any_ok = False
    for bucket in TEST_BUCKETS:
        try:
            entries = fs.ls(bucket)
            print(f'OK  gs://{bucket}/ -> {len(entries)} item(s): {entries[:5]}')
            any_ok = True
        except Exception as exc:
            print(f'WARN gs://{bucket}/ -> {exc}')
    if not any_ok:
        print('\nCould not list WeatherNext 3 statistics buckets yet. Double-check you signed in with the approved email.')
        sys.exit(2)
    print('\nAll set! The dashboard will refresh this login automatically on every future launch.')


if __name__ == '__main__':
    main()
