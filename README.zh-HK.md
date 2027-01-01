<img src="custom_components/openbot_conversation/brand/icon@2x.png" width="128" alt="OpenBot Conversation icon">

# OpenBot Conversation

Home Assistant 自定義整合，將你講嘅嘢送去 OpenBot MCP agent，再將答案講返出嚟，所以你可以經任何 Assist satellite、Assist box 或者手機 app 問 OpenBot。

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/v/release/Wereling1992/ha-openbot-conversation-agent)](https://github.com/Wereling1992/ha-openbot-conversation-agent/releases)
[![License](https://img.shields.io/github/license/Wereling1992/ha-openbot-conversation-agent.svg)](LICENSE)

- **資料源：** 你自己嘅 OpenBot agent，經 MCP Streamable HTTP 端點用 JSON-RPC 2.0 通訊
- **最低 Home Assistant 版本：** 2025.4.0
- **配合：** Home Assistant，全部喺 UI 設定（唔需要 YAML）

English documentation: [README.md](README.md).

## 功能

- **一個 agent 一個對話 entity**：每個 config entry 對應一個 OpenBot agent，所以廚房一個、書房一個，互不干擾。
- **快慢都有答案**：答得快就即刻講；答得慢就先講 holding phrase，完成之後喺同一部 satellite 背景播報。
- **唔使額外 server**：整合直接同 MCP 端點對話，唔使 OAuth、唔使 `mcp-proxy`、唔使另設 Wyoming 語音 server。
- **追問保住上文**：五分鐘內再講一句，會接住同一個 OpenBot task 繼續，唔會開新 task。
- **耐性可調**：grace period 由 3 到 60 秒，holding phrase 由你自己寫。
- **純問答設計**：只回答問題，唔會郁你嘅設備，因為 entity 冇 control feature，唔會幫你開燈或者開鎖。
- **Key 只存本機**：API key 只放喺 config entry，唔會寫入 log。
- **狀態 sensor**：每個 entry 有個附屬 sensor，報 `idle`、`waiting` 或 `done`，並用屬性擺埋最後一個回覆，dashboard 一眼睇到 OpenBot 而家做緊乜。
- **診斷資料**：喺 UI 可以下載整合嘅 diagnostics。API key 會遮蔽，MCP URL 入面嘅 userinfo 亦會剝走，所以個檔案可以安全咁交出去。
- **忙線檢查**：開工之前會問 OpenBot 個 agent 忙唔忙，忙就直接講，唔會靜靜哋排隊。

## 安裝

### HACS（推薦）

1. 開 **HACS** → **Integrations**
2. 撳右上面三點（⋮）→ **Custom repositories**
3. 加入以下 repo，類別揀 **Integration**：
   ```
   https://github.com/Wereling1992/ha-openbot-conversation-agent
   ```
4. 搜尋 **OpenBot Conversation** 下載
5. 重啟 Home Assistant
6. 去 **Settings → Devices & Services → Add Integration** 搜尋 **OpenBot Conversation**

### 手動安裝

1. 下載最新 [Release](https://github.com/Wereling1992/ha-openbot-conversation-agent/releases)
2. 將 `custom_components/openbot_conversation` 資料夾複製到 Home Assistant 嘅 `config/custom_components/` 目錄
3. 重啟 Home Assistant
4. 喺 UI 加入整合

## 設定

開工之前，去 OpenBot 嘅 Settings → MCP access 開一個 **MCP access grant**，揀一個 workspace-only、冇 Computer Use 嘅 agent，再複製佢俾你嘅長效 API key。

然後去 **Settings → Devices & Services → Add Integration**，搜尋 **OpenBot Conversation**，填：

| 欄位 | 意思 |
|---|---|
| Name | 呢個連線嘅顯示名，例如 *OpenBot 廚房*。亦會成為 entity ID。 |
| MCP URL | OpenBot MCP 位址。公開端點要 `https://`，唔可以有 query string 或者 fragment。本機 relay 可以用 `http://127.0.0.1:<port>/mcp` 或 `http://localhost:<port>/mcp`。 |
| API key | MCP access grant 俾你嘅 bearer key。 |
| Grace period (seconds) | 等幾耐先講 holding phrase。3 到 60，預設 `10`。 |
| Holding phrase | OpenBot 仲做緊嘢時講嘅一句。留空就用內建句子。 |

撳 Submit 會即場做真握手，並列出你個 grant 掂得到嘅 agent，所以 URL 或者 key 錯會即刻知，唔會幾日後才出事：

| 結果 | 你會見到 |
|---|---|
| URL 唔啱，例如遠端主機用普通 http | *Enter a public HTTPS URL without a query string or fragment.* |
| OpenBot 拒收 key | *OpenBot rejected the API key or the MCP access grant.* |
| 網絡或者握手失敗 | *Could not connect to OpenBot. Check the MCP URL and your network.* |

喺清單揀一個 agent。如果個 grant 回空清單，流程會問你手動輸入 agent ID，例如 `agent-01234567-89ab-cdef-0123-456789abcdef`。

之後想改 agent、grace period、holding phrase 或者 fallback satellite，去 **Settings → Devices & Services → OpenBot Conversation → Configure**。儲存會 reload 個 entry，唔使重啟就生效。

### 選項

| 選項 | 意思 |
|---|---|
| Agent | 答你語音請求嘅 OpenBot agent。 |
| Grace period (seconds) | 等夠呢個秒數就轉背景。3 到 60。 |
| Holding phrase | 答案超過 grace period 時講嘅一句。 |
| Fallback satellite | 請求冇帶 satellite 時，遲來嘅答案喺邊部 satellite 播。留空即係冇後備；冇衞星可用時（如手機 App／網頁 Assist）會等到答案完成先直接回覆。 |

### 可改嘅連線欄位

MCP URL 同 API key 存喺 config entry 本身。想換其中一樣，就用新數值再 add 一次整合，然後移除舊 entry；未換之前，現有對話仍然用舊 key。

## 用法

喺 Assist pipeline 揀 **OpenBot Conversation** 做對話 agent，然後照平常對 satellite 講嘢。例如講「幫我問下 OpenBot 聽日天氣點」。

之後發生咩事，視乎 OpenBot 答幾快：

- **快答**：即刻講出嚟，唔會講 holding phrase。
- **慢答**：Assist 講 holding phrase，Home Assistant 喺背景每 5 秒問一次結果，完成後喺聽到問題嗰部 satellite 播報答案。若 request 冇帶 satellite（例如手機 App／網頁 Assist），就唔會 defer／播報，會輪詢到答案完成（最多 300 秒）先直接回覆。
- **等你回覆**：如果 OpenBot 要人答，Home Assistant 會講明並指你去 OpenBot 對話。背景最多等一個鐘。

唔需要自己提 entity 或者 satellite：整合會由 Assist 請求讀出 satellite，再播返去嗰部。

### 繼續對話

五分鐘內再講一句，整合會將訊息送入同一個 OpenBot task，所以追問保得住上文。超過五分鐘，或者 OpenBot 話個 task 已經冇，就會開新 task。無衞星環境下每次對答都會用到 300 秒預算；答案一返到就即回。

### 狀態 sensor

每個 config entry 會建立一個 sensor，例如 `sensor.openbot_conversation_kitchen_status`：

| 狀態 | 意思 |
|---|---|
| `idle` | 冇任何工作進行。回覆完同開機時都係呢個狀態。 |
| `waiting` | 有 task 跑緊，或者 Home Assistant 喺背景輪詢緊答案。 |
| `done` | 個 task 剛剛完成。十秒後會轉返 `idle`。 |

如果請求失敗（連線錯誤、rate limit、agent 忙），個 sensor 唔會經 `done`，會直接跳返 `idle`，所以只會有真正收到答案嘅回覆先會顯示狀態。

Sensor 仲有個 `last_reply` 屬性，擺住最近一個答案，所以 dashboard card 唔使開 OpenBot 對話都睇到最新訊息。

## 相容性

已喺 Home Assistant 2026.2.3 測試。整合相容任何用 Home Assistant 對話 agent 嘅 Assist pipeline，包括：

| 用戶端 | 請求帶嘅資料 | 快答 | 慢答 |
| --- | --- | --- | --- |
| Home Assistant Voice Preview Edition | 自己 `assist_satellite` entity 嘅 `satellite_id` | 部機直接講出嚟 | 先講 holding phrase，完成後喺同一部機播報答案 |
| ESPHome 語音助理 | `device_id`，對應返該 device 擁有嘅 `assist_satellite` entity | 部機直接講出嚟 | 先講 holding phrase，完成後喺同一部機播報答案 |
| Home Assistant Companion App／網頁 Assist | 冇 satellite | App 直接講出嚟 | 即場輪詢（最多 300 秒），完成後 App 直接講出嚟 |

其他有 `assist_satellite` entity 嘅 satellite 行為同 Voice Preview Edition 一樣。冇傳 satellite 嘅 `conversation.process` 呼叫會即場輪詢；想慢答喺喇叭播報，可以喺選項設定 fallback satellite。呢個矩陣由 `tests/test_compat_matrix.py` 覆蓋。

## 服務

### `openbot_conversation.close_task`

停止並關閉某個 config entry 背後嘅 OpenBot task，同時清走本機嘅 task 紀錄。背景答案仲等緊、你想佢停，就用呢個。

```yaml
service: openbot_conversation.close_task
data:
  entry_id: YOUR_CONFIG_ENTRY_ID
```

呢個會停埋成個 task，包括有人喺 OpenBot 加嘅訊息，所以真係想佢完先好用。

## 自動化範例

指定時間喺喇叭播 OpenBot 答案：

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

由自動化問 OpenBot，再將答案存入 helper：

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

## 故障排除

- **表格話 URL 無效**：公開端點要 `https://`，唔可以有 query string 或者 fragment。本機 relay 用普通 http 就一定要係 `127.0.0.1`、`localhost` 或者 `::1`。
- **表格話 key 錯**：個 key 被拒或者已 revoke。去 OpenBot 重開 MCP access grant，貼新 key。
- **表格話連唔到**：檢查 Home Assistant 去唔去到個 URL、OpenBot 部機有冇休眠或者登出、路徑有冇以 `/mcp` 結尾。
- **問嘅時候講「OpenBot 連線唔到，請檢查設定」**：請求時 key 被拒，通常係已 revoke。更新 key。
- **「OpenBot 主機而家休眠緊或者登出咗」**：OpenBot 部機休眠或者登出咗。開返佢，等幾分鐘再試。
- **「OpenBot agent 嘅 provider 開唔到」**：該 agent 背後嘅語言模型出事。去 OpenBot 檢查嗰個 agent。
- **講完 holding phrase 之後冇聲**：task 仲做緊、OpenBot 等緊你答，或者有更新嘅問題取代咗背景 job。去 OpenBot 對話睇下個 task。
- **答案喺唔啱嘅喇叭播出**：請求冇帶 satellite 時，遲來嘅答案會去 fallback satellite。如果你直接用 `conversation.process`，記得喺選項設定。
- **追問開咗新 task 而冇接住上文**：超過五分鐘、task 喺 OpenBot 過期，或者喺選項換過 agent。屬預期行為。
- **改完選項好似冇效**：儲存會 reload 個 entry。睇 log 有冇 reload 失敗，再儲存一次。
- **打 `close_task` 之後話 OpenBot 好忙**：`close_task` 係 Home Assistant 服務（service），要喺 **開發者工具 → Actions** 度執行，唔係喺對話入面打嘅指令。喺對話打佢只會開一個新 OpenBot task，回覆會係「OpenBot 而家太多工作進行緊，請遲啲再試」。
- **問嘢時話「OpenBot 而家忙緊」**：你用嘅 agent 報緊已有工作進行。等手上個 task 做完，或者加多個 config entry 指去另一個 agent。
- **出咗問題要交資料**：去 **設定 → 裝置與服務 → OpenBot Conversation**，撳右上面三點揀 **下載診斷**。個檔案嘅 API key 會遮蔽，MCP URL 入面嘅 userinfo 亦會剝走。

為整合開 debug log：

```yaml
logger:
  default: info
  logs:
    custom_components.openbot_conversation: debug
```

## 限制

- **只問問題**：entity 唔會要求 control feature，所以永遠唔會改你嘅 Home Assistant 設定。
- **冇逐字 streaming**：答案要等完成先一次過講。
- **每滾動小時 30 條新 task**：撞限會直接講明，唔會靜靜哋重試。
- **背景最多等一個鐘**：過後 Home Assistant 會講答案仲未到，並指你去 OpenBot 對話。
- **冇 `assist_satellite` 可用時**：唔會 defer，改行 inline 輪詢，最多 300 秒；過後會講答案仲未到。

## 授權

MIT，見 [LICENSE](LICENSE)。

## 鳴謝

為 [OpenBot](https://openbot.run) 而寫，一個本地優先、行一隊 AI agent 嘅工作空間。呢個係非官方整合，同 OpenBot 團隊無關；MCP 工具同行為限制以 OpenBot 官方文件為準。

> **純問答。** 呢個整合會將你講嘅嘢送去 OpenBot MCP agent，再將答案講返出嚟。佢唔會操控 Home Assistant 設備，亦唔會帶任何 host MCP server 或 Computer Use。
