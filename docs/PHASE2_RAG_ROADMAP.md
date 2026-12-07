# Phase 2 RAG 路線圖

Phase 1 的 WSL GPU、Gateway、embedding、離線安全及基準驗收完成後，先用合成 Java repositories 建立可重現的檢索與評估資料。後續匯入公司資料需要獨立授權與明確範圍。

1. 固定 embedding–tokenizer 版本，量測中文、英文及 Java 混合查詢的 Recall@k、MRR 與延遲。
2. 以 Java AST 的類、方法、註解和來源行為切分基礎。索引保存 repo、commit、path、line、模組與依賴資訊。
3. 將關鍵字檢索和本地向量檢索結合。以報表分析 Java 同名符號、跨 repo RPC、配置及 SQL 字串等困難案例。
4. Gateway 回傳引用與對應來源。以合成多儲存庫測試權限、更新、刪除、越權存取及 prompt 注入。
5. 持續保存固定模型 digest、資料集版本、索引版本、匯入紀錄與回歸測試證據。
