# Legacy Static API Snapshots (`api/`)

> **Status: Deprecated / No longer updated**
>
> Live plugin polling and the GitHub Pages site now use **`trmnl-proxy-gateway`**:
>
> ```text
> https://api.trmnl.us/kfp/v1/quote?theme={{ theme }}&tz={{ trmnl.user.utc_offset }}
> ```

## Historical Context

Previously, this directory hosted pre-generated daily quote JSON files (`random-quote-*.json`, one per theme plus `all`) served via GitHub Pages. A scheduled GitHub Actions workflow (`update-random-quote.yml`) ran `generate_random_quote.py` daily at 6:00 AM UTC and committed the updated files back to `main`.

## Why These Files Are Still Here

These snapshots are frozen as of the migration to `trmnl-proxy-gateway` (see [#42](https://github.com/hossain-khan/trmnl-kung-fu-panda-quotes/issues/42)) and are retained for:

1. **Test & preview fixtures**: Used by `tests/plugin_spec.rb` and `generate_previews.py`.
2. **Graceful fallback**: Ensures any older plugin/recipe instances still pointing to the legacy GitHub Pages URLs continue to receive valid JSON instead of 404s.
