# OpenBot Conversation（Home Assistant 自訂整合）

> **純問答，唔操控 HA 設備。** 呢個整合只會將你講嘅嘢送去 OpenBot MCP agent，再將答案講返出嚟；佢唔會開燈、唔會改 HA 設定、亦唔會帶任何 host MCP server 或 Computer Use。

對住 Home Assistant 嘅 Voice Satellite、Assist box 或者手機 app 講一句，由 **OpenBot MCP agent** 答你：答案快就即刻講，慢就有 grace period 講句 holding phrase 安撫你，OpenBot 做完之後喺返原本部 satellite 主動播報。

- 純 Streamable HTTP 打 JSON-RPC 2.0（`initialize` handshake → `tools/call`），唔使 OAuth、唔使 `mcp-proxy`、唔使自建 Wyoming STT/TTS。
- 一個 config entry 對應一個 OpenBot agent；可以加多過一個 entry（例如廚房一個、書房一個）。
- 對應版本：`0.1.0`（非官方整合）。

---

## 1. 同現有方案有咩唔同

| 方案 | 做法 | 啱咩人 |
|---|---|---|
| **本整合（OpenBot Conversation）** | HA `ConversationEntity` 直接經 MCP 問 OpenBot；有 grace period、背景輪詢同 `assist_satellite.announce` 播報；HACS 裝完喺 HA UI 設定 | 想用返現成 HA Voice Satellite／Assist／手機 app，唔想砌硬件或自建 server |
| 官方 HA `mcp` 整合 | 將 HA 嘅工具暴露畀 MCP 客戶端用（HA 做被呼叫嗰邊），唔係一個由 OpenBot 答問題嘅對話 agent | 想畀 LLM 客戶端操控 HA 實體 |
| `openbot-voice-charm`（ESP32 橋） | 實測打通咗 OpenBot JSON-RPC，但要自己砌 ESP32 硬件橋，唔經 HA 對話層 | 想玩 ESP32 硬件、唔用 HA Assist |
| `wyoming-openclaw` | 行 Wyoming 協議路線，要另設 Wyoming 服務 | 已經行緊 Wyoming pipeline 嘅進階玩家 |

> 上表只係一句概括各方案定位；其他專案嘅細節以佢哋自己文件為準。

---

## 2. 前置條件

1. **OpenBot 入面開 MCP access grant**：OpenBot Settings → MCP access。揀一個 **workspace-only、冇 Computer Use** 嘅 agent；個 grant 只揀你需要嗰個（或幾個）agent。
2. **API key**：開 grant 時攞到嘅長效 bearer key。呢條 key 只會存喺你部 HA 嘅 config entry 入面，唔好貼上網、唔好入 git、唔好貼截圖。
3. **MCP URL**：
   - 公開端點：`https://…/mcp`（一定要 https，唔可以有 query string 或者 `#` fragment）。
   - **本機 relay**：如果你部 OpenBot 同 HA 喺同一部機，可以用佢個本地 relay，例如 `http://127.0.0.1:28418/mcp`（只限 `127.0.0.1`／`localhost`／`::1` 先可以用 http；其他主機一律要 https）。
   - 本整合兩種都支援：有 `Mcp-Session-Id` 回傳嘅 server 會照用 session；本機 relay 呢類唔回 session header 嘅 stateless server 都照通（`initialize` → `notifications/initialized` → `tools/call`，之後每 call 直接帶 API key）。
4. **HA 要行得通去 MCP URL**：如果部 HA 喺內網、URL 係公開端點，記得俾 HA 出到街（DNS／TLS 正常）。

---

## 3. 安裝

1. HACS → 右上角三點 → **Custom repositories**。
2. 貼入 `https://github.com/Wereling1992/ha-openbot-conversation-agent`，類別揀 **Integration**，撳 Add。
3. 喺 HACS 搵 **OpenBot Conversation**，安裝。
4. 重啟 Home Assistant。
5. **Settings → Devices & services → Add integration → OpenBot Conversation**，填：
   - **Name**：顯示名，例如「OpenBot 廚房」（會變成 entity `conversation.openbot_conversation_廚房`）。
   - **MCP URL**：見上面前置條件（公網 https，或本機 `http://127.0.0.1:<port>/mcp`）。
   - **API key**：貼上 bearer key（password 欄，唔會顯示）。
   - **Grace period (seconds)**：3–60 秒，預設 **10**。答得慢過呢個秒數就講 holding phrase 並轉背景等。
   - **Holding phrase**：留空用內建「我睇下，完成後話你知。」。
