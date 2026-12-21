# rtl-causal-debug

UVM error → RTL 因果圖（Yosys）→ 波形時間軸回溯（pywellen）→ 給修改 agent 的 fix report。

情境：MRAM TMC／BIST subsystem 驗證。原始波形是 FSDB，但沒有 Verdi license，只能在 compile 環境把 FSDB 轉成 VCD 或 FST，再搭配 UVM log 來 debug。

```
 RTL filelist ──yosys──► causal graph (.rcd_cache/<top>.graph.json)
                              │  signal-level, roles / latency / clock / RTL src loc
 UVM log ──parse──► error ──map──► seed signals
                              │
 VCD/FST ──pywellen──► temporal back-trace (comb: 同時刻, seq: 前一個 active edge,
                              │   register 跳到「設定此值的 edge」+ hold 展開, memory 跳到最後一次寫入)
                              ▼
               debug context package (JSON + Markdown)
                              │  agent 深挖 (backtrace / changes / cone / paths / assignment sites)
                              ▼
               submit_fix_report ── schema 驗證 + 波形交叉檢查 ──► RTL 修改 agent
```

## 安裝（離線環境）
```bash
pip install pywellen            # 必要
pip install fastmcp             # 要用 MCP server 才需要（也可以用官方 mcp SDK）
pip install -e .                # 提供 `rcd` 指令
```
另外需要 `yosys`（或用 `--yosys /path/to/yosys`、`$YOSYS` 指定）。如果有 SystemVerilog 語法，可以改用 yosys-slang plugin：`--frontend slang`。
內網沒有 PyPI 的話，先在外面 `pip download pywellen fastmcp -d wheels/` 再帶進去裝。

## 準備波形（FSDB → VCD/FST）
只轉出需要的範圍和時間窗，檔案可以小上百倍：
```bash
fsdb2vcd sim.fsdb -o ss.vcd -s /tb_top/u_dut -bt 0ns -et 2000us   # 依實際工具版本調整參數
# 或 fsdb2fst（如果有），FST 讀取比 VCD 快很多
```

## CLI
```bash
rcd build --top mram_ss_top -f rtl/filelist.f      # -D/-I/--frontend slang/--pre "<yosys cmd>"
rcd wave sim.vcd                                   # 自動偵測 TB scope（例如 tb_top.u_dut），也可以用 --scope 指定
rcd log sim_uvm.log [--time-unit ps] [--map uvm_map.json]
rcd errors
rcd analyze 0 --md                                 # 主要入口
rcd backtrace u_mbist.exp_q 594999 --depth 4
rcd cone u_mbist.fail --dir in --depth 2 [--comb-only]
rcd paths reg_wdata bist_fail
rcd values 595000 bist_fail u_mram.rdata
rcd changes 560000 600000 u_mbist.state u_mbist.cmd_exp
rcd src rtl/mbist.v:26.3-58.6
rcd schema && rcd fix-report report.json
```

## MCP server（給 OpenCode／LangGraph agent 用）
```bash
rcd serve                                  # stdio
rcd serve --transport http --port 8765     # streamable-http（remote server）
```
提供的 tools：`build_graph, load_wave, load_log, list_errors, design_summary, analyze_uvm_error, find_signals, signal_info, trace_cone, find_paths, temporal_backtrace, wave_values, wave_changes, clock_info, rtl_source, assignment_sites, fix_report_schema, submit_fix_report`

LangGraph 透過 `langchain-mcp-adapters` 掛載：
```python
from langchain_mcp_adapters.client import MultiServerMCPClient
client = MultiServerMCPClient({"rcd": {"command": "rcd", "args": ["serve"], "transport": "stdio"}})
tools = await client.get_tools()   # 再交給 debug subagent，system prompt 用 AGENT.md
```

