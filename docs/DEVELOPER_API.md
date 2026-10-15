# Nova Developer API

Your own scripts and apps can command Nova on your PC.

## Turn it on

1. In Nova, go to **Settings › Developer API key** and click **New key**, then **Copy**.
2. Tick **Developer API** and click **Save settings**.

The key is stored in Windows Credential Manager. Anyone who has it can command Nova like you, so keep it private.
Click **New key** at any time to replace it; the old key stops working immediately.

## Endpoints

The API is served on the same port as the phone link: `http://<pc>:8765/api/v1`.
It's reachable from this PC and from devices on the same Wi-Fi.

Every request needs the header `X-Nova-Key: <key>`.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/status` | | `{assistant, busy, provider, ready}` |
| POST | `/command` | `{"text": "...", "speak": false}` | `{"reply": "..."}`. Nova handles the text as if you typed it. |
| POST | `/speak` | `{"text": "..."}` | Nova says the text aloud. |
| POST | `/notify` | `{"text": "..."}` | Shows a Windows notification. |
| GET | `/history?limit=30` | | The recent conversation. |
| GET | `/usage` | | This month's AI cost per model. |

Error responses:
- `401`: the key is missing or wrong.
- `403`: the API is turned off.

## Python SDK

The SDK is the file `sdk/nova_sdk.py`. It only needs `requests`.

```python
from nova_sdk import Nova

nova = Nova("nova_xxx")  # from another PC: Nova("nova_xxx", "http://192.168.1.20:8765")
print(nova.ask("what's on my calendar today?"))
nova.speak("Your build finished")
nova.notify("Backup done")
```

From the command line:

```
python sdk/nova_sdk.py nova_xxx "lock my pc"
```

## Adding your own abilities

To give Nova new abilities, write an MCP server in any language and add it under **Plug-ins**.
Its tools then appear in Nova, and they ask before running.
