# Contributing

Thanks for helping! The most valuable contributions right now:

1. **Phone reports.** Model, ROM, `usb_function`, rooted or not, rotation times you see. Add a row to
   [docs/SUPPORTED_PHONES.md](docs/SUPPORTED_PHONES.md).
2. **Bug reports** with `mpf check` output, the panel's "Recent events" and `journalctl -u mobile-proxy-farm -n 50`.
   Remove serials, IPs and passwords first.
3. **Roadmap items** (see README).

## Development
```bash
python3 -m unittest discover -s tests -t .     # no phone needed: tests use a simulated phone
```
Rules: standard library only, keep functions small, every fix comes with a test.