## UVM 訊息 → RTL 的對應
預設會用幾種方式比對 log 裡的 `key=value`、`exp=/act=`、UVM ID、hierarchical path 和 RTL 信號名稱：完全一致、前後綴、子字串、fuzzy。比對到之後，會用波形確認「那個時間點這個信號的值是否等於 log 印出來的值」，一致的話大幅加分。
如果 scoreboard 的欄位名稱和 RTL 差很多，可以提供對應表（`--map`）：
```json
{"id_map":   {"BIST_FAIL": ["u_mbist.fail"], "TMC_REG_MISMATCH": ["u_tmc.cfg_q"]},
 "field_map": {"fail_addr": "bist_fail_addr", "rd_data": "u_mram.rdata"}}
```

## 範例：`examples/mram_bist`
TMC 加上簡化版 March MBIST，再加 MRAM model。裡面刻意埋了一個 bug：R1 階段的 expected data 應該是 `~pattern`，卻寫成 `pattern`。這行 code 長得和 R0 那行一模一樣，所以**波形上 `cmd_exp` 完全不會變**。

`rcd analyze 0 --md` 會輸出（節錄）：
```
## Immediate cause cycle of `u_mbist.fail`: 0 → 1 @ 595000
| `u_mram.rdata`  | 0x5a | ...
| `u_mbist.exp_q` | 0xa5 | ...
> operand relation: **inverted** — u_mram.rdata=0x5a is bitwise ~u_mbist.exp_q=0xa5

## Evidence tree
u_mbist.fail = 1 @746000
  u_mbist.exp_q = 0xa5 @594999 <seq/lat1 ctrl>
    u_mbist.cmd_exp = 0xa5 @584999 <seq/lat1 data> [hold]
      u_mbist.state = 0x4(S_R1) @574999 <seq/lat1 ctrl> [hold]
      u_tmc.pattern = 0xa5 @574999 <seq/lat1 data> [hold]
  u_mram.rdata = 0x5a @594999
    u_mram.mem = ? @584999 [last_write@275000]      ← memory 內容正確 (W1 寫入 0x5a)
## Assignment sites
- u_mbist.cmd_exp
    - rtl/mbist.v:40: `... cmd_exp <= pattern;`   ⟸ 39: S_R0: begin
    - rtl/mbist.v:50: `cmd_exp <= pattern;`       ⟸ 48: S_R1: begin
```
`examples/mram_bist/fix_report_example.json` 是 agent 依照這些資訊寫出來的 fix report 範例。

重新產生波形：`cd examples/mram_bist && iverilog -g2012 -o sim.vvp tb/tb_top.v $(cat rtl/filelist.f) && vvp sim.vvp > sim_uvm.log`

## 設計重點與限制
- **因果圖**：流程是 `proc; flatten; memory -nomap; fsm_detect; opt_clean`。匿名 cell 和匿名 wire 會被收斂掉，edge 只保留具名信號，但會記錄經過了哪些 RTL 位置（`src` attribute）。bitwise 類 cell（`$and`、`$mux` 的 A/B 輸入、FF 的 D/Q 等）是逐 bit 追的，避免把 bus 裡不相關的欄位混在一起。
- **時間回溯**：combinational edge 取同一時刻的值；sequential edge 取 clock active edge 前一個 tick 的值；register 會先跳到「設定這個值的 edge」（anchor），如果之後持有超過 2 個 cycle，也會從前一個 edge 再展開一次（hold）；早於 reset release 的事件不會展開。
- **Opaque macro**（沒有 RTL 的 MRAM hard IP）：port 方向用推斷的，被當成組合邏輯處理。建議用 `-v stub.v` 提供 port 宣告。
- `$mux` 未被選中的那一支目前不會剪掉，所以 cone 偏保守（over-approximate），由 agent 用波形值自行判斷。
- 只支援單一 subsystem top 加 flatten。超大設計建議只對 subsystem 建圖，因為圖會快取，RTL 沒變就不會重建。
- 評分是 heuristic：X/Z、剛變化、控制路徑、FSM、比較運算元關係、seed 信心度。最終的判斷交給 agent。

## 測試
```bash
python -m pytest -q tests
```