6. 撳 Submit 時會即場同 OpenBot 握手同攞 agent 清單：
   - 成功 → 下一步用**下拉選單**揀 agent → 完成。
   - 如果個 grant 嘅 `list_agents` 回空清單或者唔支援，會轉做**手動輸入 agent ID**（例如 `agent-01234567-89ab-cdef-0123-456789abcdef`）。

### 選項（Options）

入返個 integration → **Configure** 可以隨時改，唔使剷 entry：

- **Agent**：換另一個 OpenBot agent（換咗之後，該 entry 舊嘅對話 task 連結會清走，下一句會喺新 agent 開新 task）。
- **Grace period**、**Holding phrase**。
- **Fallback satellite**（可選）：當你嗰句冇 `satellite_id`、個 device 又冇對應嘅 `assist_satellite` entity 時，背景完成嘅答案會喺呢部 satellite 播報。留空即係冇後備。

儲存之後 entry 會自動 reload，新設定即時生效。

---

## 4. 用法

1. 喺 Assist／Voice Satellite 嘅對話 agent 揀 **OpenBot Conversation** 個 entity（例如 `conversation.openbot_conversation_廚房`）。
2. 對住 satellite 講：「幫我問下 OpenBot 聽日天氣點」。
3. 流程：
   - **快答（grace period 內）**：答案即刻由 Assist 講出。
   - **慢答（超過 grace period）**：Assist 先講 holding phrase（預設「我睇下，完成後話你知。」），HA 喺背景每 5 秒問 OpenBot 一次 `get_task_result`；OpenBot 做完，答案會用 `assist_satellite.announce` 喺返原本部 satellite 播出。
   - **背景等幾耐**：由 defer 起最多 1 個鐘；到期仍未完成會播一句「OpenBot 仲未答完，請去 OpenBot 對話入面睇下」。期間你喺 OpenBot app 覆佢，佢會轉 `waiting_for_person`，HA 會播「OpenBot 想問你嘢，請去 OpenBot 對話入面繼續」。
4. **追問**：同一個 conversation（5 分鐘內）再講一句，會用 `send_task_message` 接住同一個 OpenBot task 繼續傾；超過 5 分鐘（TTL 300 秒）或者 OpenBot 話 `not_found`，就會自動開新 task。
5. **手動收 task**：開發工具 → Actions → `openbot_conversation.close_task`，揀返個 config entry。呢個 action 會對該 entry 所有進行中嘅 task 呼叫 OpenBot `close_task(taskRef)`，然後清走本機 session（背景輪詢亦會停）。⚠️ 注意：OpenBot 嘅 `close_task` 會停埋成個 task，包括你喺 OpenBot app 入面加嘅訊息。

### 可以喺 automation 用

```yaml
actions:
  - action: conversation.process
    data:
      text: "幫我總結今日新聞"
      agent_id: conversation.openbot_conversation_kitchen
    response_variable: reply
  - action: notify.persistent_notification
    data:
      message: "{{ reply.response.speech.plain.speech }}"
```

`conversation.process` 冇 `satellite_id`／`device_id` 參數，所以用呢個 action 嗰陣如果答案要 defer，背景播報會用 options 嘅 **Fallback satellite**；冇設就唔會開背景輪詢（只會講 holding phrase，答案留喺 OpenBot app）。

---

## 5. 限制（請先睇清楚）

- **純問答，唔操控 HA 設備**：冇設 `ConversationEntityFeature.CONTROL`；唔會幫你開燈、鎖門或者改 HA。呢個係 design choice，唔係 bug。
- **無逐字 streaming**：`supports_streaming = False`，答案要等 OpenBot 完成先一次過講。
- **每滾動小時 30 條新 task 上限**：撞限會明確講「已達 OpenBot 每小時 30 條訊息上限，請稍後再試」，唔會靜靜哋狂重試。
- **`wait_for_task` 單次最多 25 秒／HTTP 回覆上限 45 秒**：所以先有 grace period + 背景輪詢；HTTP 45 秒 timeout 當連線失敗，會指數退避重試（最多 3 次）。
- **遠端經 OpenBot Signal relay**：你部 HA 同 OpenBot 之間唔係點對點，訊息會經 OpenBot 嘅 relay 基礎設施。
- **Assist pipeline 預設 300 秒**：問一句之後 pipeline 等幾耐由你 HA 自己設定；超過 grace period 嘅答案唔靠 pipeline 等，係背景輪詢完再 announce。
- **背景輪詢唔會跨 HA 重啟**：重啟之後背景 job 會冇咗（OpenBot 個 task 可能仲跑緊，但答案唔會自動播出）；去 OpenBot app 或者再問一次就得。
- **每 entry 同時只有一個背景 job**：同一 entry 短時間內有兩句都逾時，新嗰句會取代舊嗰句，只有最新一句嘅答案會自動播報。
- **唔做自動砍 task／多 agent 切換**：`close_task` 要你手動撳；一個 entry 一個 agent，要多個就加多個 entry。
- **本機 relay 用 http 只限 loopback**；其餘 URL 一律要 https。

