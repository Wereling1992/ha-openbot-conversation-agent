<img src="custom_components/openbot_conversation/brand/icon@2x.png" width="128" alt="OpenBot Conversation icon">

# OpenBot Conversation

A Home Assistant custom integration that sends what you say to an OpenBot MCP agent and speaks the answer back, so you can ask OpenBot a question through any Assist satellite, Assist box or the phone app.

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/Wereling1992/ha-openbot-conversation-agent)](https://github.com/Wereling1992/ha-openbot-conversation-agent/releases)
[![License](https://img.shields.io/github/license/Wereling1992/ha-openbot-conversation-agent.svg)](LICENSE)

- **Data source:** your own OpenBot agent, over the MCP Streamable HTTP endpoint with JSON-RPC 2.0
- **Minimum Home Assistant version:** 2025.4.0
- **Runs with:** Home Assistant, set up from the UI (no YAML)

Documentation is also available in [繁體中文](README.zh-HK.md).

## Features

- **One agent, one conversation entity**: each config entry maps to one OpenBot agent, so you can add a kitchen entry and a study entry and keep them apart.
- **Answers arrive either way**: a fast answer is spoken straight away; a slow one gets a holding phrase, then the finished answer is announced on the same satellite in the background.
- **No extra servers**: the integration talks to the MCP endpoint directly, so there is no OAuth dance, no `mcp-proxy` and no separate Wyoming speech server to run.
- **Follow-up stays in context**: speaking again within five minutes continues the same OpenBot task instead of starting a new one.
- **Adjustable patience**: the grace period is 3 to 60 seconds, and the holding phrase is yours to write.
- **Read-only by design**: it answers questions and never touches your devices, because the entity has no control feature and will not turn on a light or unlock a door.
- **Key stays local**: the API key lives in the config entry only and is never written to the log.
- **Status sensor**: each entry gets a companion sensor that reports `idle`, `waiting` or `done` and exposes the last reply as an attribute, so a dashboard can show what OpenBot is doing right now.
- **Diagnostics**: download the integration diagnostics from the UI. The API key is redacted and any userinfo is stripped from the MCP URL, so the file is safe to share.
- **Busy check**: before starting work the integration asks OpenBot whether the chosen agent is busy, and says so plainly instead of queueing behind it.

## Installation

### HACS (Recommended)

1. Open **HACS** → **Integrations**
2. Click the three dots (⋮) → **Custom repositories**
3. Add the following repository and select category **Integration**:
   ```
   https://github.com/Wereling1992/ha-openbot-conversation-agent
   ```
4. Search for **OpenBot Conversation** and download it
5. Restart Home Assistant
6. Go to **Settings → Devices & Services → Add Integration** and search for **OpenBot Conversation**

### Manual Installation

1. Download the latest [Release](https://github.com/Wereling1992/ha-openbot-conversation-agent/releases)
2. Copy the `custom_components/openbot_conversation` folder into your Home Assistant `config/custom_components/` directory
3. Restart Home Assistant
4. Add the integration from the UI

## Configuration

Before you start, open OpenBot and create an **MCP access grant** under Settings → MCP access. Choose a workspace-only agent with Computer Use off, then copy the long-lived API key it gives you.

Then go to **Settings → Devices & Services → Add Integration**, search for **OpenBot Conversation**, and fill in:

| Field | Meaning |
|---|---|
| Name | Display name for this connection, for example *OpenBot Kitchen*. It also becomes the entity ID. |
| MCP URL | The OpenBot MCP address. Public endpoints need `https://` and cannot carry a query string or fragment. A local relay may use `http://127.0.0.1:<port>/mcp` or `http://localhost:<port>/mcp`. |
| API key | The bearer key from your MCP access grant. |
| Grace period (seconds) | How long to wait before saying the holding phrase. 3 to 60, default `10`. |
| Holding phrase | What to say while OpenBot is still working. Leave empty for the built-in phrase. |

Submitting the form does a real handshake and lists the agents your grant can reach, so a wrong URL or key fails straight away instead of days later:

| Result | What you see |
|---|---|
| Bad URL, such as plain http on a remote host | *Enter a public HTTPS URL without a query string or fragment.* |
| Key rejected by OpenBot | *OpenBot rejected the API key or the MCP access grant.* |
| Network or handshake failure | *Could not connect to OpenBot. Check the MCP URL and your network.* |

Pick an agent from the list. If the grant returns no agents, the flow asks for the agent ID by hand, for example `agent-01234567-89ab-cdef-0123-456789abcdef`.

To change the agent, grace period, holding phrase or fallback satellite later, open **Settings → Devices & Services → OpenBot Conversation → Configure**. Saving reloads the entry, so the change applies without a restart.

### Options

| Option | Meaning |
|---|---|
| Agent | The OpenBot agent that answers your voice requests. |
| Grace period (seconds) | Wait this long before deferring to the background. 3 to 60. |
| Holding phrase | Said when an answer takes longer than the grace period. |
| Fallback satellite | Where late answers are announced when the request carries no satellite. Empty means no fallback; with no satellite available (such as the phone app or web Assist), the request waits until the answer is complete and then replies directly. |

### Editable connection fields

The MCP URL and API key sit in the config entry itself. To change either, add the integration again with the new values and remove the old entry, which keeps your existing conversations pointing at the old key until you do.

## Usage

Pick the **OpenBot Conversation** entity as the conversation agent for your Assist pipeline, then talk to the satellite as usual. For example, ask *"Ask OpenBot what the weather is tomorrow"*.

What happens next depends on how long OpenBot takes:

- **Fast answer**: it is spoken immediately, with no holding phrase.
- **Slow answer**: Assist says the holding phrase, Home Assistant asks OpenBot for the result every 5 seconds in the background, and the finished answer is announced on the satellite that heard the question. If the request carries no satellite (for example the phone app or web Assist), nothing is deferred or announced; Home Assistant polls until the answer is complete (up to 300 seconds) and replies with it directly.
- **Waiting for you**: if OpenBot needs a person, Home Assistant says so and points you to the OpenBot chat. The background wait lasts up to one hour.

Mentioning an entity or a satellite is not needed: the integration reads the satellite from the Assist request and announces back to it.

### Continuing a conversation

Speak again within five minutes and the integration sends the message into the same OpenBot task, so follow-up questions keep their context. After five minutes, or when OpenBot reports the task as gone, a new task starts. Without a satellite, each request uses the 300-second polling budget and replies as soon as the answer arrives.

### Status sensor

Each config entry creates one sensor, for example `sensor.openbot_conversation_kitchen_status`:

| State | Meaning |
|---|---|
| `idle` | Nothing is running. This is the state after a reply and at startup. |
| `waiting` | A task is running, or Home Assistant is polling for the answer in the background. |
| `done` | The task just finished. It returns to `idle` after ten seconds. |

A failed request (connection error, rate limit, agent busy) skips `done` and goes straight back to `idle`, so the sensor only shows a state for replies that actually arrived.

The sensor also carries a `last_reply` attribute with the most recent answer, so a dashboard card can show the latest message without opening the OpenBot chat.

## Compatibility

Tested with Home Assistant 2026.2.3. The integration is compatible with any Assist pipeline that uses a Home Assistant conversation agent, including:

| Client | What the request carries | Fast answer | Slow answer |
| --- | --- | --- | --- |
| Home Assistant Voice Preview Edition | `satellite_id` of its `assist_satellite` entity | spoken directly by the device | holding phrase, then the answer is announced on the same device |
| ESPHome voice assistant | `device_id`, resolved to the `assist_satellite` entity owned by that device | spoken directly by the device | holding phrase, then the answer is announced on the same device |
| Home Assistant Companion App / web Assist | no satellite | spoken directly in the app | polled inline (up to 300 seconds), then spoken directly in the app |

Other satellites that expose an `assist_satellite` entity behave like the Voice Preview Edition. `conversation.process` callers that do not pass a satellite poll inline; set the optional fallback satellite in the options if you want slow answers announced on a speaker. The matrix is covered by `tests/test_compat_matrix.py`.

## Services

### `openbot_conversation.close_task`

Stops and closes the OpenBot task behind one config entry and forgets the local task references. Useful when a background answer is still pending and you want it to stop.

```yaml
service: openbot_conversation.close_task
data:
  entry_id: YOUR_CONFIG_ENTRY_ID
```

This closes the whole task in OpenBot, including messages a person added there, so use it when you do want the task to end.

## Automation Example

Announce an OpenBot answer on a speaker at a set time:

```yaml
automation:
  - alias: "Morning OpenBot summary"
    trigger:
      - platform: time
        at: "07:30:00"
    action:
      - service: conversation.process
        data:
          agent_id: conversation.openbot_conversation_kitchen
          text: "Summarise my day in one sentence."
        response_variable: openbot_reply
      - service: tts.speak
        target:
          entity_id: tts.home_assistant_cloud
        data:
          media_player_entity_id: media_player.kitchen_speaker
          message: "{{ openbot_reply.response.speech.plain.speech }}"
```

Ask OpenBot from an automation and keep the answer in a helper:

```yaml
automation:
  - alias: "Ask OpenBot about the train"
    trigger:
      - platform: state
        entity_id: input_button.ask_openbot
    action:
      - service: conversation.process
        data:
          agent_id: conversation.openbot_conversation_kitchen
          text: "Is the MTR line I use running normally?"
        response_variable: openbot_reply
      - service: input_text.set_value
        target:
          entity_id: input_text.openbot_last_answer
        data:
          value: "{{ openbot_reply.response.speech.plain.speech }}"
```

## Troubleshooting

- **The form says the URL is invalid**: public endpoints need `https://` and no query string or fragment. A local relay must use `127.0.0.1`, `localhost` or `::1` for plain http.
- **The form says the key is wrong**: the key is rejected or revoked. Create a new MCP access grant in OpenBot and paste the new key.
- **The form cannot connect**: check that Home Assistant can reach the URL, that the OpenBot host is awake and signed in, and that the path ends in `/mcp`.
- **"OpenBot could not be reached, check the settings" when you ask**: the key is rejected at request time, usually because it was revoked. Update the key.
- **"OpenBot is asleep or signed out"**: the OpenBot host is asleep or logged out. Wake it and try again in a few minutes.
- **"The OpenBot agent's provider is unavailable"**: the language model behind that OpenBot agent is failing. Check the agent in OpenBot.
- **A holding phrase, then silence**: the task is still running, OpenBot is waiting for a person, or a newer question replaced the background job. Check the task in the OpenBot chat.
- **The answer is spoken on the wrong speaker**: without a satellite in the request, late answers go to the fallback satellite. Set it in the options if you use `conversation.process` directly.
- **A follow-up starts a new task instead of continuing**: more than five minutes passed, the task expired in OpenBot, or the agent changed in the options. That is expected.
- **Options seem ignored**: saving reloads the entry. Check the log if the reload failed, then save again.
- **`close_task` answers that OpenBot is busy**: `close_task` is a Home Assistant service, run from **Developer Tools → Actions**, not a command typed into the chat. Typing it as a message starts a new OpenBot task instead, and the reply says *OpenBot is busy right now, please try again later*.
- **"OpenBot is busy right now" when you ask something**: the chosen agent reports that it is already working. Wait for the current task to finish, or add a second config entry pointing at another agent.
- **Something failed and you need to share details**: open **Settings → Devices & Services → OpenBot Conversation**, use the three dots and choose **Download diagnostics**. The file has the API key redacted and any userinfo removed from the MCP URL.

Enable debug logging for the integration:

```yaml
logger:
  default: info
  logs:
    custom_components.openbot_conversation: debug
```

## Limits

- **Questions only**: the entity does not request the control feature, so it never changes your Home Assistant setup.
- **No word-by-word streaming**: the answer is spoken once it is complete.
- **30 new tasks per rolling hour**: hitting the limit says so plainly instead of retrying silently.
- **One hour of background waiting**: after that, Home Assistant says the answer is still pending and points you to the OpenBot chat.
- **No `assist_satellite` available**: nothing is deferred; Home Assistant polls inline for up to 300 seconds, then says the answer is still pending.

## License

MIT. See [LICENSE](LICENSE).

## Credits

Built for [OpenBot](https://openbot.run), the local-first workspace for a team of AI agents. This is an unofficial integration and is not affiliated with the OpenBot team; the MCP tools and their limits are defined by the official OpenBot documentation.

> **Questions only.** This integration sends your words to an OpenBot MCP agent and speaks the answer back. It does not control Home Assistant devices, and it does not carry any host MCP server or Computer Use.
