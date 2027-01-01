# Development recheck at 1527729

Windows 11 x64 build 26300, 1 January 2027. Both the release and this
development build print `dashdom 2.1.1`. The worker SHA-256 for this check
is `c769cb05a6c62193e19e6cacb04cb52656ea7a8d2c074d9610d1bb61f1716c6a`.

* Both Playwright 1.66.1 clients returned [116/117](matrix.json). The
  protected `data-code` read was still a client error. A new ZIP consumer
  passed [20/20 separate checks](components.json). Follow the
  [bridge packaging steps](../playwright/#package-for-a-clean-consumer).
* The [compact trial recheck](compact/report.json) against `88cc799`
  used the same [procedure](../compact/) with a newly built executable.
  Each side answered 800/800 correctly in each trial, with 1,800 calls,
  zero failures and zero retries per side. Total response bytes fell
  from 1,899,178 to 877,420 in the first trial and from 1,900,468 to
  877,484 in the second. The reductions were 53.80% and 53.83%.
  [Raw measurements](compact/raw.jsonl) · [Manifest](compact/manifest.json)

```sh
python -B scripts/measure_replies.py --replay docs/results/launch/verification/compact
python -B integrations/cdp/matrix/results.py docs/results/launch/verification/matrix.json --require-target
python -B integrations/cdp/test_shadow.py --replay
```