---

## 6. 疑難排解

| 症狀 / 錯誤訊息 | 可能原因 | 點處理 |
|---|---|---|
| Config flow 話 URL 無效（`invalid_url`） | 唔係 https、有 query／fragment，或者用 http 但唔係 loopback | 用 `https://…/mcp`；本機 relay 用 `http://127.0.0.1:<port>/mcp` 或 `http://localhost:<port>/mcp` |
| Config flow 話 key 錯（`invalid_auth`） | API key 錯、過期、被 revoke，或者 grant 冇 `access_denied` 以外嘅權限 | 去 OpenBot Settings → MCP access 重新開 grant／換 key，再貼一次 |
| Config flow 話連唔到（`cannot_connect`） | URL 錯、HA 出唔到街、OpenBot host 休眠／登出（HTTP 503），或者 server 冇按 MCP 握手回應 | 喺 HA 部機試下開到個 URL；之後再試；睇 HA log（唔會印 key） |
| 問完之後講「OpenBot 連線唔到，請檢查設定」 | 401／403，key 無效或者已 revoke | 重新開 grant、喺 options／重新加 integration 更新 key |
| 「已達 OpenBot 每小時 30 條訊息上限…」 | 撞到每滾動小時 30 條新 task 上限 | 等下一個滾動小時，或者減少新 task（同一 conversation 5 分鐘內追問唔算新 task） |
| 「OpenBot 主機而家休眠緊或者登出咗…」 | HTTP 503：OpenBot 部機休眠／登出咗 | 開返 OpenBot，等幾分鐘再試 |
| 「OpenBot agent 嘅 provider 開唔到，請檢查該 agent」 | OpenBot 個 agent 對應嘅 LLM provider 出事 | 去 OpenBot 檢查嗰個 agent 嘅 provider 設定 |
| 「OpenBot 冇畀到回覆」 | 答案係空、或者回傳唔係有效 JSON | 睇 HA log；再問一次 |
| 明明答咗但冇人出聲 | 嗰句 request 冇 `satellite_id`／device 冇對應 satellite，又冇設 fallback satellite | 喺 options 設 **Fallback satellite**；或者經 Voice Satellite 而唔係 `conversation.process` 講 |
| 講完 holding phrase 之後等好耐都冇播報 | OpenBot task 未做完（最多等 1 個鐘）；或者 OpenBot 要你覆（`waiting_for_person`）；或者其間另一句逾時取代咗個背景 job | 去 OpenBot app 睇下個 task；再問一次 |
| 追問時自動開咗新 task（冇接住上文） | 超過 5 分鐘 TTL、`taskRef` 喺 OpenBot 過期（`not_found`），或者喺 options 換過 agent | 正常行為；5 分鐘內追問會接住同一個 task |
| 改完 options 好似冇生效 | options 儲存後 entry 自動 reload，通常即時生效 | 睇 HA log 有冇 reload 失敗；再儲存一次或者重啟 HA |
| Handshake 失敗（睇 HA log） | URL 路徑唔啱（要係 `/mcp`）、server 唔支援 `2025-11-25`、或者 server 回 HTTP 4xx/5xx | 對返 OpenBot MCP URL；睇 server 端 log。本整合接受有或冇 `Mcp-Session-Id` 回傳 |

HA log 入面嘅 client 錯誤只會寫 HTTP 狀態或者 tool error code（例如 `not_found`、`provider_unavailable`），唔會寫 API key。

---

## 7. 授權同聲明

- 授權：**MIT**（見 `LICENSE`）。
- **非官方整合**：同 OpenBot 官方無關。MCP 工具行為同限制以官方文件 `openbot-mcp.md`／`openbot-mcp-remote.md` 為準；官方改 protocol 或者 tool 參數，呢個整合可能要跟住更新。
- 你嘅 API key 只存喺 Home Assistant 嘅 config entry；呢個 repo、README、測試同 log 都唔會包含任何真 key。
