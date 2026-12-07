# AI Engineer 面試筆記

- 16 GB VRAM 如何選擇模型？先估權重、KV cache、運算緩衝及桌面程序佔用，再以不同 context 實測 offload 比例、TTFT 和 P95。
- 為何 CUDA available 回傳 True 仍要跑矩陣乘法？裝置查詢與 CUDA kernel dispatch 是不同路徑，kernel 可能缺少對應架構。
- 串流如何限流？推論槽需涵蓋上游串流整個生命週期，取消或逾時時要關閉串流與釋放槽位。SSE headers 已送出後，錯誤使用事件回傳。
- 如何區分模型能力與速度？用固定資料、預先定義的答案準則、重複量測，報告 TTFT、生成率、P95 和正確性。
- 如何驗證離線？驗證 loopback listener、雲端 Provider 拒絕、隔離環境無出站路由，以及在相同隔離環境內真實模型仍能執行。
- 用交易所扣款解釋冪等性。唯一請求鍵與扣款、帳本結果同一事務，重送回傳穩定結果，另處理 Kafka 至少一次投遞。
