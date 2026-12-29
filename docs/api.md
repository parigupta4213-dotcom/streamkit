# StreamKit Python API Reference

## `parse_ingest(url: str)`

Parse and validate an RTMP, RTMPS, SRT, or SRTLA ingest URL.

The function returns an `Ingest` object containing the parsed scheme, host, port, target, mode, and latency.

**Note:** This function validates the URL offline. It does not establish a network connection.

### Supported schemes and default ports

| Scheme | Default port |
|---|---:|
| `rtmp` | 1935 |
| `rtmps` | 443 |
| `srt` | 6000 |
| `srtla` | 5000 |

### Parameters

- `url` (`str`): The ingest URL to parse.

### Returns

An `Ingest` object with these attributes:

- `scheme`: The normalized URL scheme.
- `host`: The hostname.
- `port`: The explicit port or scheme default.
- `target`: The RTMP app/stream-key path, or the SRT/SRTLA `streamid` value.
- `mode`: The SRT mode (`caller`, `listener`, or `rendezvous`); defaults to `caller` for SRT/SRTLA.
- `latency_ms`: The latency in milliseconds, or `None` if not supplied.

The returned object also provides `to_dict()` to convert its values into a dictionary.

### Runnable example

```python
from streamkit.ingest import parse_ingest

ingest = parse_ingest("rtmp://live.example.com/app/key")

print(ingest.to_dict())
```

Expected output:

```python
{
    'scheme': 'rtmp',
    'host': 'live.example.com',
    'port': 1935,
    'target': 'app/key',
    'mode': None,
    'latency_ms': None
}
```

### SRT example

```python
from streamkit.ingest import parse_ingest

ingest = parse_ingest(
    "srt://gw.example.com:6000?streamid=publish/live&latency=150&mode=listener"
)

print(ingest.mode)
print(ingest.latency_ms)
```

Expected output:

```text
listener
150
```

### Invalid input example

Unsupported schemes raise `ValueError`.

```python
from streamkit.ingest import parse_ingest

try:
    parse_ingest("http://example.com/app/key")
except ValueError as error:
    print(error)
```

Expected output:

```text
unsupported ingest scheme: http
```

### Validation errors

`parse_ingest()` raises `ValueError` for:

- Empty or non-string input.
- Unsupported URL schemes.
- Missing hostname.
- Non-numeric ports or ports outside the range `1–65535`.
- RTMP/RTMPS URLs without an app/stream-key path.
- Invalid SRT modes.
- Latency values that are not whole numbers.

